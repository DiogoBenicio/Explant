import json

import pytest

from explant_shared import (
    Envelope, PayloadInvalido, TipoDesconhecido, VersaoNaoSuportada, validar,
)
from explant_shared.contratos import MensagemMalformada


def _ping(**kw):
    return Envelope.criar("pipeline.ping", {"sequencia": 1}, "gateway", **kw)


def test_mensagem_valida_roundtrip():
    env, payload = validar(_ping().para_json())
    assert env.type == "pipeline.ping" and payload.sequencia == 1
    assert env.occurred_at.tzinfo is not None


def test_criar_sem_origem_abre_correlacao():
    e = _ping()
    assert e.correlation_id == str(e.message_id) and e.causation_id is None


def test_criar_propaga_correlacao_e_causa():
    o = _ping()
    f = Envelope.criar("pipeline.ping", {}, "projector", origem=o)
    assert f.correlation_id == o.correlation_id
    assert f.causation_id == str(o.message_id)
    assert f.message_id != o.message_id


def test_sem_message_id_malformada():
    d = json.loads(_ping().para_json())
    del d["message_id"]
    with pytest.raises(MensagemMalformada):
        validar(d)


def test_json_invalido_malformada():
    with pytest.raises(MensagemMalformada):
        validar("{nao e json")


def test_tipo_desconhecido():
    d = json.loads(_ping().para_json())
    d["type"] = "x.y"
    with pytest.raises(TipoDesconhecido):
        validar(d)


def test_versao_nao_suportada():
    d = json.loads(_ping().para_json())
    d["version"] = 2
    with pytest.raises(VersaoNaoSuportada):
        validar(d)


def test_payload_invalido():
    d = json.loads(_ping().para_json())
    d["payload"] = {"sequencia": "abc"}
    with pytest.raises(PayloadInvalido):
        validar(d)
