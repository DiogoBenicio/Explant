"""Projector: consome eventos, projeta em `leitura` e mantém o heartbeat (design D5, D6)."""
from __future__ import annotations

import asyncio
import os
import pathlib

import structlog
from faststream.rabbit import RabbitBroker
from sqlalchemy import text
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from explant_shared.consumidor import Consumidor, iniciar
from explant_shared.limpeza import executar_diario
from explant_shared.logs import configurar_logs
from explant_shared.topologia import EXCHANGE_EVENTS, Fila, canal_padrao

from .migracao import migrar
from .projecao import (
    projetar_estacao, projetar_observacoes, projetar_ping, projetar_saude,
    projetar_simulacao_concluida, projetar_simulacao_falha, projetar_simulacao_status,
)

HEARTBEAT = pathlib.Path("/tmp/heartbeat")
FILA = "projector.events"


RETENCAO_PINGS_DIAS = 7
INTERVALO_DIARIO_S = 24 * 3600


async def _banco_ok(engine) -> bool:
    try:
        async def _q():
            async with engine.connect() as con:
                await con.execute(text("SELECT 1"))
        await asyncio.wait_for(_q(), timeout=2)
        return True
    except Exception:
        return False


async def _broker_ok(broker) -> bool:
    try:
        return bool(await asyncio.wait_for(broker.ping(timeout=2), timeout=3))
    except Exception:
        return False


async def _heartbeat(caminho: pathlib.Path, engine, broker, intervalo: float = 10.0) -> None:
    """Só toca o arquivo quando banco e broker respondem; senão o healthcheck expira."""
    while True:
        banco, mensageria = await asyncio.gather(_banco_ok(engine), _broker_ok(broker))
        if banco and mensageria:
            caminho.touch()
        await asyncio.sleep(intervalo)


async def limpar_pings(sessionmaker, dias: int = RETENCAO_PINGS_DIAS) -> int:
    async with sessionmaker.begin() as sessao:
        r = await sessao.execute(
            text("DELETE FROM leitura.pings WHERE projetado_em < now() - make_interval(days => :dias)"),
            {"dias": dias},
        )
        return r.rowcount


async def limpar_simulacoes(sessionmaker, dias: int = RETENCAO_PINGS_DIAS) -> int:
    async with sessionmaker.begin() as sessao:
        r = await sessao.execute(
            text("DELETE FROM leitura.simulacao WHERE atualizado_em < now() - make_interval(days => :dias)"),
            {"dias": dias},
        )
        return r.rowcount


async def _retencao_pings(sessionmaker, intervalo_s: float = INTERVALO_DIARIO_S) -> None:
    log = structlog.get_logger()
    while True:
        for nome, limpar in (("pings", limpar_pings), ("simulacoes", limpar_simulacoes)):
            try:
                log.info(f"retencao_{nome}", apagados=await limpar(sessionmaker))
            except Exception:  # noqa: BLE001 - tenta no próximo ciclo
                log.exception(f"retencao_{nome}_falhou")
        await asyncio.sleep(intervalo_s)


async def rodar(dsn: str, broker_url: str, heartbeat: pathlib.Path = HEARTBEAT) -> None:
    log = structlog.get_logger()
    heartbeat.touch()
    engine = create_async_engine(dsn, pool_pre_ping=True)
    broker = RabbitBroker(broker_url, default_channel=canal_padrao())
    tarefas = [asyncio.create_task(_heartbeat(heartbeat, engine, broker))]
    try:
        await migrar(engine)
        log.info("migracao_ok")
        sm = async_sessionmaker(engine, expire_on_commit=False)
        fila = Fila(FILA, "events", ("pipeline.#", "weather.#", "simulation.#"))

        handlers = {
            "pipeline.ping": projetar_ping,
            "weather.station.discovered": projetar_estacao,
            "weather.observation.collected": projetar_observacoes,
            "weather.source.health": projetar_saude,
            "simulation.status_changed": projetar_simulacao_status,
            "simulation.completed": projetar_simulacao_concluida,
            "simulation.failed": projetar_simulacao_falha,
        }

        async def handler(sessao, env, payload):
            projetar = handlers.get(env.type)
            if projetar:
                await projetar(sessao, env, payload)

        await iniciar(broker, Consumidor(broker, sm, "projector", fila, handler))
        tarefas.append(asyncio.create_task(executar_diario(sm, "projector", outbox=False, inbox=True)))
        tarefas.append(asyncio.create_task(_retencao_pings(sm)))
        log.info("consumindo", fila=FILA, exchange=EXCHANGE_EVENTS)
        await asyncio.Event().wait()
    finally:
        for t in tarefas:
            t.cancel()
        await broker.stop()
        await engine.dispose()


def main() -> None:
    configurar_logs("explant-projector-worker", os.environ.get("LOG_LEVEL", "INFO"))
    asyncio.run(rodar(os.environ["EXPLANT_DATABASE_DSN"], os.environ["EXPLANT_BROKER_URL"]))


if __name__ == "__main__":
    main()
