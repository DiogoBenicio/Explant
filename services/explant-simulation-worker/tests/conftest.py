"""Fixtures dos testes da saga. Integração: Postgres e RabbitMQ reais (TESTE_PG_DSN admin, TESTE_AMQP_URL).

O schema da saga é um `t_sim_<hex>` criado e apagado por teste (o `simulacao` real nunca é tocado, para o
relay do worker em execução não publicar mensagens de teste).
"""
import os
import uuid
from datetime import date, datetime, timedelta, timezone

import pytest
import pytest_asyncio
from faststream.rabbit import RabbitBroker
from sqlalchemy import text
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from explant_shared import Envelope
from explant_shared.topologia import canal_padrao
from explant_simulation.config import Config
from explant_simulation.esquema import ddl_saga

PG = os.environ.get("TESTE_PG_DSN")
AMQP = os.environ.get("TESTE_AMQP_URL")
T0 = datetime(2025, 6, 1, 12, 0, tzinfo=timezone.utc)


@pytest.fixture
def exige_pg():
    if not PG:
        pytest.skip("defina TESTE_PG_DSN (e TESTE_AMQP_URL para o pico)")


@pytest_asyncio.fixture
async def banco(exige_pg):
    """(sessionmaker, schema) com saga, outbox e inbox vazias."""
    schema = f"t_sim_{uuid.uuid4().hex[:8]}"
    eng = create_async_engine(PG)
    async with eng.begin() as con:
        for comando in ddl_saga(schema, com_schema=True):
            await con.execute(text(comando))
    yield async_sessionmaker(eng, expire_on_commit=False), schema
    async with eng.begin() as con:
        await con.execute(text(f"DROP SCHEMA {schema} CASCADE"))
    await eng.dispose()


@pytest_asyncio.fixture
async def broker():
    if not AMQP:
        pytest.skip("defina TESTE_AMQP_URL")
    b = RabbitBroker(AMQP, default_channel=canal_padrao())
    yield b
    await b.stop()


class Relogio:
    """Relógio da saga: avança sem dormir."""

    def __init__(self):
        self.agora = T0

    def __call__(self):
        return self.agora

    def avancar(self, s: float):
        self.agora += timedelta(seconds=s)


class ModeloFalso:
    """Executor injetável (sem AquaCrop): conta chamadas e pode falhar, esperar ou observar."""

    def __init__(self, erro: Exception | None = None, durante=None):
        self.chamadas = 0
        self.erro = erro
        self.durante = durante  # corrotina chamada com os parâmetros, enquanto o "modelo" roda

    async def __call__(self, parametros: dict, dias: list[dict]) -> dict:
        self.chamadas += 1
        if self.durante is not None:
            await self.durante(parametros)
        if self.erro is not None:
            raise self.erro
        return {"crescimento": [{"alt_cm": 1.0, "bio_ton": 0.1}] * len(dias), "solo": {"regiao": "X", "prod": 5.0}}


def run(regiao=60, correlation_id=None, ocorrido=T0, **kw) -> Envelope:
    p = {"simulacao_id": str(uuid.uuid4()), "regiao": regiao, "dt_i": "2024-10-15", "dt_f": "2024-10-17",
         "daily": True, "agua": "FC", "crop": "Maize"}
    p.update(kw)
    env = Envelope.criar("simulation.run", p, "explant-gateway-api", correlation_id=correlation_id)
    return env.model_copy(update={"occurred_at": ocorrido})


def dia(d: date) -> dict:
    o = "nasa_power"
    return {"data": d.isoformat(), "tmax_c": 30.0, "tmin_c": 18.0, "chuva_mm": 1.0, "rs_mj_m2": 20.0, "et0_mm": 4.0,
            "origem": {"tmax_c": o, "tmin_c": o, "chuva_mm": o, "rs_mj_m2": o}}


def ready(build: Envelope) -> Envelope:
    dias = [dia(date(2024, 10, 15) + timedelta(days=i)) for i in range(3)]
    return Envelope.criar("climate.series.ready", {"dias": dias}, "explant-climate-worker", origem=build)


def falha_clima(build: Envelope, motivo: str, datas=()) -> Envelope:
    return Envelope.criar("climate.series.failed", {"motivo": motivo, "datas_ausentes": list(datas)},
                          "explant-climate-worker", origem=build)
