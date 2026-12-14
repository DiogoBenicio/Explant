"""Dependências de infraestrutura do gateway (banco, broker, relay) e sua vida útil."""
import asyncio
import os
from dataclasses import dataclass
from typing import Any, Optional

import structlog
from faststream.rabbit import RabbitBroker
from sqlalchemy.ext.asyncio import AsyncEngine, async_sessionmaker, create_async_engine

from explant_shared.limpeza import executar_diario
from explant_shared.publicador import Publicador
from explant_shared.relay import Relay
from explant_shared.topologia import canal_padrao, declarar_topologia

from . import config
from .migracao import migrar

log = structlog.get_logger()


@dataclass
class Dependencias:
    engine: AsyncEngine
    broker: Any  # precisa de `async ping(timeout) -> bool`
    relay: Optional[Any] = None
    _tarefas: Optional[list] = None


async def _conectar_broker(broker: RabbitBroker) -> None:
    """Conecta e declara exchanges; tenta de novo até conseguir (o gateway sobe com o broker fora)."""
    while True:
        try:
            await broker.connect()
            await declarar_topologia(broker)
            log.info("broker_conectado")
            return
        except Exception as exc:
            log.warning("broker_indisponivel", erro=type(exc).__name__)
            await asyncio.sleep(2)


async def iniciar() -> Dependencias:
    engine = create_async_engine(config.dsn(), pool_pre_ping=True)
    await migrar(engine)
    broker = RabbitBroker(config.broker_url(), default_channel=canal_padrao())
    relay = Relay(engine, Publicador(broker), config.SCHEMA)
    relay.iniciar()
    deps = Dependencias(engine=engine, broker=broker, relay=relay)
    sm = async_sessionmaker(engine, expire_on_commit=False)
    deps._tarefas = [
        asyncio.create_task(_conectar_broker(broker)),
        # o gateway só publica: limpa a outbox enviada; não tem inbox
        asyncio.create_task(executar_diario(sm, config.SCHEMA, outbox=True, inbox=False)),
    ]
    return deps


async def encerrar(deps: Dependencias) -> None:
    for t in deps._tarefas or []:
        t.cancel()
    if deps.relay is not None:
        await deps.relay.parar()
    try:
        await deps.broker.stop()
    except Exception:
        pass
    await deps.engine.dispose()
