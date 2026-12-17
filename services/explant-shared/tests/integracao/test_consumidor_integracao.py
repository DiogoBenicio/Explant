"""Integração do consumidor: RabbitMQ e Postgres reais.

Fixtures (engine, banco, broker) e variáveis TESTE_* em conftest.py.
"""
import asyncio
import uuid

import pytest
from faststream.rabbit import RabbitBroker, RabbitExchange, RabbitQueue
from sqlalchemy import text

from explant_shared import Envelope
from explant_shared.consumidor import HEADER_MOTIVO, HEADER_TENTATIVA, Consumidor, iniciar
from explant_shared.limpeza import limpar
from tests.integracao.conftest import AMQP, SCHEMA_B, SCHEMA_C as SCHEMA
from explant_shared.topologia import EXCHANGE_COMMANDS, EXCHANGE_EVENTS, Fila, canal_padrao, parse_atrasos

pytestmark = pytest.mark.integracao

ATRASOS = tuple(parse_atrasos("1s,2s,3s"))


def _sufixo():
    return uuid.uuid4().hex[:8]


def _env():
    return Envelope.criar("pipeline.ping", {"sequencia": 1}, "gateway")


async def _publica(broker, env, exchange=EXCHANGE_EVENTS, headers=None, corpo=None):
    await broker.publish(
        corpo if corpo is not None else env.para_json().encode(),
        exchange=RabbitExchange(exchange, durable=True), routing_key="teste.ping",
        headers=headers, persist=True,
    )


async def _espera(cond, timeout=20.0):
    fim = asyncio.get_event_loop().time() + timeout
    while asyncio.get_event_loop().time() < fim:
        if await cond():
            return True
        await asyncio.sleep(0.1)
    return False


def _handler(nome="c", falhas=0, contador=None):
    contador = contador if contador is not None else {"n": 0}

    async def h(sessao, env, payload):
        contador["n"] += 1
        if contador["n"] <= falhas:
            raise RuntimeError("banco fora")
        await sessao.execute(text(f"INSERT INTO {SCHEMA}.efeito VALUES (:m, :c)"),
                             {"m": env.message_id, "c": nome})
    return h


async def _efeitos(banco, env, consumidor=None):
    async with banco() as s:
        q = f"SELECT count(*) FROM {SCHEMA}.efeito WHERE message_id = :m"
        p = {"m": env.message_id}
        if consumidor:
            q += " AND consumidor = :c"
            p["c"] = consumidor
        return (await s.execute(text(q), p)).scalar_one()


def _passiva(nome):
    return RabbitQueue(nome, declare=False)


async def _pega(broker, nome, timeout=10.0):
    q = await broker.declare_queue(_passiva(nome))
    fim = asyncio.get_event_loop().time() + timeout
    while asyncio.get_event_loop().time() < fim:
        m = await q.get(fail=False, no_ack=True)
        if m is not None:
            return m
        await asyncio.sleep(0.2)
    return None


async def test_mensagem_entregue_duas_vezes(broker, banco):
    fila = Fila(f"t.{_sufixo()}.events", "events", ("teste.*",), ATRASOS)
    await iniciar(broker, Consumidor(broker, banco, SCHEMA, fila, _handler()))
    env = _env()
    await _publica(broker, env)
    await _publica(broker, env)

    async def feito():
        return await _efeitos(banco, env) >= 1
    assert await _espera(feito)
    await asyncio.sleep(1.0)
    assert await _efeitos(banco, env) == 1


async def test_falha_transitoria_processa_na_retentativa(broker, banco):
    fila = Fila(f"t.{_sufixo()}.events", "events", ("teste.*",), ATRASOS)
    cont = {"n": 0}
    await iniciar(broker, Consumidor(broker, banco, SCHEMA, fila, _handler(falhas=1, contador=cont)))
    env = _env()
    await _publica(broker, env)

    async def feito():
        return await _efeitos(banco, env) == 1
    assert await _espera(feito)
    assert cont["n"] == 2


async def test_falha_permanente_vai_a_dlq_sem_bloquear(broker, banco):
    fila = Fila(f"t.{_sufixo()}.events", "events", ("teste.*",), ATRASOS)

    async def h(sessao, env, payload):
        if env.payload["sequencia"] == 1:
            raise RuntimeError("sempre falha")
        await sessao.execute(text(f"INSERT INTO {SCHEMA}.efeito VALUES (:m, 'c')"), {"m": env.message_id})

    await iniciar(broker, Consumidor(broker, banco, SCHEMA, fila, h))
    ruim = _env()
    boa = Envelope.criar("pipeline.ping", {"sequencia": 2}, "gateway")
    await _publica(broker, ruim)
    await _publica(broker, boa)

    async def boa_feita():
        return await _efeitos(banco, boa) == 1
    assert await _espera(boa_feita, 5)  # a seguinte não espera as retentativas da ruim
    m = await _pega(broker, fila.dlq, timeout=15)
    assert m is not None
    assert "RuntimeError" in m.headers[HEADER_MOTIVO]
    assert m.headers[HEADER_TENTATIVA] == 3
    assert await _efeitos(banco, ruim) == 0


async def test_mensagem_malformada_vai_direto_a_dlq(broker, banco):
    fila = Fila(f"t.{_sufixo()}.events", "events", ("teste.*",), ATRASOS)
    await iniciar(broker, Consumidor(broker, banco, SCHEMA, fila, _handler()))
    await _publica(broker, None, corpo=b'{"type": "pipeline.ping"}')
    m = await _pega(broker, fila.dlq, timeout=5)  # bem antes do 1o atraso de retry
    assert m is not None and m.headers[HEADER_MOTIVO].startswith("malformada")
    assert HEADER_TENTATIVA not in m.headers


async def test_evento_com_dois_assinantes(broker, banco):
    sfx = _sufixo()
    f1 = Fila(f"t.{sfx}a.events", "events", ("teste.*",), ATRASOS)
    f2 = Fila(f"t.{sfx}b.events", "events", ("teste.#",), ATRASOS)
    await iniciar(broker, Consumidor(broker, banco, SCHEMA, f1, _handler("a")),
                  Consumidor(broker, banco, SCHEMA_B, f2, _handler("b")))
    env = _env()
    await _publica(broker, env)

    async def ambos():
        return await _efeitos(banco, env, "a") == 1 and await _efeitos(banco, env, "b") == 1
    assert await _espera(ambos)


async def test_comando_com_replicas(broker, banco):
    fila = Fila(f"t.{_sufixo()}.commands", "commands", ("teste.ping",), ATRASOS)
    b2 = RabbitBroker(AMQP, default_channel=canal_padrao())
    try:
        await iniciar(broker, Consumidor(broker, banco, SCHEMA, fila, _handler("r1")))
        await iniciar(b2, Consumidor(b2, banco, SCHEMA, fila, _handler("r2")))
        env = _env()
        await _publica(broker, env, exchange=EXCHANGE_COMMANDS)

        async def feito():
            return await _efeitos(banco, env) >= 1
        assert await _espera(feito)
        await asyncio.sleep(1.0)
        assert await _efeitos(banco, env) == 1
    finally:
        await b2.stop()


async def test_limpeza_apaga_so_o_antigo(banco):
    async with banco.begin() as s:
        await s.execute(text(f"TRUNCATE {SCHEMA}.inbox, {SCHEMA}.outbox"))
        await s.execute(text(
            f"INSERT INTO {SCHEMA}.inbox (message_id, consumidor, type, processado_em) VALUES "
            "(gen_random_uuid(), 'c', 'x', now() - interval '8 days'), (gen_random_uuid(), 'c', 'x', now())"))
        await s.execute(text(
            f"INSERT INTO {SCHEMA}.outbox (enviado_em) VALUES "
            "(now() - interval '8 days'), (now()), (NULL)"))
    r = await limpar(banco, SCHEMA)
    assert r == {"inbox": 1, "outbox": 1}
    async with banco() as s:
        assert (await s.execute(text(f"SELECT count(*) FROM {SCHEMA}.inbox"))).scalar_one() == 1
        assert (await s.execute(text(f"SELECT count(*) FROM {SCHEMA}.outbox"))).scalar_one() == 2


async def test_limpeza_pula_tabelas_ausentes(banco):
    async with banco.begin() as s:
        await s.execute(text(f"TRUNCATE {SCHEMA}.inbox, {SCHEMA}.outbox"))
        await s.execute(text(f"INSERT INTO {SCHEMA}.outbox (enviado_em) VALUES (now() - interval '8 days')"))
        await s.execute(text(
            f"INSERT INTO {SCHEMA}.inbox (message_id, consumidor, type, processado_em) "
            "VALUES (gen_random_uuid(), 'c', 'x', now() - interval '8 days')"))
    assert await limpar(banco, SCHEMA, inbox=False) == {"outbox": 1}
    assert await limpar(banco, SCHEMA, outbox=False) == {"inbox": 1}


async def test_dois_consumidores_no_mesmo_schema_aplicam_o_efeito(broker, banco):
    sfx = _sufixo()
    f1 = Fila(f"t.{sfx}a.events", "events", ("teste.*",), ATRASOS)
    f2 = Fila(f"t.{sfx}b.events", "events", ("teste.*",), ATRASOS)
    await iniciar(broker, Consumidor(broker, banco, SCHEMA, f1, _handler("a")),
                  Consumidor(broker, banco, SCHEMA, f2, _handler("b")))
    env = _env()
    await _publica(broker, env)

    async def ambos():
        return await _efeitos(banco, env, "a") == 1 and await _efeitos(banco, env, "b") == 1
    assert await _espera(ambos)
    await _publica(broker, env)  # duplicata: nenhum aplica de novo
    await asyncio.sleep(1.0)
    assert await _efeitos(banco, env, "a") == 1 and await _efeitos(banco, env, "b") == 1
    async with banco() as s:
        n = (await s.execute(text(f"SELECT count(*) FROM {SCHEMA}.inbox WHERE message_id = :m"),
                             {"m": env.message_id})).scalar_one()
    assert n == 2


async def test_prefetch_por_assinante_limita_mensagens_sem_ack(broker, banco):
    """Prefetch 2: no máximo 2 mensagens em processamento (sem ack); o resto espera no broker."""
    fila = Fila(f"t.{_sufixo()}.events", "events", ("teste.*",), ATRASOS)
    atuais = {"n": 0, "max": 0, "total": 0}
    liberar = asyncio.Event()

    async def h(sessao, env, payload):
        atuais["n"] += 1
        atuais["total"] += 1
        atuais["max"] = max(atuais["max"], atuais["n"])
        await liberar.wait()
        atuais["n"] -= 1

    await iniciar(broker, Consumidor(broker, banco, SCHEMA, fila, h, prefetch=2))
    for i in range(5):
        await _publica(broker, Envelope.criar("pipeline.ping", {"sequencia": i}, "gateway"))

    async def dois():
        return atuais["n"] == 2
    assert await _espera(dois)
    await asyncio.sleep(1.0)
    assert atuais["max"] == 2  # a 3a só chega depois de um ack
    liberar.set()

    async def todas():
        return atuais["total"] == 5
    assert await _espera(todas)
    assert atuais["max"] == 2
