"""Fixtures da integração: Postgres e RabbitMQ reais.

Variáveis: TESTE_PG_DSN (postgresql+asyncpg://...) e TESTE_AMQP_URL (amqp://...).
Sem elas, os testes de integração são pulados.
"""
import os

import pytest
import pytest_asyncio
from faststream.rabbit import RabbitBroker
from sqlalchemy import text
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from explant_shared.inbox import ddl_inbox
from explant_shared.outbox import criar_outbox
from explant_shared.topologia import canal_padrao

PG = os.environ.get("TESTE_PG_DSN")
AMQP = os.environ.get("TESTE_AMQP_URL")
SCHEMA = "teste"            # outbox
SCHEMA_C = "t_consumidor"   # inbox/efeitos do consumidor
SCHEMA_B = "t_consumidor_b"  # cada serviço tem a própria inbox


@pytest.fixture(autouse=True)
def _exige_ambiente():
    if not (PG and AMQP):
        pytest.skip("defina TESTE_PG_DSN e TESTE_AMQP_URL")


@pytest_asyncio.fixture
async def engine():
    eng = create_async_engine(PG)
    async with eng.begin() as con:
        await con.exec_driver_sql(f"DROP SCHEMA IF EXISTS {SCHEMA} CASCADE")
        await criar_outbox(con, SCHEMA)
    yield eng
    await eng.dispose()


@pytest_asyncio.fixture
async def banco():
    eng = create_async_engine(PG)
    async with eng.begin() as c:
        for s in (SCHEMA_C, SCHEMA_B):
            await c.execute(text(f"CREATE SCHEMA IF NOT EXISTS {s}"))
            await c.execute(text(ddl_inbox(s)))
        await c.execute(text(f"CREATE TABLE IF NOT EXISTS {SCHEMA_C}.efeito (message_id uuid, consumidor text)"))
        await c.execute(text(f"CREATE TABLE IF NOT EXISTS {SCHEMA_C}.outbox "
                             "(id bigserial primary key, enviado_em timestamptz)"))
    yield async_sessionmaker(eng, expire_on_commit=False)
    await eng.dispose()


@pytest_asyncio.fixture
async def broker():
    b = RabbitBroker(AMQP, default_channel=canal_padrao())
    yield b
    await b.stop()
