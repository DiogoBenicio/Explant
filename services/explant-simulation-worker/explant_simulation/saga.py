"""Saga da simulação (design D2 e D3): transições e outbox na mesma transação, correlação por `causation_id`.

Dois handlers do `Consumidor` (rodam na transação que grava a inbox):
- `tratar_run` (fila `simulation.commands`): cria a saga, pede o clima, ou falha por prazo/região;
- `tratar_clima` (fila `simulation.events`): `climate.series.ready` roda o modelo (D3); `failed` fecha a saga.
`varrer` (a cada 5 s) fecha as sagas vencidas. Detalhe de exceção só vai para o log (`motivo_falha`).
"""
from __future__ import annotations

import asyncio
import json
from datetime import date, datetime, timedelta, timezone
from typing import Any, Awaitable, Callable, Iterable

import structlog
from pydantic import BaseModel
from sqlalchemy import text

from explant_shared.comum import motivo_falha, schema_valido
from explant_shared.contratos import (
    PayloadSerieBuild, PayloadSerieFailed, PayloadSerieReady, PayloadSimulationCompleted,
    PayloadSimulationFailed, PayloadSimulationRun, PayloadSimulationStatusChanged, ResultadoSimulacao,
)
from explant_shared.envelope import Envelope
from explant_shared.outbox import gravar_na_outbox
from explant_shared.topologia import EXCHANGE_COMMANDS, EXCHANGE_EVENTS

from .config import Config
from .erros import ParametroInvalido
from .regioes import REGIOES

PRODUCER = "explant-simulation-worker"
SCHEMA = "simulacao"
INTERVALO_VARREDURA_S = 5.0
FINAIS = ("concluida", "falhou")
NAO_FINAIS = ("recebida", "clima_solicitado", "simulando")

# texto fixo por motivo: nunca o detalhe da exceção
ERRO_TEXTO = {
    "parametros_invalidos": "Parâmetros inválidos",
    "clima_indisponivel": "Dados climáticos indisponíveis para o período",
    "tempo_esgotado": "Simulação não respondeu a tempo",
    "erro_interno": "Erro interno",
}

log = structlog.get_logger("explant.saga")

# executar(parametros, dias) -> {"crescimento": [...], "solo": {...}}; roda no pool (D3), falso nos testes
Executor = Callable[[dict, list[dict]], Awaitable[dict]]


def _agora() -> datetime:
    return datetime.now(timezone.utc)


def motivo_da_excecao(e: BaseException) -> str:
    """Só `ParametroInvalido` (região, água, cultura) é `parametros_invalidos`; qualquer outro erro, até `ValueError` de pandas/numpy, é `erro_interno`."""
    return "parametros_invalidos" if isinstance(e, ParametroInvalido) else "erro_interno"


class Saga:
    def __init__(self, sessionmaker: Any, cfg: Config, executar: Executor, schema: str = SCHEMA,
                 agora: Callable[[], datetime] = _agora) -> None:
        self.sm = sessionmaker
        self.cfg = cfg
        self.executar = executar
        self.s = schema_valido(schema)
        self.agora = agora

    # ---- saída ----
    def _evento(self, tipo: str, payload: BaseModel, correlation_id: str) -> Envelope:
        return Envelope.criar(tipo, payload.model_dump(mode="json"), PRODUCER, correlation_id=correlation_id)

    async def _status(self, sessao, saga_id, status: str, seq: int, cid: str) -> None:
        env = self._evento("simulation.status_changed",
                           PayloadSimulationStatusChanged(simulacao_id=saga_id, status=status, seq=seq), cid)
        await gravar_na_outbox(sessao, env, EXCHANGE_EVENTS, env.type, self.s)

    async def _falhar(self, sessao, saga_id, cid: str, motivo: str, datas: Iterable[date] = (),
                      estados: tuple[str, ...] = NAO_FINAIS) -> bool:
        """Fecha a saga como `falhou` se ela ainda estiver em `estados`; False se já mudou (nada é publicado)."""
        datas = list(datas)
        erro = {"motivo": motivo, "error": ERRO_TEXTO[motivo], "datas_ausentes": [d.isoformat() for d in datas]}
        r = await sessao.execute(text(
            f"UPDATE {self.s}.saga SET status = 'falhou', seq = seq + 1, erro = CAST(:erro AS jsonb), "
            "atualizado_em = :agora WHERE id = CAST(:id AS uuid) AND status = ANY(CAST(:est AS text[])) "
            "RETURNING seq"), {"erro": json.dumps(erro), "agora": self.agora(), "id": str(saga_id), "est": list(estados)})
        linha = r.first()
        if linha is None:
            return False
        await self._publicar_falha(sessao, saga_id, linha.seq, motivo, datas, cid)
        return True

    async def _publicar_falha(self, sessao, saga_id, seq: int, motivo: str, datas, cid: str) -> None:
        env = self._evento("simulation.failed", PayloadSimulationFailed(
            simulacao_id=saga_id, seq=seq, motivo=motivo, error=ERRO_TEXTO[motivo], datas_ausentes=datas), cid)
        await gravar_na_outbox(sessao, env, EXCHANGE_EVENTS, env.type, self.s)

    # ---- simulation.run ----
    async def tratar_run(self, sessao, env: Envelope, p: BaseModel) -> None:
        if not isinstance(p, PayloadSimulationRun):  # a fila só liga `simulation.run`
            log.warning("tipo_ignorado", type=env.type)
            return
        prazo = env.occurred_at + timedelta(seconds=self.cfg.saga_timeout_s)
        parametros = {"regiao": p.regiao, "dt_i": p.dt_i.isoformat(), "dt_f": p.dt_f.isoformat(),
                      "daily": p.daily, "agua": p.agua, "crop": p.crop}
        vencido = prazo <= self.agora()
        erro = None
        if vencido:  # nunca pede clima: `recebida` (seq 1) e `falhou` (seq 2)
            erro = json.dumps({"motivo": "tempo_esgotado", "error": ERRO_TEXTO["tempo_esgotado"], "datas_ausentes": []})
        r = await sessao.execute(text(
            f"INSERT INTO {self.s}.saga (id, status, seq, parametros, correlation_id, prazo, erro, atualizado_em) "
            "VALUES (CAST(:id AS uuid), :status, :seq, CAST(:par AS jsonb), :cid, :prazo, CAST(:erro AS jsonb), :agora) "
            "ON CONFLICT (id) DO NOTHING RETURNING id"),
            {"id": str(p.simulacao_id), "status": "falhou" if vencido else "recebida", "seq": 2 if vencido else 1,
             "par": json.dumps(parametros), "cid": env.correlation_id, "prazo": prazo, "erro": erro,
             "agora": self.agora()})
        if r.first() is None:
            log.info("saga_ja_existe", simulacao_id=str(p.simulacao_id))
            return
        if vencido:
            log.warning("pedido_vencido_na_fila", simulacao_id=str(p.simulacao_id))
            await self._status(sessao, p.simulacao_id, "recebida", 1, env.correlation_id)
            await self._publicar_falha(sessao, p.simulacao_id, 2, "tempo_esgotado", [], env.correlation_id)
            return

        await self._status(sessao, p.simulacao_id, "recebida", 1, env.correlation_id)
        regiao = REGIOES.get(p.regiao)
        if regiao is None:  # o gateway já valida (defesa)
            await self._falhar(sessao, p.simulacao_id, env.correlation_id, "parametros_invalidos")
            return
        pedido = Envelope.criar(
            "climate.series.build",
            PayloadSerieBuild(latitude=regiao["lat"], longitude=regiao["lon"], inicio=p.dt_i, fim=p.dt_f)
            .model_dump(mode="json"),
            PRODUCER, origem=env)  # herda o correlation_id do pedido
        await sessao.execute(text(
            f"UPDATE {self.s}.saga SET status = 'clima_solicitado', seq = 2, comando_clima_id = :c, "
            "atualizado_em = :agora WHERE id = CAST(:id AS uuid)"),
            {"c": str(pedido.message_id), "id": str(p.simulacao_id), "agora": self.agora()})
        await self._status(sessao, p.simulacao_id, "clima_solicitado", 2, env.correlation_id)
        await gravar_na_outbox(sessao, pedido, EXCHANGE_COMMANDS, pedido.type, self.s)

    # ---- climate.series.ready / failed ----
    async def tratar_clima(self, sessao, env: Envelope, p: BaseModel) -> None:
        if not isinstance(p, (PayloadSerieReady, PayloadSerieFailed)):
            log.warning("tipo_ignorado", type=env.type)
            return
        r = await sessao.execute(text(
            f"SELECT id, status, parametros, correlation_id FROM {self.s}.saga WHERE comando_clima_id = :c"),
            {"c": env.causation_id or ""})
        saga = r.first()
        if saga is None:  # chave é o causation_id, nunca o correlation_id
            log.warning("clima_sem_saga", causation_id=env.causation_id)
            return
        if saga.status in FINAIS:
            log.info("clima_tardio_ignorado", simulacao_id=str(saga.id), status=saga.status)
            return
        if isinstance(p, PayloadSerieFailed):
            await self._falhar(sessao, saga.id, saga.correlation_id, p.motivo, p.datas_ausentes,
                               estados=("clima_solicitado",))
            return
        await self._simular(sessao, saga, p)

    async def _iniciar_simulando(self, saga) -> bool:
        """Passo 1 (D3): `simulando` em transação própria, commit imediato. False = não deve rodar o modelo."""
        async with self.sm.begin() as s2:
            r = await s2.execute(text(
                f"UPDATE {self.s}.saga SET status = 'simulando', seq = seq + 1, atualizado_em = :agora "
                "WHERE id = :id AND status = 'clima_solicitado' AND prazo > :agora RETURNING seq"),
                {"id": saga.id, "agora": self.agora()})
            linha = r.first()
            if linha is not None:
                await self._status(s2, saga.id, "simulando", linha.seq, saga.correlation_id)
                return True
            # reentrega depois de queda do worker: já está `simulando`, segue sem republicar
            r = await s2.execute(text(
                f"SELECT 1 FROM {self.s}.saga WHERE id = :id AND status = 'simulando' AND prazo > :agora"),
                {"id": saga.id, "agora": self.agora()})
            return r.first() is not None

    async def _simular(self, sessao, saga, p: PayloadSerieReady) -> None:
        if not await self._iniciar_simulando(saga):
            log.info("ready_ignorado", simulacao_id=str(saga.id))  # vencida ou já tratada; a varredura fecha
            return
        dias = [d.model_dump(mode="json", include={"data", "tmin_c", "tmax_c", "chuva_mm", "et0_mm"}) for d in p.dias]
        try:
            bruto = await self.executar(dict(saga.parametros), dias)
        except Exception as e:  # noqa: BLE001 - qualquer falha do modelo vira falha da saga
            motivo = motivo_da_excecao(e)
            log.error("modelo_falhou", simulacao_id=str(saga.id), motivo=motivo, detalhe=motivo_falha(e))
            await self._falhar(sessao, saga.id, saga.correlation_id, motivo, estados=("simulando",))
            return
        try:
            resultado = ResultadoSimulacao(**bruto)
        except Exception as e:  # noqa: BLE001 - saída fora do formato (ValidationError é ValueError: não é do pedido)
            log.error("resultado_invalido", simulacao_id=str(saga.id), detalhe=motivo_falha(e))
            await self._falhar(sessao, saga.id, saga.correlation_id, "erro_interno", estados=("simulando",))
            return
        r = await sessao.execute(text(
            f"UPDATE {self.s}.saga SET status = 'concluida', seq = seq + 1, resultado = CAST(:res AS jsonb), "
            "atualizado_em = :agora WHERE id = :id AND status = 'simulando' AND prazo > :agora RETURNING seq"),
            {"res": resultado.model_dump_json(), "agora": self.agora(), "id": saga.id})
        linha = r.first()
        if linha is None:  # venceu durante o modelo (a varredura fecha como tempo_esgotado)
            log.warning("resultado_descartado", simulacao_id=str(saga.id))
            return
        env = self._evento("simulation.completed", PayloadSimulationCompleted(
            simulacao_id=saga.id, seq=linha.seq, resultado=resultado), saga.correlation_id)
        await gravar_na_outbox(sessao, env, EXCHANGE_EVENTS, env.type, self.s)

    # ---- prazo ----
    async def varrer(self) -> int:
        """Fecha as sagas vencidas (`tempo_esgotado`). `SKIP LOCKED` evita disputa entre réplicas."""
        async with self.sm.begin() as sessao:
            r = await sessao.execute(text(
                f"SELECT id, correlation_id FROM {self.s}.saga WHERE prazo < :agora "
                "AND status NOT IN ('concluida', 'falhou') ORDER BY prazo LIMIT 100 FOR UPDATE SKIP LOCKED"),
                {"agora": self.agora()})
            vencidas = r.all()
            for v in vencidas:
                await self._falhar(sessao, v.id, v.correlation_id, "tempo_esgotado")
        if vencidas:
            log.warning("sagas_vencidas", quantidade=len(vencidas))
        return len(vencidas)

    async def laco_varredura(self, intervalo_s: float = INTERVALO_VARREDURA_S) -> None:
        while True:
            try:
                await self.varrer()
            except Exception as e:  # noqa: BLE001 - falha de banco não derruba o laço
                log.error("varredura_falhou", detalhe=motivo_falha(e))
            await asyncio.sleep(intervalo_s)
