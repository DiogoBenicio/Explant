"""Weather worker: migra, publica a outbox `clima`, agenda as fontes e mantém o heartbeat (design D1, D3)."""
from __future__ import annotations

import asyncio
import os
import pathlib
import signal

import structlog
from faststream.rabbit import RabbitBroker
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from explant_shared.limpeza import executar_diario as limpar_outbox
from explant_shared.logs import configurar_logs
from explant_shared.publicador import Publicador
from explant_shared.relay import Relay
from explant_shared.topologia import canal_padrao, declarar_topologia

from . import saude
from .agendador import Agendador, Executor
from .migracao import migrar
from .registro import carregar_registro
from .retencao import executar_diario as retencao_diaria

HEARTBEAT = pathlib.Path("/tmp/heartbeat")
SERVICO = "explant-weather-worker"
SCHEMA = "clima"


async def _conectar_broker(broker: RabbitBroker) -> None:
    """Conecta e declara as exchanges; tenta de novo até conseguir (o worker sobe com o broker fora)."""
    log = structlog.get_logger()
    while True:
        try:
            await broker.connect()
            await declarar_topologia(broker)
            log.info("broker_conectado")
            return
        except Exception as exc:  # noqa: BLE001
            log.warning("broker_indisponivel", erro=type(exc).__name__)
            await asyncio.sleep(2)


async def rodar(dsn: str, broker_url: str, heartbeat: pathlib.Path = HEARTBEAT,
                parar: asyncio.Event | None = None) -> None:
    log = structlog.get_logger()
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
    tarefas = [asyncio.create_task(saude.heartbeat(heartbeat, engine, broker))]
    relay = agendador = None
    try:
        await migrar(engine)
        log.info("migracao_ok")
        sm = async_sessionmaker(engine, expire_on_commit=False)
        configs = carregar_registro()

        relay = Relay(engine, Publicador(broker), SCHEMA)
        relay.iniciar()
        tarefas += [
            asyncio.create_task(_conectar_broker(broker)),
            asyncio.create_task(retencao_diaria(sm)),
            asyncio.create_task(limpar_outbox(sm, SCHEMA, outbox=True, inbox=False)),
        ]

        executor = Executor(sm)
        for cfg in configs:
            await executor.partida(cfg)
        agendador = Agendador(executor, configs)
        agendador.iniciar()
        log.info("worker_pronto", fontes=[c.id for c in configs if c.habilitada])
        await parar.wait()
        log.info("encerrando")
    finally:
        if agendador is not None:
            await agendador.parar()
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
    asyncio.run(rodar(os.environ["WEATHER_DATABASE_DSN"], os.environ["EXPLANT_BROKER_URL"]))


if __name__ == "__main__":
    main()
