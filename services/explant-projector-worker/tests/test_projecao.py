"""Cenários "Ping projetado" e "Operação normal" (spec read-projection).

Variáveis: TESTE_PG_PROJECTOR_DSN (papel explant_projector) e TESTE_AMQP_URL.
"""
import asyncio
import os
import pathlib
import uuid
from datetime import datetime, timedelta, timezone

import aio_pika
import pytest
from faststream.rabbit import RabbitBroker, RabbitExchange
from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine

from app.main import rodar
from explant_shared import Envelope
from explant_shared.topologia import EXCHANGE_EVENTS, canal_padrao

pytestmark = pytest.mark.integracao
DSN = os.environ.get("TESTE_PG_PROJECTOR_DSN")
AMQP = os.environ.get("TESTE_AMQP_URL")
if not (DSN and AMQP):
    pytest.skip("defina TESTE_PG_PROJECTOR_DSN e TESTE_AMQP_URL", allow_module_level=True)


async def _publica(broker, env):
    await broker.publish(
        env.para_json().encode(), exchange=RabbitExchange(EXCHANGE_EVENTS, durable=True),
        routing_key="pipeline.ping", persist=True,
    )


async def _espera(engine, n, timeout=30.0):
    fim = asyncio.get_event_loop().time() + timeout
    while asyncio.get_event_loop().time() < fim:
        async with engine.connect() as c:
            if (await c.execute(text("SELECT count(*) FROM leitura.pings"))).scalar() >= n:
                return True
        await asyncio.sleep(0.2)
    return False


async def _purga_fila():
    """Descarta pings que outras suítes deixaram na fila real (o stack roteia pipeline.ping para ela)."""
    con = await aio_pika.connect_robust(AMQP)
    async with con:
        try:
            fila = await (await con.channel()).declare_queue("projector.events", passive=True)
            await fila.purge()
        except aio_pika.exceptions.ChannelNotFoundEntity:
            pass  # fila ainda não existe: o worker a declara


@pytest.fixture
async def worker(tmp_path):
    await _purga_fila()
    engine = create_async_engine(DSN)
    async with engine.begin() as c:  # estado limpo, inclusive a trilha de migração
        await c.execute(text("DROP TABLE IF EXISTS leitura.pings"))
        await c.execute(text("DROP TABLE IF EXISTS projector.inbox"))
        await c.execute(text("DROP TABLE IF EXISTS projector.alembic_version"))
    hb = tmp_path / "heartbeat"
    tarefa = asyncio.create_task(rodar(DSN, AMQP, hb))
    pub = RabbitBroker(AMQP, default_channel=canal_padrao())
    await pub.connect()
    # espera a topologia (o consumo só começa depois da migração)
    for _ in range(150):
        if tarefa.done():
            tarefa.result()
        try:
            async with engine.connect() as c:
                await c.execute(text("SELECT 1 FROM leitura.pings LIMIT 1"))
            await asyncio.sleep(1.5)
            break
        except Exception:
            await asyncio.sleep(0.2)
    yield engine, pub, hb
    tarefa.cancel()
    await asyncio.gather(tarefa, return_exceptions=True)
    await pub.stop()
    await engine.dispose()


async def test_ping_projetado(worker):
    engine, pub, hb = worker
    env = Envelope.criar("pipeline.ping", {"sequencia": 7}, "gateway")
    await _publica(pub, env)
    assert await _espera(engine, 1)
    async with engine.connect() as c:
        r = (await c.execute(text("SELECT message_id, sequencia, occurred_at, projetado_em, atraso "
                                  "FROM leitura.pings"))).one()
        assert r.message_id == env.message_id and r.sequencia == 7
        assert r.atraso == r.projetado_em - r.occurred_at
        assert (await c.execute(text("SELECT count(*) FROM projector.inbox"))).scalar() == 1
    assert hb.exists()


async def test_operacao_normal_100_pings(worker):
    engine, pub, _ = worker
    for i in range(100):
        await _publica(pub, Envelope.criar("pipeline.ping", {"sequencia": i}, "gateway"))
    assert await _espera(engine, 100)
    async with engine.connect() as c:
        maior = (await c.execute(text("SELECT max(atraso) FROM leitura.pings"))).scalar()
    assert maior <= timedelta(seconds=5)


async def test_duplicata_e_fora_de_ordem(worker):
    engine, pub, _ = worker
    env = Envelope.criar("pipeline.ping", {"sequencia": 1}, "gateway")
    await _publica(pub, env)
    await _publica(pub, env)  # duplicata: ack sem efeito
    # mesmo message_id com occurred_at antigo (outra inbox não se aplica): upsert direto
    from app.projecao import UPSERT
    assert await _espera(engine, 1)
    antigo = env.occurred_at - timedelta(hours=1)
    async with engine.begin() as c:
        await c.execute(UPSERT, {"id": env.message_id, "seq": 99, "occ": antigo})
    async with engine.connect() as c:
        r = (await c.execute(text("SELECT sequencia, occurred_at FROM leitura.pings"))).one()
        assert r.sequencia == 1 and r.occurred_at == env.occurred_at  # o mais antigo não sobrescreve
        assert (await c.execute(text("SELECT count(*) FROM leitura.pings"))).scalar() == 1
