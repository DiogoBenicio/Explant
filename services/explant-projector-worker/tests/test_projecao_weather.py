"""Cenários weather da spec read-projection: lote, duplicata, versão antiga, observação antes da estação.

Variáveis: TESTE_PG_PROJECTOR_DSN, TESTE_AMQP_URL; TESTE_PG_GATEWAY_DSN/TESTE_PG_CLIMATE_DSN (opcionais, SELECT).
"""
import asyncio
import os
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

HORA0 = datetime(2026, 3, 1, 0, tzinfo=timezone.utc)
TABELAS = ("estacao", "observacao_horaria", "fonte_saude")


async def _publica(broker, env):
    await broker.publish(
        env.para_json().encode(), exchange=RabbitExchange(EXCHANGE_EVENTS, durable=True),
        routing_key=env.type, persist=True,
    )


def _env(tipo, payload, occurred_at=None):
    env = Envelope.criar(tipo, payload, "weather-worker")
    return env.model_copy(update={"occurred_at": occurred_at}) if occurred_at else env


def _obs(codigo, hora, chuva):
    return {"codigo": codigo, "hora_utc": hora.isoformat(), "chuva_mm": chuva}


async def _conta(engine, tabela, timeout=30.0, minimo=1):
    fim = asyncio.get_event_loop().time() + timeout
    while asyncio.get_event_loop().time() < fim:
        async with engine.connect() as c:
            n = (await c.execute(text(f"SELECT count(*) FROM leitura.{tabela}"))).scalar()
        if n >= minimo:
            return n
        await asyncio.sleep(0.2)
    return 0


async def _purga_fila():
    con = await aio_pika.connect_robust(AMQP)
    async with con:
        try:
            fila = await (await con.channel()).declare_queue("projector.events", passive=True)
            await fila.purge()
        except aio_pika.exceptions.ChannelNotFoundEntity:
            pass


@pytest.fixture
async def worker(tmp_path):
    await _purga_fila()
    engine = create_async_engine(DSN)
    async with engine.begin() as c:
        for t in ("pings", *TABELAS):
            await c.execute(text(f"DROP TABLE IF EXISTS leitura.{t}"))
        await c.execute(text("DROP TABLE IF EXISTS projector.inbox"))
        await c.execute(text("DROP TABLE IF EXISTS projector.alembic_version"))
    tarefa = asyncio.create_task(rodar(DSN, AMQP, tmp_path / "heartbeat"))
    pub = RabbitBroker(AMQP, default_channel=canal_padrao())
    await pub.connect()
    for _ in range(150):
        if tarefa.done():
            tarefa.result()
        try:
            async with engine.connect() as c:
                await c.execute(text("SELECT 1 FROM leitura.fonte_saude LIMIT 1"))
            await asyncio.sleep(1.5)
            break
        except Exception:
            await asyncio.sleep(0.2)
    yield engine, pub
    tarefa.cancel()
    await asyncio.gather(tarefa, return_exceptions=True)
    await pub.stop()
    await engine.dispose()


async def test_lote_de_500_projetado(worker):
    engine, pub = worker
    obs = [_obs("A1", HORA0 + timedelta(hours=i), float(i)) for i in range(500)]
    await _publica(pub, _env("weather.observation.collected", {"fonte": "teste", "observacoes": obs}))
    assert await _conta(engine, "observacao_horaria", minimo=500) == 500


async def test_evento_duplicado_sem_linhas_duplicadas(worker):
    engine, pub = worker
    env = _env("weather.observation.collected",
               {"fonte": "teste", "observacoes": [_obs("A1", HORA0, 1.0), _obs("A1", HORA0 + timedelta(hours=1), 2.0)]})
    await _publica(pub, env)
    await _publica(pub, env)
    # copia com outro message_id e mesmo conteúdo: PK impede duplicar linhas
    await _publica(pub, _env("weather.observation.collected",
                             {"fonte": "teste", "observacoes": [_obs("A1", HORA0, 1.0)]}, env.occurred_at))
    assert await _conta(engine, "observacao_horaria", minimo=2) == 2
    await asyncio.sleep(2)
    assert await _conta(engine, "observacao_horaria") == 2
    async with engine.connect() as c:
        assert (await c.execute(text("SELECT count(*) FROM projector.inbox"))).scalar() == 2


async def test_versao_antiga_chega_depois(worker):
    engine, pub = worker
    t = datetime(2026, 3, 1, 10, 20, tzinfo=timezone.utc)
    nova = _env("weather.observation.collected", {"fonte": "teste", "observacoes": [_obs("A1", HORA0, 20.0)]}, t)
    velha = _env("weather.observation.collected", {"fonte": "teste", "observacoes": [_obs("A1", HORA0, 5.0)]},
                 t - timedelta(minutes=15))
    await _publica(pub, nova)
    assert await _conta(engine, "observacao_horaria") == 1
    await _publica(pub, velha)
    async with engine.connect() as c:
        for _ in range(100):
            if (await c.execute(text("SELECT count(*) FROM projector.inbox"))).scalar() >= 2:
                break
            await asyncio.sleep(0.2)
            await c.rollback()
    async with engine.connect() as c:
        r = (await c.execute(text("SELECT chuva_mm, occurred_at FROM leitura.observacao_horaria"))).one()
    assert r.chuva_mm == 20.0 and r.occurred_at == t


async def test_observacao_antes_da_estacao_e_demais_tipos(worker):
    engine, pub = worker
    await _publica(pub, _env("weather.observation.collected", {"fonte": "teste", "observacoes": [_obs("Z9", HORA0, 1.0)]}))
    assert await _conta(engine, "observacao_horaria") == 1
    assert await _conta(engine, "estacao", timeout=0.5, minimo=1) == 0
    await _publica(pub, _env("weather.station.discovered",
                             {"fonte": "teste", "codigo": "Z9", "nome": "Zona", "lat": -22.9, "lon": -43.2,
                              "metadados": {"k": 1}}))
    assert await _conta(engine, "estacao") == 1
    agora = datetime.now(timezone.utc)
    await _publica(pub, _env("weather.source.health",
                             {"fonte": "teste", "nome": "T", "habilitada": True, "status": "ok", "ultimo_sucesso": agora.isoformat(),
                              "execucao": {"inicio": agora.isoformat(), "fim": agora.isoformat(), "requisicoes": 2,
                                           "gravadas": 3, "erros": 0}}))
    assert await _conta(engine, "fonte_saude") == 1
    async with engine.connect() as c:
        r = (await c.execute(text("SELECT status, execucao->>'gravadas' g FROM leitura.fonte_saude"))).one()
        assert r.status == "ok" and r.g == "3"
        assert (await c.execute(text("SELECT metadados->>'k' FROM leitura.estacao"))).scalar() == "1"


@pytest.mark.parametrize("var", ["TESTE_PG_GATEWAY_DSN", "TESTE_PG_CLIMATE_DSN"])
async def test_leitores_selecionam_tabelas_novas(worker, var):
    dsn = os.environ.get(var)
    if not dsn:
        pytest.skip(f"defina {var}")
    eng = create_async_engine(dsn)
    async with eng.connect() as c:
        for t in TABELAS:
            await c.execute(text(f"SELECT * FROM leitura.{t} LIMIT 1"))
    await eng.dispose()
