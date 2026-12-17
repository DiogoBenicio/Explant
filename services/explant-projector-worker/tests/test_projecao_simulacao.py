"""Cenários simulation da spec read-projection: concluída, fora de ordem e retenção.

Variáveis: TESTE_PG_PROJECTOR_DSN, TESTE_AMQP_URL. Pare o projector real antes (disputa projector.events).
"""
import asyncio
import os
import uuid
from datetime import datetime, timedelta, timezone

import aio_pika
import pytest
from faststream.rabbit import RabbitBroker, RabbitExchange
from sqlalchemy import text
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.main import limpar_simulacoes, rodar
from explant_shared import Envelope
from explant_shared.topologia import EXCHANGE_EVENTS, canal_padrao

pytestmark = pytest.mark.integracao
DSN = os.environ.get("TESTE_PG_PROJECTOR_DSN")
AMQP = os.environ.get("TESTE_AMQP_URL")
if not (DSN and AMQP):
    pytest.skip("defina TESTE_PG_PROJECTOR_DSN e TESTE_AMQP_URL", allow_module_level=True)

T0 = datetime(2026, 3, 1, 12, 0, tzinfo=timezone.utc)
RESULTADO = {"crescimento": [{"dia": 1, "biomassa": 0.5}], "solo": {"textura": "argila"}}


async def _publica(broker, tipo, payload, occurred_at):
    env = Envelope.criar(tipo, payload, "simulation-worker").model_copy(update={"occurred_at": occurred_at})
    await broker.publish(
        env.para_json().encode(), exchange=RabbitExchange(EXCHANGE_EVENTS, durable=True),
        routing_key=tipo, persist=True,
    )


async def _purga_fila():
    con = await aio_pika.connect_robust(AMQP)
    async with con:
        try:
            fila = await (await con.channel()).declare_queue("projector.events", passive=True)
            await fila.purge()
        except aio_pika.exceptions.ChannelNotFoundEntity:
            pass


async def _linha(engine, sid, predicado, timeout=30.0):
    fim = asyncio.get_event_loop().time() + timeout
    r = None
    while asyncio.get_event_loop().time() < fim:
        async with engine.connect() as c:
            r = (await c.execute(text("SELECT * FROM leitura.simulacao WHERE id = :i"), {"i": sid})).mappings().first()
        if r and predicado(r):
            return r
        await asyncio.sleep(0.2)
    return r


@pytest.fixture
async def worker(tmp_path):
    await _purga_fila()
    engine = create_async_engine(DSN)
    async with engine.begin() as c:
        await c.execute(text("DROP TABLE IF EXISTS leitura.simulacao"))
        for t in ("pings", "estacao", "observacao_horaria", "fonte_saude"):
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
                await c.execute(text("SELECT 1 FROM leitura.simulacao LIMIT 1"))
            await asyncio.sleep(1.5)
            break
        except Exception:
            await asyncio.sleep(0.2)
    yield engine, pub
    tarefa.cancel()
    await asyncio.gather(tarefa, return_exceptions=True)
    await pub.stop()
    await engine.dispose()


async def test_simulacao_concluida_projetada(worker):
    engine, pub = worker
    sid = uuid.uuid4()
    await _publica(pub, "simulation.status_changed", {"simulacao_id": str(sid), "status": "recebida", "seq": 1}, T0)
    await _publica(pub, "simulation.completed", {"simulacao_id": str(sid), "seq": 4, "resultado": RESULTADO},
                   T0 + timedelta(seconds=5))
    r = await _linha(engine, sid, lambda r: r["status"] == "concluida")
    assert r["status"] == "concluida" and r["seq"] == 4
    assert r["resultado"] == RESULTADO and r["erro"] is None
    assert [t["seq"] for t in sorted(r["transicoes"], key=lambda t: t["seq"])] == [1, 4]


async def test_transicao_fora_de_ordem(worker):
    engine, pub = worker
    sid = uuid.uuid4()
    await _publica(pub, "simulation.completed", {"simulacao_id": str(sid), "seq": 4, "resultado": RESULTADO},
                   T0 + timedelta(seconds=5))
    assert await _linha(engine, sid, lambda r: r["status"] == "concluida")
    chegada = {"simulacao_id": str(sid), "status": "clima_solicitado", "seq": 2}
    await _publica(pub, "simulation.status_changed", chegada, T0 + timedelta(seconds=1))
    await _publica(pub, "simulation.status_changed", chegada, T0 + timedelta(seconds=1))  # repetida: sem duplicar seq
    r = await _linha(engine, sid, lambda r: len(r["transicoes"]) >= 2)
    await asyncio.sleep(1.5)
    r = await _linha(engine, sid, lambda r: True)
    assert r["status"] == "concluida" and r["seq"] == 4 and r["resultado"] == RESULTADO
    assert sorted(t["seq"] for t in r["transicoes"]) == [2, 4]
    t2 = next(t for t in r["transicoes"] if t["seq"] == 2)
    assert t2["status"] == "clima_solicitado"
    assert datetime.fromisoformat(t2["instante"]) == T0 + timedelta(seconds=1)


async def test_falha_projeta_erro_e_nao_regride(worker):
    engine, pub = worker
    sid = uuid.uuid4()
    await _publica(pub, "simulation.failed", {"simulacao_id": str(sid), "seq": 3, "motivo": "clima_indisponivel",
                   "error": "Clima indisponível", "datas_ausentes": ["2026-01-02"]}, T0)
    r = await _linha(engine, sid, lambda r: r["status"] == "falhou")
    assert r["erro"]["motivo"] == "clima_indisponivel" and r["erro"]["datas_ausentes"] == ["2026-01-02"]
    await _publica(pub, "simulation.status_changed", {"simulacao_id": str(sid), "status": "simulando", "seq": 4}, T0)
    r = await _linha(engine, sid, lambda r: len(r["transicoes"]) >= 2)
    assert r["status"] == "falhou" and r["seq"] == 3


async def test_retencao_das_simulacoes(worker):
    engine, _ = worker
    velha, nova = uuid.uuid4(), uuid.uuid4()
    async with engine.begin() as c:
        await c.execute(text(
            "INSERT INTO leitura.simulacao (id, status, seq, atualizado_em) VALUES "
            "(:v, 'concluida', 4, now() - interval '8 days'), (:n, 'concluida', 4, now() - interval '1 day')"),
            {"v": velha, "n": nova})
    apagados = await limpar_simulacoes(async_sessionmaker(engine, expire_on_commit=False))
    assert apagados == 1
    async with engine.connect() as c:
        ids = {r[0] for r in await c.execute(text("SELECT id FROM leitura.simulacao"))}
    assert ids == {nova}
