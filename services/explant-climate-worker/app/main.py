"""Climate worker: migra, consome `climate.commands`, publica a outbox `climate` e mantém o heartbeat (design D7)."""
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

from .comando import SCHEMA, Servico
from .config import Config, desde_ambiente
from .migracao import migrar

HEARTBEAT = pathlib.Path("/tmp/heartbeat")
SERVICO = "explant-climate-worker"
FILA = "climate.commands"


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
    try:
        await migrar(engine)
        log.info("migracao_ok")
        sm = async_sessionmaker(engine, expire_on_commit=False)
        fila = Fila(FILA, "commands", ("climate.series.build",))
        await iniciar(broker, Consumidor(broker, sm, SCHEMA, fila, Servico(cfg).tratar))
        relay = Relay(engine, Publicador(broker), SCHEMA)
        relay.iniciar()
        tarefas.append(asyncio.create_task(executar_diario(sm, SCHEMA, outbox=True, inbox=True)))
        log.info("consumindo", fila=FILA, raio_km=cfg.raio_km, cobertura_min_horas=cfg.cobertura_min_horas)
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
        await engine.dispose()


def main() -> None:
    configurar_logs(SERVICO, os.environ.get("LOG_LEVEL", "INFO"))
    asyncio.run(rodar(os.environ["EXPLANT_DATABASE_DSN"], os.environ["EXPLANT_BROKER_URL"]))


if __name__ == "__main__":
    main()
