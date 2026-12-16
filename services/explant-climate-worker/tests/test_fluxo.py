"""Cenário "Série montada" ponta a ponta: broker real, banco real, NASA simulada (respx).

Variáveis: TESTE_PG_CLIMATE_DSN e TESTE_AMQP_URL. Pare o `explant-climate-worker` real antes (ele disputa a
fila `climate.commands`). A fila de teste liga-se a `climate.series.#` na `explant.events`: sem fila ligada,
o relay mantém o evento pendente (`relay_sem_rota`).
"""
import asyncio
import os
import uuid
from datetime import date

import aio_pika
import pytest
import respx
from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine

from app import nasa
from app.config import Config
from app.main import rodar
from conftest import comando
from explant_shared import Envelope, validar
from nasa_falsa import corpo

pytestmark = pytest.mark.integracao
DSN = os.environ.get("TESTE_PG_CLIMATE_DSN")
AMQP = os.environ.get("TESTE_AMQP_URL")
if not (DSN and AMQP):
    pytest.skip("defina TESTE_PG_CLIMATE_DSN e TESTE_AMQP_URL", allow_module_level=True)

LAT, LON = -40.0, -30.0


async def _aguarda(fn, timeout=30.0):
    fim = asyncio.get_event_loop().time() + timeout
    while asyncio.get_event_loop().time() < fim:
        try:
            if await fn():
                return True
        except Exception:  # noqa: BLE001 - ainda subindo
            pass
        await asyncio.sleep(0.3)
    return False


@pytest.fixture
async def ambiente(tmp_path):
    parar = asyncio.Event()
    tarefa = asyncio.create_task(rodar(DSN, AMQP, Config(raio_km=30, cobertura_min_horas=20, nasa_timeout_s=5),
                                       heartbeat=tmp_path / "hb", parar=parar))
    con = await aio_pika.connect_robust(AMQP)
    canal = await con.channel()

    async def fila_existe():
        await (await con.channel()).declare_queue("climate.commands", passive=True)
        return True

    assert await _aguarda(fila_existe), "worker não subiu"
    resultados = await canal.declare_queue(f"teste.climate.{uuid.uuid4().hex[:8]}", exclusive=True, auto_delete=True)
    eventos = await canal.get_exchange("explant.events", ensure=True)
    await resultados.bind(eventos, routing_key="climate.series.#")
    comandos = await canal.get_exchange("explant.commands", ensure=True)
    ids: list[str] = []

    async def enviar(env: Envelope):
        ids.append(str(env.message_id))
        await comandos.publish(
            aio_pika.Message(env.para_json().encode(), content_type="application/json",
                             message_id=str(env.message_id), correlation_id=env.correlation_id),
            routing_key=env.type)

    async def receber(timeout=20.0) -> Envelope | None:
        msg = None
        fim = asyncio.get_event_loop().time() + timeout
        while msg is None and asyncio.get_event_loop().time() < fim:
            msg = await resultados.get(fail=False)
            if msg is None:
                await asyncio.sleep(0.2)
        if msg is None:
            return None
        await msg.ack()
        return Envelope.de_json(msg.body)

    yield enviar, receber
    parar.set()
    await asyncio.wait_for(tarefa, 15)
    engine = create_async_engine(DSN)
    async with engine.begin() as c:
        await c.execute(text("DELETE FROM climate.outbox WHERE envelope->>'causation_id' = ANY(:i)"), {"i": ids})
        await c.execute(text("DELETE FROM climate.inbox WHERE message_id = ANY(CAST(:i AS uuid[]))"), {"i": ids})
        await c.execute(text("DELETE FROM climate.nasa_cache WHERE lat = :a AND lon = :o"), {"a": LAT, "o": LON})
    await engine.dispose()
    await con.close()


@respx.mock
async def test_serie_montada_152_dias_e_comando_repetido(ambiente):
    enviar, receber = ambiente
    respx.get(nasa.URL).respond(json=corpo(date(2024, 10, 15), date(2025, 3, 15)))
    env = comando(latitude=LAT, longitude=LON)
    await enviar(env)
    resp = await receber()
    assert resp is not None and resp.type == "climate.series.ready"
    assert resp.correlation_id == env.correlation_id and resp.producer == "explant-climate-worker"
    assert len(validar(resp.para_json())[1].dias) == 152
    # mesmo message_id: duplicata, sem nova publicação
    await enviar(env)
    assert await receber(timeout=3) is None


@respx.mock
async def test_intervalo_invertido_vira_failed(ambiente):
    enviar, receber = ambiente
    env = comando(latitude=LAT, longitude=LON, inicio="2025-03-15", fim="2024-10-15")
    await enviar(env)
    resp = await receber()
    assert resp is not None and resp.type == "climate.series.failed" and resp.correlation_id == env.correlation_id
    assert validar(resp.para_json())[1].motivo == "parametros_invalidos"


@respx.mock
async def test_nasa_fora_vira_failed_sem_retentativa(ambiente):
    import httpx
    enviar, receber = ambiente
    rota = respx.get(nasa.URL).mock(side_effect=httpx.ConnectTimeout("lenta"))
    await enviar(comando(latitude=LAT, longitude=LON, fim="2024-10-16"))
    resp = await receber()
    assert resp is not None and validar(resp.para_json())[1].motivo == "clima_indisponivel"
    assert await receber(timeout=8) is None and rota.call_count == 1  # nada de retentativa do broker


@respx.mock
async def test_payload_fora_do_contrato_vai_a_dlq_sem_failed(ambiente):
    enviar, receber = ambiente
    env = comando(latitude=LAT, longitude=LON, inicio="15/10/2024")
    await enviar(env)
    assert await receber(timeout=4) is None  # nenhum failed
    con = await aio_pika.connect_robust(AMQP)
    async with con:
        dlq = await (await con.channel()).declare_queue("climate.commands.dlq", passive=True)
        achou = False
        for _ in range(20):
            while (msg := await dlq.get(fail=False)) is not None:
                await msg.ack()
                achou = achou or Envelope.de_json(msg.body).message_id == env.message_id
            if achou:
                break
            await asyncio.sleep(0.3)
    assert achou
