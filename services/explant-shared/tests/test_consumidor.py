"""Unitários do consumidor base, da topologia e da limpeza (sem broker nem banco)."""
from contextlib import asynccontextmanager

import pytest

from explant_shared import Envelope
from explant_shared import consumidor as mod
from explant_shared.consumidor import DLQ, DUPLICATA, PROCESSADA, RETENTATIVA, Consumidor
from explant_shared.topologia import Fila, argumentos_principal, argumentos_retry, parse_atrasos


class FakeBroker:
    def __init__(self, falha=False):
        self.publicadas = []
        self.falha = falha

    async def publish(self, corpo, **kw):
        if self.falha:
            raise ConnectionError("broker fora")
        self.publicadas.append((corpo, kw))


class FakeSessionmaker:
    def __init__(self):
        self.commits = 0

    @asynccontextmanager
    async def begin(self):
        yield object()
        self.commits += 1


def _msg(**kw):
    return Envelope.criar("pipeline.ping", {"sequencia": 1}, "gateway", **kw).para_json().encode()


def _consumidor(monkeypatch, handler, broker=None, novo=True, atrasos="1s,2s,3s"):
    async def registrar(sessao, schema, env, consumidor):
        _consumidor.consumidores.append(consumidor)
        return novo

    monkeypatch.setattr(mod.inbox, "registrar", registrar)
    fila = Fila("projector.events", "events", ("pipeline.*",), tuple(parse_atrasos(atrasos)))
    return Consumidor(broker or FakeBroker(), FakeSessionmaker(), "projector", fila, handler)


_consumidor.consumidores = []


async def _ok(sessao, env, payload):
    _ok.chamadas += 1


_ok.chamadas = 0


async def _quebra(sessao, env, payload):
    raise RuntimeError("banco fora")


def test_parse_atrasos():
    assert parse_atrasos("5s,30s,5m") == [("5s", 5000), ("30s", 30000), ("5m", 300000)]
    assert parse_atrasos("500ms, 1s")[0] == ("500ms", 500)


def test_parse_atrasos_le_env(monkeypatch):
    monkeypatch.setenv("MENSAGERIA_RETRY_ATRASOS", "1s,2s")
    assert [r for r, _ in parse_atrasos()] == ["1s", "2s"]
    monkeypatch.delenv("MENSAGERIA_RETRY_ATRASOS")
    assert [r for r, _ in parse_atrasos()] == ["5s", "30s", "5m"]


@pytest.mark.parametrize("ruim", ["", "5", "0s", "5x", "1s,1s"])
def test_parse_atrasos_invalido(ruim):
    with pytest.raises(ValueError):
        parse_atrasos(ruim)


def test_argumentos_das_filas():
    f = Fila("simulation.commands", "commands", ("simulation.run",), tuple(parse_atrasos("5s")))
    p = argumentos_principal(f)
    assert p["x-queue-type"] == "quorum" and p["x-delivery-limit"] >= 1
    assert p["x-dead-letter-routing-key"] == "simulation.commands.dlq"
    r = argumentos_retry(f, 5000)
    assert r["x-message-ttl"] == 5000 and r["x-dead-letter-routing-key"] == "simulation.commands"
    assert f.fila_retry("5s") == "simulation.commands.retry.5s"


async def test_processa(monkeypatch):
    _ok.chamadas = 0
    c = _consumidor(monkeypatch, _ok)
    assert await c.tratar(_msg()) == PROCESSADA
    assert _ok.chamadas == 1 and c.sessionmaker.commits == 1


async def test_duplicata_nao_executa_handler(monkeypatch):
    _ok.chamadas = 0
    c = _consumidor(monkeypatch, _ok, novo=False)
    assert await c.tratar(_msg()) == DUPLICATA
    assert _ok.chamadas == 0 and not c.broker.publicadas


async def test_malformada_vai_direto_a_dlq(monkeypatch):
    c = _consumidor(monkeypatch, _ok)
    assert await c.tratar(b'{"type": "pipeline.ping"}') == DLQ
    corpo, kw = c.broker.publicadas[0]
    assert kw["routing_key"] == "projector.events.dlq"
    assert kw["headers"][mod.HEADER_MOTIVO].startswith("malformada")


async def test_tipo_fora_do_catalogo_vai_a_dlq(monkeypatch):
    c = _consumidor(monkeypatch, _ok)
    corpo = Envelope.criar("nao.existe", {}, "x").para_json().encode()
    assert await c.tratar(corpo) == DLQ
    assert c.broker.publicadas[0][1]["headers"][mod.HEADER_MOTIVO].startswith("tipo_desconhecido")


async def test_falha_publica_retry_e_conta_tentativa(monkeypatch):
    c = _consumidor(monkeypatch, _quebra)
    corpo = _msg()
    assert await c.tratar(corpo) == RETENTATIVA
    _, kw = c.broker.publicadas[0]
    assert kw["routing_key"] == "projector.events.retry.1s"
    assert kw["headers"][mod.HEADER_TENTATIVA] == 1
    assert await c.tratar(corpo, {mod.HEADER_TENTATIVA: 2}) == RETENTATIVA
    assert c.broker.publicadas[1][1]["routing_key"] == "projector.events.retry.3s"


async def test_apos_a_ultima_retentativa_vai_a_dlq_com_motivo(monkeypatch):
    c = _consumidor(monkeypatch, _quebra)
    assert await c.tratar(_msg(), {mod.HEADER_TENTATIVA: 3}) == DLQ
    _, kw = c.broker.publicadas[0]
    assert kw["routing_key"] == "projector.events.dlq"
    assert "RuntimeError" in kw["headers"][mod.HEADER_MOTIVO]


async def test_republicacao_falha_propaga_para_nack(monkeypatch):
    c = _consumidor(monkeypatch, _quebra, broker=FakeBroker(falha=True))
    with pytest.raises(ConnectionError):
        await c.tratar(_msg())


async def test_inbox_recebe_o_nome_da_fila(monkeypatch):
    _consumidor.consumidores.clear()
    c = _consumidor(monkeypatch, _ok)
    await c.tratar(_msg())
    assert _consumidor.consumidores == ["projector.events"]


async def test_motivo_nao_vaza_a_mensagem_da_excecao(monkeypatch):
    async def vaza(sessao, env, payload):
        raise RuntimeError("INSERT ... VALUES ('segredo') host=db user=adm")

    c = _consumidor(monkeypatch, vaza)
    await c.tratar(_msg())
    motivo = c.broker.publicadas[0][1]["headers"][mod.HEADER_MOTIVO]
    assert motivo == "falha: RuntimeError (handler)"
    assert "segredo" not in motivo


@pytest.mark.parametrize("ruim", ["abc", "", "1.5", None, [1], -4])
async def test_tentativa_invalida_conta_como_zero(monkeypatch, ruim):
    c = _consumidor(monkeypatch, _quebra)
    assert await c.tratar(_msg(), {mod.HEADER_TENTATIVA: ruim}) == RETENTATIVA
    _, kw = c.broker.publicadas[0]
    assert kw["routing_key"] == "projector.events.retry.1s"
    assert kw["headers"][mod.HEADER_TENTATIVA] == 1


async def test_retentativa_copia_ids_e_nao_repassa_x_death(monkeypatch):
    c = _consumidor(monkeypatch, _quebra)
    corpo = _msg()
    env = Envelope.de_json(corpo)
    hdr = {"x-death": [{"count": 3}], "x-first-death-queue": "q", "outro": "ok"}
    assert await c.tratar(corpo, hdr) == RETENTATIVA
    _, kw = c.broker.publicadas[0]
    assert kw["message_id"] == str(env.message_id)
    assert kw["correlation_id"] == env.correlation_id
    assert "x-death" not in kw["headers"] and "x-first-death-queue" not in kw["headers"]
    assert kw["headers"]["outro"] == "ok"
    assert kw["mandatory"] is True


async def test_dlq_tambem_e_mandatory(monkeypatch):
    c = _consumidor(monkeypatch, _quebra)
    await c.tratar(_msg(), {mod.HEADER_TENTATIVA: 3})
    assert c.broker.publicadas[0][1]["mandatory"] is True


async def test_republicacao_devolvida_propaga_para_nack(monkeypatch):
    class Devolve(FakeBroker):
        async def publish(self, corpo, **kw):
            from aiormq.abc import DeliveredMessage
            return DeliveredMessage(delivery=None, header=None, body=corpo, channel=None)

    from explant_shared.publicador import MensagemDevolvida

    c = _consumidor(monkeypatch, _quebra, broker=Devolve())
    with pytest.raises(MensagemDevolvida):
        await c.tratar(_msg())
