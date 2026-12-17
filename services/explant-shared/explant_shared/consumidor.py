"""Consumidor base (design D3 e D6): valida o envelope, aplica o handler e grava a inbox.

Fluxo de `Consumidor.tratar`:
- envelope inválido ou tipo fora do catálogo -> fila morta direto, com o motivo;
- handler + INSERT na inbox na mesma transação; conflito de message_id = duplicata (ack sem efeito);
- falha do handler -> publica na `explant.retry` (com confirmação) e só então a original recebe ack,
  contando `x-explant-tentativa`; esgotados os atrasos, vai à `<fila>.dlq` com o motivo.
Se a republicação falhar, `tratar` levanta e a mensagem recebe nack com requeue (nada se perde).
"""
from __future__ import annotations

from typing import Any, Awaitable, Callable, Mapping, Optional

from faststream.middlewares import AckPolicy
from faststream.rabbit import Channel, RabbitMessage, RabbitQueue
import structlog
from pydantic import BaseModel

from . import inbox
from .comum import motivo_falha, schema_valido
from .contratos import ErroContrato, validar
from .envelope import Envelope
from .logs import contexto_mensagem
from .publicador import publicar_confirmado
from .topologia import EXCHANGE_DLX, EXCHANGE_RETRY, Fila, declarar_topologia, parse_atrasos

log = structlog.get_logger("explant.consumidor")

HEADER_TENTATIVA = "x-explant-tentativa"
HEADER_MOTIVO = "x-explant-motivo"
_PREFIXOS_BROKER = ("x-death", "x-first-death", "x-last-death")

# handler(sessao, envelope, payload_tipado); roda dentro da transação que grava a inbox
Handler = Callable[[Any, Envelope, BaseModel], Awaitable[None]]

PROCESSADA, DUPLICATA, RETENTATIVA, DLQ = "processada", "duplicata", "retentativa", "dlq"


class Consumidor:
    def __init__(self, broker: Any, sessionmaker: Any, schema: str, fila: Fila, handler: Handler,
                 prefetch: Optional[int] = None) -> None:
        schema_valido(schema)
        self.broker = broker
        self.sessionmaker = sessionmaker
        self.schema = schema
        self.fila = fila
        self.handler = handler
        if prefetch is not None and prefetch < 1:
            raise ValueError("prefetch deve ser >= 1")
        self.prefetch = prefetch  # None: canal padrão do broker (prefetch 10)

    async def tratar(self, corpo: bytes, headers: Optional[Mapping[str, Any]] = None) -> str:
        """Processa uma mensagem. Devolve o destino; levanta só se a republicação falhar (-> nack)."""
        headers = dict(headers or {})
        try:
            env, payload = validar(corpo)
        except ErroContrato as e:
            await self._dlq(corpo, headers, f"{e.motivo}: {str(e)[:300]}")
            log.warning("mensagem_para_dlq", motivo=e.motivo, fila=self.fila.nome)
            return DLQ

        with contexto_mensagem(env):
            try:
                async with self.sessionmaker.begin() as sessao:
                    if not await inbox.registrar(sessao, self.schema, env, self.fila.nome):
                        log.info("duplicata", fila=self.fila.nome)
                        return DUPLICATA
                    await self.handler(sessao, env, payload)
            except Exception as e:  # noqa: BLE001 - qualquer falha do handler/banco é tentada de novo
                motivo = f"falha: {motivo_falha(e)}"  # nunca str(e): SQLAlchemy inclui SQL e parametros
                return await self._falhou(env, corpo, headers, motivo)
            log.info("processada", fila=self.fila.nome)
            return PROCESSADA

    @staticmethod
    def _tentativa(headers: dict[str, Any]) -> int:
        """Lê `x-explant-tentativa`; ausente, inválido ou negativo conta como 0 (com log)."""
        bruto = headers.get(HEADER_TENTATIVA)
        if bruto is None:
            return 0
        try:
            return max(0, int(bruto))
        except (TypeError, ValueError):
            log.warning("tentativa_invalida", header=HEADER_TENTATIVA, tipo=type(bruto).__name__)
            return 0

    async def _falhou(self, env: Envelope, corpo: bytes, headers: dict[str, Any], motivo: str) -> str:
        tentativa = self._tentativa(headers)
        if tentativa < len(self.fila.atrasos):
            rotulo, _ = self.fila.atrasos[tentativa]
            # x-death (e afins) é do broker e cresce a cada ciclo: não é repassado
            novos = {k: v for k, v in headers.items() if not k.lower().startswith(_PREFIXOS_BROKER)}
            novos.update({HEADER_TENTATIVA: tentativa + 1, HEADER_MOTIVO: motivo})
            await publicar_confirmado(
                self.broker, corpo, EXCHANGE_RETRY, self.fila.fila_retry(rotulo),
                headers=novos, content_type="application/json",
                message_id=str(env.message_id), correlation_id=env.correlation_id,
            )
            log.warning("retentativa", tentativa=tentativa + 1, atraso=rotulo, motivo=motivo, fila=self.fila.nome)
            return RETENTATIVA
        await self._dlq(corpo, headers, motivo)
        log.error("fila_morta", retentativas=tentativa, motivo=motivo, fila=self.fila.nome)
        return DLQ

    async def _dlq(self, corpo: bytes, headers: dict[str, Any], motivo: str) -> None:
        await publicar_confirmado(
            self.broker, corpo, EXCHANGE_DLX, self.fila.dlq,
            headers={**headers, HEADER_MOTIVO: motivo}, content_type="application/json",
        )

    def registrar(self) -> None:
        """Registra a assinatura no broker (a fila já deve estar declarada por `declarar_topologia`)."""
        fila = RabbitQueue(self.fila.nome, declare=False)

        extra: dict[str, Any] = {}
        if self.prefetch is not None:  # canal próprio só deste assinante
            extra["channel"] = Channel(prefetch_count=self.prefetch, publisher_confirms=True)

        @self.broker.subscriber(fila, ack_policy=AckPolicy.NACK_ON_ERROR, **extra)
        async def _recebe(msg: RabbitMessage) -> None:
            await self.tratar(msg.body, msg.headers)


async def iniciar(broker: Any, *consumidores: Consumidor) -> None:
    """Conecta, declara a topologia, registra os consumidores e inicia o broker."""
    await broker.connect()
    await declarar_topologia(broker, *(c.fila for c in consumidores))
    for c in consumidores:
        c.registrar()
    await broker.start()
