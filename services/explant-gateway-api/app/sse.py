"""SSE da simulação (spec api-gateway, design D4): distribuição em memória e gerador do stream.

O gerador não conhece broker nem banco: recebe a fila em memória e uma função de leitura,
com intervalos injetáveis (testes rápidos).
"""
from __future__ import annotations

import asyncio
import json
import time
from dataclasses import dataclass
from typing import Any, AsyncIterator, Awaitable, Callable, Optional
from uuid import uuid4

import structlog

from explant_shared.contratos import (
    ErroContrato,
    PayloadSimulationCompleted,
    PayloadSimulationFailed,
    PayloadSimulationStatusChanged,
    validar,
)

from . import config

log = structlog.get_logger()

FINAIS = ("completed", "failed")
Evento = tuple[int, str, dict]  # (seq, event, data)


@dataclass
class Intervalos:
    consulta_s: float = 2.0  # rede de segurança contra evento perdido
    vida_s: float = 15.0  # comentário de vida
    folga_s: float = float(config.FOLGA_SAGA_S)  # fecha em timeout + folga


def evento_da_mensagem(corpo: bytes) -> tuple[str, Evento] | None:
    """Converte uma mensagem `simulation.*` em (simulacao_id, evento); None se não for de estado."""
    try:
        _, p = validar(corpo)
    except ErroContrato:
        return None
    if isinstance(p, PayloadSimulationStatusChanged):
        return str(p.simulacao_id), (p.seq, "status", {"status": p.status})
    if isinstance(p, PayloadSimulationCompleted):
        return str(p.simulacao_id), (p.seq, "completed", p.resultado.model_dump(mode="json"))
    if isinstance(p, PayloadSimulationFailed):
        dados: dict[str, Any] = {"error": p.error, "motivo": p.motivo}
        if p.motivo == "clima_indisponivel":
            dados["datas_ausentes"] = [d.isoformat() for d in p.datas_ausentes]
        return str(p.simulacao_id), (p.seq, "failed", dados)
    return None


class LimiteConexoes(Exception):
    """Teto global de assinantes SSE desta réplica atingido (`SIMULATION_SSE_MAX_CONEXOES`)."""


class Distribuidor:
    """Entrega em memória os eventos da fila temporária desta réplica às conexões abertas do id."""

    def __init__(self, max_conexoes: int | None = None) -> None:
        self._filas: dict[str, set[asyncio.Queue]] = {}
        self._max = max_conexoes  # None: lê do ambiente a cada assinatura

    def total(self) -> int:
        return sum(len(c) for c in self._filas.values())

    def assinar(self, sim_id: str) -> asyncio.Queue:
        limite = self._max if self._max is not None else config.sse_max_conexoes()
        if self.total() >= limite:
            raise LimiteConexoes
        fila: asyncio.Queue = asyncio.Queue(maxsize=100)
        self._filas.setdefault(sim_id, set()).add(fila)
        return fila

    def cancelar(self, sim_id: str, fila: asyncio.Queue) -> None:
        conj = self._filas.get(sim_id)
        if conj is not None:
            conj.discard(fila)
            if not conj:
                del self._filas[sim_id]

    def distribuir(self, sim_id: str, evento: Evento) -> None:
        for fila in list(self._filas.get(sim_id, ())):
            try:
                fila.put_nowait(evento)
            except asyncio.QueueFull:  # a consulta de segurança recupera o estado
                log.warning("sse_fila_cheia", simulacao_id=sim_id)

    def distribuir_corpo(self, corpo: bytes) -> None:
        r = evento_da_mensagem(corpo)
        if r is not None:
            self.distribuir(*r)


def registrar_assinatura(broker: Any, distribuidor: Distribuidor) -> None:
    """Fila exclusiva, auto_delete e sem retentativa/DLQ por réplica, ligada a `simulation.#`.

    Fora de `declarar_topologia` (eventos de SSE são efêmeros). Chamar antes de `broker.start()`.
    """
    from faststream.middlewares import AckPolicy
    from faststream.rabbit import ExchangeType, RabbitExchange, RabbitMessage, RabbitQueue

    fila = RabbitQueue(f"gateway.sse.{uuid4().hex}", durable=False, exclusive=True, auto_delete=True,
                       routing_key="simulation.#")
    troca = RabbitExchange(config.EXCHANGE_EVENTS, type=ExchangeType.TOPIC, durable=True)

    @broker.subscriber(fila, troca, ack_policy=AckPolicy.ACK_FIRST)
    async def _recebe(msg: RabbitMessage) -> None:
        try:
            distribuidor.distribuir_corpo(msg.body)
        except Exception as exc:  # noqa: BLE001 - mensagem ruim não derruba a assinatura
            log.error("sse_mensagem_descartada", erro=type(exc).__name__)


def limpar_erro(erro: Optional[dict]) -> Optional[dict]:
    """`datas_ausentes` só vale no motivo clima_indisponivel (nunca `[]` nos outros)."""
    if isinstance(erro, dict) and "datas_ausentes" in erro and erro.get("motivo") != "clima_indisponivel":
        return {k: v for k, v in erro.items() if k != "datas_ausentes"}
    return erro


def evento_do_estado(estado: dict, enviado: int) -> Evento | None:
    """Estado lido (ler_estado) -> evento. O `failed` sintético ganha o seq seguinte ao último enviado."""
    status = estado["status"]
    seq = estado["seq"]
    if status == "concluida":
        return seq, "completed", estado["resultado"]
    if status == "falhou":
        return (enviado + 1 if seq is None else seq), "failed", limpar_erro(estado["erro"])
    return seq, "status", {"status": status}


def formatar(evento: Evento) -> str:
    seq, nome, dados = evento
    return f"id: {seq}\nevent: {nome}\ndata: {json.dumps(dados, ensure_ascii=False)}\n\n"


async def gerar_eventos(
    estado_inicial: dict,
    fila: asyncio.Queue,
    ler: Callable[[], Awaitable[Optional[dict]]],
    timeout_s: float,
    ultimo_id: int = 0,
    intervalos: Intervalos | None = None,
    relogio: Callable[[], float] = time.monotonic,
) -> AsyncIterator[str]:
    """Emite o estado atual e depois os eventos até o final, sem repetir seq ≤ último enviado.

    O prazo é o do recibo (`estado_inicial["restante_s"]`: criado_em + timeout + 30 s menos agora), então
    reconectar não o estende. Sem recibo, cai para `timeout_s` + folga a partir da abertura.
    """
    iv = intervalos or Intervalos()
    enviado = ultimo_id
    inicio = relogio()
    restante = estado_inicial.get("restante_s")
    limite = inicio + (restante if restante is not None else timeout_s + iv.folga_s)
    proxima_consulta = inicio + iv.consulta_s
    proxima_vida = inicio + iv.vida_s

    def aceitar(ev: Evento | None) -> Optional[str]:
        nonlocal enviado
        if ev is None or ev[0] <= enviado:
            return None
        enviado = ev[0]
        return formatar(ev)

    # estado inicial: final fecha sempre, mesmo sem emitir (reconexão com Last-Event-ID ≥ seq final)
    ev0 = evento_do_estado(estado_inicial, enviado)
    texto = aceitar(ev0)
    if texto:
        yield texto
    if ev0 is not None and ev0[1] in FINAIS:
        return
    while True:
        agora = relogio()
        if agora >= limite:
            ev = (enviado + 1, "failed",
                  {"error": "Simulação não respondeu a tempo", "motivo": "tempo_esgotado"})
            yield formatar(ev)
            return
        espera = max(0.0, min(proxima_consulta, proxima_vida, limite) - agora)
        try:
            ev = await asyncio.wait_for(fila.get(), timeout=espera)
        except asyncio.TimeoutError:
            ev = None
        agora = relogio()
        if ev is not None:
            texto = aceitar(ev)
            if texto:
                yield texto
                if ev[1] in FINAIS:
                    return
        if agora >= proxima_consulta:
            proxima_consulta = agora + iv.consulta_s
            try:
                estado = await ler()
            except Exception as exc:  # noqa: BLE001 - tenta de novo na próxima janela
                log.warning("sse_leitura_falhou", erro=type(exc).__name__)
                estado = None
            if estado is not None:
                evs = evento_do_estado(estado, enviado)
                texto = aceitar(evs)
                if texto:
                    yield texto
                if evs is not None and evs[1] in FINAIS:
                    return
        if agora >= proxima_vida:
            proxima_vida = agora + iv.vida_s
            yield ": vida\n\n"
