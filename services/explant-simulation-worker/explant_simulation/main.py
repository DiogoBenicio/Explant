"""Simulation worker: migra, consome `simulation.commands` e `simulation.events` (saga, design D2/D3), roda o modelo
num pool de processos, publica a outbox `simulacao`, varre prazos e mantém o heartbeat."""
from __future__ import annotations

import asyncio
import os
import pathlib
import signal

import structlog
from faststream.rabbit import RabbitBroker
from sqlalchemy import text
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from explant_shared.consumidor import Consumidor, iniciar
from explant_shared.limpeza import executar_diario
from explant_shared.logs import configurar_logs
from explant_shared.publicador import Publicador
from explant_shared.relay import Relay
from explant_shared.topologia import Fila, canal_padrao

from .config import Config, desde_ambiente
from .limpeza import executar_diario_sagas
from .migracao import migrar
from .piscina import Piscina
from .saga import Saga

HEARTBEAT = pathlib.Path("/tmp/heartbeat")
SERVICO = "explant-simulation-worker"
SCHEMA = "simulacao"
FILA_COMANDOS = Fila("simulation.commands", "commands", ("simulation.run",))
FILA_EVENTOS = Fila("simulation.events", "events", ("climate.series.ready", "climate.series.failed"))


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


async def rodar(dsn: str, broker_url: str, cfg: Config | None = None, heartbeat: pathlib.Path = HEARTBEAT,
                parar: asyncio.Event | None = None) -> None:
    log = structlog.get_logger()
    cfg = cfg or desde_ambiente()
    parar = parar or asyncio.Event()
    loop = asyncio.get_running_loop()
    for sinal in (signal.SIGTERM, signal.SIGINT):
        try:
            loop.add_signal_handler(sinal, parar.set)
        except (NotImplementedError, RuntimeError):
            pass  # fora do loop principal (testes)

    heartbeat.touch()
    engine = create_async_engine(dsn, pool_pre_ping=True)
    broker = RabbitBroker(broker_url, default_channel=canal_padrao())
    tarefas = [asyncio.create_task(_heartbeat(heartbeat, engine, broker))]
    relay = None
    piscina = Piscina(cfg.concorrencia)
    try:
        await migrar(engine)
        log.info("migracao_ok")
        sm = async_sessionmaker(engine, expire_on_commit=False)
        saga = Saga(sm, cfg, piscina.executar)
        # eventos: prefetch = concorrência, para no máximo N modelos ao mesmo tempo (D3); o resto espera no broker
        await iniciar(
            broker,
            Consumidor(broker, sm, SCHEMA, FILA_COMANDOS, saga.tratar_run),
            Consumidor(broker, sm, SCHEMA, FILA_EVENTOS, saga.tratar_clima, prefetch=cfg.concorrencia),
        )
        relay = Relay(engine, Publicador(broker), SCHEMA)
        relay.iniciar()
        tarefas.append(asyncio.create_task(executar_diario(sm, SCHEMA, outbox=True, inbox=True)))
        tarefas.append(asyncio.create_task(executar_diario_sagas(sm, SCHEMA)))
        tarefas.append(asyncio.create_task(saga.laco_varredura()))
        log.info("consumindo", filas=[FILA_COMANDOS.nome, FILA_EVENTOS.nome], concorrencia=cfg.concorrencia,
                 saga_timeout_s=cfg.saga_timeout_s)
        await parar.wait()
    finally:
        for t in tarefas:
            t.cancel()
        await asyncio.gather(*tarefas, return_exceptions=True)
        if relay is not None:
            await relay.parar()
        try:
            await broker.stop()
        except Exception:  # noqa: BLE001 - nunca conectou
            pass
        piscina.encerrar()
        await engine.dispose()


def main() -> None:
    configurar_logs(SERVICO, os.environ.get("LOG_LEVEL", "INFO"))
    asyncio.run(rodar(os.environ["EXPLANT_DATABASE_DSN"], os.environ["EXPLANT_BROKER_URL"]))


if __name__ == "__main__":
    main()
