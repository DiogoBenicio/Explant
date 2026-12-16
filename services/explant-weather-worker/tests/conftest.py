import os

import pytest
import pytest_asyncio
from sqlalchemy import text
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.http import reiniciar_limites
from app.migracao import migrar

DSN = os.environ.get("TESTE_WEATHER_PG_DSN")


@pytest_asyncio.fixture
async def engine():
    """Banco do clima limpo (schema `clima` recriado). Só use contra um banco de teste."""
    if not DSN:
        pytest.skip("TESTE_WEATHER_PG_DSN não definido")
    eng = create_async_engine(DSN)
    async with eng.begin() as con:
        await con.execute(text("DROP SCHEMA IF EXISTS clima CASCADE"))
    await migrar(eng)
    yield eng
    async with eng.begin() as con:
        await con.execute(text("DROP SCHEMA IF EXISTS clima CASCADE"))
    await eng.dispose()


@pytest.fixture
def sm(engine):
    return async_sessionmaker(engine, expire_on_commit=False)


@pytest.fixture(autouse=True)
def _limites_http_limpos():
    """O registro de limitadores por host é global: um `AsyncLimiter` não pode atravessar loops de teste."""
    reiniciar_limites()
    yield
