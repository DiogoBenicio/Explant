"""Dependências de infraestrutura do gateway (banco, broker, relay) e sua vida útil."""
import asyncio
import os
from dataclasses import dataclass, field
from typing import Any, Optional

import structlog
from faststream.rabbit import RabbitBroker
from sqlalchemy.ext.asyncio import AsyncEngine, async_sessionmaker, create_async_engine

from explant_shared.limpeza import executar_diario
from explant_shared.publicador import Publicador
from explant_shared.relay import Relay
from explant_shared.topologia import canal_padrao, declarar_topologia

from . import config, simulacao
from .sse import Distribuidor, registrar_assinatura
from .migracao import migrar

log = structlog.get_logger()


@dataclass
class Dependencias:
    engine: AsyncEngine
    broker: Any  # precisa de `async ping(timeout) -> bool`
    relay: Optional[Any] = None
    _tarefas: Optional[list] = None
    sse: Distribuidor = field(default_factory=Distribuidor)


async def _conectar_broker(broker: RabbitBroker, iniciar_assinaturas: bool = False) -> None:
    """Conecta e declara exchanges; tenta de novo até conseguir (o gateway sobe com o broker fora)."""
    while True:
        try:
            await broker.connect()
            await declarar_topologia(broker)
            if iniciar_assinaturas:
                await broker.start()  # liga a fila temporária do SSE (registrada em iniciar)
            log.info("broker_conectado")
            return
        except Exception as exc:
            log.warning("broker_indisponivel", erro=type(exc).__name__)
            await asyncio.sleep(2)


async def _limpar_recibos_diario(sm) -> None:
    """Retenção de 7 dias do recibo do pedido (D6); falha não derruba o laço."""
    while True:
        try:
            log.info("limpeza_recibos", apagados=await simulacao.limpar_recibos(sm))
        except Exception as exc:  # noqa: BLE001
            log.error("limpeza_recibos_falhou", erro=type(exc).__name__)
        await asyncio.sleep(24 * 3600)


async def iniciar() -> Dependencias:
    engine = create_async_engine(config.dsn(), pool_pre_ping=True)
    await migrar(engine)
    broker = RabbitBroker(config.broker_url(), default_channel=canal_padrao())
    relay = Relay(engine, Publicador(broker), config.SCHEMA)
    relay.iniciar()
    deps = Dependencias(engine=engine, broker=broker, relay=relay)
    registrar_assinatura(broker, deps.sse)
    sm = async_sessionmaker(engine, expire_on_commit=False)
    deps._tarefas = [
        asyncio.create_task(_conectar_broker(broker, True)),
        # o gateway só publica: limpa a outbox enviada; não tem inbox
        asyncio.create_task(executar_diario(sm, config.SCHEMA, outbox=True, inbox=False)),
        asyncio.create_task(_limpar_recibos_diario(sm)),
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
