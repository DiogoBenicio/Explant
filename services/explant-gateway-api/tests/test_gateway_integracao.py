"""Integração: postgres com o init real, RabbitMQ real; a projeção é simulada por um consumidor
que insere a linha como `explant_projector`."""
import asyncio
from datetime import date

import aio_pika
import httpx
import pytest
import pytest_asyncio
from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine

from app import config
from app.main import criar_app
from explant_shared.envelope import Envelope

from .conftest import AMQP, PG_GATEWAY, PG_PROJECTOR

pytestmark = pytest.mark.integracao


@pytest_asyncio.fixture
async def projetor_engine():
    eng = create_async_engine(PG_PROJECTOR)
    async with eng.begin() as con:
        await con.exec_driver_sql(
            "CREATE TABLE IF NOT EXISTS leitura.pings (message_id uuid PRIMARY KEY, sequencia integer NOT NULL, "
            "occurred_at timestamptz NOT NULL, projetado_em timestamptz NOT NULL, "
            "atraso interval GENERATED ALWAYS AS (projetado_em - occurred_at) STORED)"
        )
        await con.exec_driver_sql("DELETE FROM leitura.pings")
    yield eng
    await eng.dispose()


@pytest_asyncio.fixture
async def app_viva(monkeypatch, projetor_engine):
    monkeypatch.setenv("EXPLANT_DATABASE_DSN", PG_GATEWAY)
    monkeypatch.setenv("EXPLANT_BROKER_URL", AMQP)
    app = criar_app()
    async with app.router.lifespan_context(app):
        for _ in range(100):  # espera o broker conectar
            if await app.state.deps.broker.ping(timeout=1) is True:
                break
            await asyncio.sleep(0.1)
        yield app


def cliente(app):
    return httpx.AsyncClient(transport=httpx.ASGITransport(app=app, raise_app_exceptions=False), base_url="http://t", timeout=30)


@pytest_asyncio.fixture
async def projecao_simulada(projetor_engine):
    """Consumidor que faz o papel do projector: insere a linha em leitura ao ver o ping."""
    con = await aio_pika.connect_robust(AMQP)
    canal = await con.channel()
    ex = await canal.declare_exchange("explant.events", aio_pika.ExchangeType.TOPIC, durable=True)
    fila = await canal.declare_queue("teste.projecao", exclusive=True, auto_delete=True)
    await fila.bind(ex, routing_key="pipeline.ping")

    async def tratar(msg: aio_pika.IncomingMessage):
        async with msg.process():
            env = Envelope.de_json(msg.body)
            async with projetor_engine.begin() as c:
                await c.execute(
                    text("INSERT INTO leitura.pings (message_id, sequencia, occurred_at, projetado_em) "
                         "VALUES (CAST(:m AS uuid), :s, :o, now())"),
                    {"m": str(env.message_id), "s": env.payload.get("sequencia", 0), "o": env.occurred_at},
                )

    tag = await fila.consume(tratar)
    yield
    await fila.cancel(tag)
    await con.close()


async def test_saude_com_dependencias_reais(app_viva):
    async with cliente(app_viva) as c:
        r = await c.get("/api/health")
    assert r.status_code == 200
    assert r.json()["dependencias"] == {"broker": "ok", "database": "ok"}


async def test_migracao_idempotente_e_outbox_existe(app_viva):
    from app.migracao import migrar
    await migrar(app_viva.state.deps.engine)  # segunda execução não falha
    async with app_viva.state.deps.engine.connect() as con:
        assert (await con.execute(text("SELECT count(*) FROM gateway.outbox"))).scalar() is not None


async def test_broker_fora_com_broker_real(app_viva):
    await app_viva.state.deps.broker.stop()
    async with cliente(app_viva) as c:
        r = await c.get("/api/health")
    assert r.status_code == 503
    assert r.json()["dependencias"]["broker"] == "indisponivel"


async def test_caminho_integro(app_viva, projecao_simulada):
    async with cliente(app_viva) as c:
        r = await c.post("/api/health/pipeline")
    assert r.status_code == 200, r.text
    corpo = r.json()
    assert corpo["status"] == "ok" and 0 <= corpo["atraso_ms"] < 5000


async def test_projecao_parada(app_viva, monkeypatch):
    monkeypatch.setattr(config, "ESPERA_PIPELINE_S", 1.5)  # a espera real é 10 s; encurtada só no teste
    async with cliente(app_viva) as c:
        r = await c.post("/api/health/pipeline")
    assert r.status_code == 504
    assert r.json() == {"error": "Projeção não confirmou em 10 s"}


async def test_gateway_nao_escreve_em_leitura(app_viva):
    from sqlalchemy.exc import DBAPIError
    with pytest.raises(DBAPIError):
        async with app_viva.state.deps.engine.begin() as con:
            await con.execute(text("DELETE FROM leitura.pings"))


async def test_eco_sse_sem_atraso(app_viva):
    """O httpx não faz streaming via ASGITransport; lê-se o primeiro chunk do corpo da rota direto."""
    app = criar_app(app_viva.state.deps, teste_sse=True)
    rota = next(r for r in app.routes if r.path == "/api/teste/eco/events")
    resp = await rota.endpoint()
    assert resp.media_type == "text/event-stream"
    assert resp.headers["x-accel-buffering"] == "no"
    primeiro = await asyncio.wait_for(resp.body_iterator.__anext__(), timeout=1)
    assert "data:" in primeiro
    await resp.body_iterator.aclose()


async def test_limite_por_ip_com_banco_real(monkeypatch):
    """Migração 0003 + contagem real; exige `leitura.simulacao` (migração 0005 do projector aplicada)."""
    import uuid as _uuid
    from app import simulacao
    from app.migracao import migrar
    from app.simulacao import LimiteEmAndamento, registrar_pedido

    async def sem_outbox(*a, **k):  # não publica no stack real (o relay do gateway vivo mandaria ao worker)
        return None

    monkeypatch.setattr(simulacao, "gravar_na_outbox", sem_outbox)
    eng = create_async_engine(PG_GATEWAY)
    ip = None
    try:
        await migrar(eng)
        async with eng.connect() as con:
            existe = (await con.execute(text("SELECT to_regclass('leitura.simulacao')"))).scalar()
        if existe is None:
            pytest.skip("leitura.simulacao ausente (projector 0005 não aplicado)")
        ip = simulacao.hash_ip(f"teste-{_uuid.uuid4()}")
        base = {"regiao": 60, "dt_i": date(2024, 10, 15), "dt_f": date(2025, 3, 15), "daily": True,
                "agua": "FC", "crop": "Maize"}
        ids = [await registrar_pedido(eng, base, None, ip, limite=2) for _ in range(2)]
        with pytest.raises(LimiteEmAndamento):
            await registrar_pedido(eng, base, None, ip, limite=2)
        # vaga liberada: um dos pedidos ganha projeção final (feita pelo papel do projector)
        proj = create_async_engine(PG_PROJECTOR)
        try:
            async with proj.begin() as con:
                await con.execute(text(
                    "INSERT INTO leitura.simulacao (id, status, seq, transicoes, atualizado_em) "
                    "VALUES (CAST(:i AS uuid), 'falhou', 2, '[]'::jsonb, now())"), {"i": ids[0]})
            await registrar_pedido(eng, base, None, ip, limite=2)
        finally:
            async with proj.begin() as con:
                await con.execute(text("DELETE FROM leitura.simulacao WHERE id = CAST(:i AS uuid)"), {"i": ids[0]})
            await proj.dispose()
    finally:
        if ip:
            async with eng.begin() as con:
                await con.execute(text("DELETE FROM gateway.simulacao_pedido WHERE ip_hash = :h"), {"h": ip})
        await eng.dispose()
