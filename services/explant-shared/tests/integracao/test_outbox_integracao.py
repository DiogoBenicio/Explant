import asyncio
import os
import pathlib
import uuid

import pytest
from faststream.rabbit import RabbitBroker
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession
import aio_pika

from explant_shared.envelope import Envelope
from explant_shared.outbox import gravar_na_outbox
from explant_shared.publicador import Publicador
from explant_shared.relay import Relay
from explant_shared.topologia import EXCHANGE_COMMANDS, canal_padrao, exchanges
from tests.integracao.conftest import AMQP, SCHEMA

pytestmark = pytest.mark.integracao
FILA = "teste.outbox"


def _env(n=0):
    return Envelope.criar("pipeline.ping", {"n": n}, producer="teste")


async def _preparar_fila():
    con = await aio_pika.connect_robust(AMQP)
    async with con:
        ch = await con.channel()
        ex = await ch.declare_exchange("explant.events", aio_pika.ExchangeType.TOPIC, durable=True)
        q = await ch.declare_queue(FILA, durable=True)
        await q.purge()
        await q.bind(ex, "#")


async def _drenar() -> list[dict]:
    con = await aio_pika.connect_robust(AMQP)
    async with con:
        ch = await con.channel()
        q = await ch.declare_queue(FILA, durable=True)
        out = []
        while (m := await q.get(fail=False)) is not None:
            out.append(m.body.decode())
            await m.ack()
        return out


async def _contar(engine, filtro):
    async with engine.connect() as con:
        return (await con.execute(text(f"SELECT count(*) FROM {SCHEMA}.outbox WHERE {filtro}"))).scalar()


async def test_commit_publica_na_ordem(engine):
    await _preparar_fila()
    broker = RabbitBroker(AMQP)
    await broker.start()
    relay = Relay(engine, Publicador(broker), SCHEMA)
    relay.iniciar()
    try:
        envs = [_env(i) for i in range(5)]
        async with AsyncSession(engine) as s, s.begin():
            for e in envs:
                await gravar_na_outbox(s, e, "explant.events", "teste.ping", SCHEMA)
        for _ in range(50):  # acordado por NOTIFY, bem antes da varredura
            if await _contar(engine, "enviado_em IS NULL") == 0:
                break
            await asyncio.sleep(0.1)
        assert await _contar(engine, "enviado_em IS NULL") == 0
    finally:
        await relay.parar()
        await broker.stop()
    corpos = await _drenar()
    assert [Envelope.de_json(c).message_id for c in corpos] == [e.message_id for e in envs]


async def test_falha_antes_do_commit_nao_publica(engine):
    await _preparar_fila()
    broker = RabbitBroker(AMQP)
    await broker.start()
    relay = Relay(engine, Publicador(broker), SCHEMA)
    relay.iniciar()
    try:
        with pytest.raises(RuntimeError):
            async with AsyncSession(engine) as s, s.begin():
                await gravar_na_outbox(s, _env(), "explant.events", "teste.ping", SCHEMA)
                raise RuntimeError("falha do efeito")
        await asyncio.sleep(2.5)  # mais de uma varredura
    finally:
        await relay.parar()
        await broker.stop()
    assert await _contar(engine, "true") == 0
    assert await _drenar() == []


class _Quebrado:
    async def publicar(self, *a):
        raise ConnectionError("broker fora")


async def test_falha_incrementa_tentativas_sem_perder(engine):
    async with AsyncSession(engine) as s, s.begin():
        await gravar_na_outbox(s, _env(), "explant.events", "teste.ping", SCHEMA)
    relay = Relay(engine, _Quebrado(), SCHEMA)
    assert await relay.processar_lote() == 0
    assert await relay.processar_lote() == 0
    assert await _contar(engine, "enviado_em IS NULL AND tentativas = 2") == 1


async def test_dois_relays_nao_duplicam(engine):
    await _preparar_fila()
    broker = RabbitBroker(AMQP)
    await broker.start()
    async with AsyncSession(engine) as s, s.begin():
        for i in range(30):
            await gravar_na_outbox(s, _env(i), "explant.events", "teste.ping", SCHEMA)
    pub = Publicador(broker)
    a, b = Relay(engine, pub, SCHEMA, lote=5), Relay(engine, pub, SCHEMA, lote=5)
    await asyncio.gather(*(x.processar_lote() for x in (a, b, a, b, a, b, a, b)))
    await broker.stop()
    corpos = await _drenar()
    ids = [Envelope.de_json(c).message_id for c in corpos]
    assert len(ids) == len(set(ids)) == 30


@pytest.mark.skipif(not os.environ.get("SINAL_DIR"), reason="orquestrado por scripts de resiliência no host")
async def test_broker_fora_30s_sem_perda(engine):
    """O host para o rabbit ao ver `pronto` e o religa, criando `voltou`."""
    sinal = pathlib.Path(os.environ["SINAL_DIR"])
    await _preparar_fila()
    broker = RabbitBroker(AMQP)
    await broker.start()
    relay = Relay(engine, Publicador(broker), SCHEMA)
    relay.iniciar()
    try:
        (sinal / "pronto").touch()
        for _ in range(300):
            if (sinal / "parado").exists():
                break
            await asyncio.sleep(0.1)
        assert (sinal / "parado").exists()
        envs = [_env(i) for i in range(20)]
        async with AsyncSession(engine) as s, s.begin():
            for e in envs:
                await gravar_na_outbox(s, e, "explant.events", "teste.ping", SCHEMA)
        await asyncio.sleep(3)
        assert await _contar(engine, "enviado_em IS NULL") == 20  # nada enviado, nada perdido
        for _ in range(900):
            if (sinal / "voltou").exists():
                break
            await asyncio.sleep(0.1)
        for _ in range(300):
            if await _contar(engine, "enviado_em IS NULL") == 0:
                break
            await asyncio.sleep(0.2)
        assert await _contar(engine, "enviado_em IS NULL") == 0
        assert await _contar(engine, "tentativas > 0") >= 1
    finally:
        await relay.parar()
        await broker.stop()
    ids = [Envelope.de_json(c).message_id for c in await _drenar()]
    assert ids == [e.message_id for e in envs]


async def test_evento_sem_fila_ligada_nao_e_marcado_como_enviado(engine):
    broker = RabbitBroker(AMQP, default_channel=canal_padrao())
    await broker.start()
    try:
        await broker.declare_exchange(exchanges()[EXCHANGE_COMMANDS])
        async with AsyncSession(engine) as s, s.begin():
            await gravar_na_outbox(s, _env(), EXCHANGE_COMMANDS, f"teste.sem.rota.{uuid.uuid4().hex}", SCHEMA)
        relay = Relay(engine, Publicador(broker), SCHEMA)
        assert await relay.processar_lote() == 0
        assert await relay.processar_lote() == 0
    finally:
        await broker.stop()
    assert await _contar(engine, "enviado_em IS NULL AND tentativas = 2") == 1


async def test_linha_invalida_e_isolada_e_nao_trava_as_seguintes(engine):
    await _preparar_fila()
    broker = RabbitBroker(AMQP, default_channel=canal_padrao())
    await broker.start()
    try:
        async with engine.begin() as con:
            await con.execute(text(
                f"INSERT INTO {SCHEMA}.outbox (envelope, exchange, routing_key) "
                "VALUES ('{\"lixo\": 1}'::jsonb, 'explant.events', 'teste.ping')"))
        boa = _env()
        async with AsyncSession(engine) as s, s.begin():
            await gravar_na_outbox(s, boa, "explant.events", "teste.ping", SCHEMA)
        relay = Relay(engine, Publicador(broker), SCHEMA)
        assert await relay.processar_lote() == 1
    finally:
        await broker.stop()
    assert await _contar(engine, "enviado_em IS NULL AND tentativas = 1") == 1
    assert [Envelope.de_json(c).message_id for c in await _drenar()] == [boa.message_id]
