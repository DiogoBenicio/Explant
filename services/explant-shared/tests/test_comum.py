import pytest
from pydantic import BaseModel, ValidationError
from sqlalchemy.exc import OperationalError

from explant_shared.comum import motivo_falha, schema_valido
from explant_shared.inbox import ddl_inbox
from explant_shared.limpeza import limpar
from explant_shared.outbox import canal_notify, ddl_outbox
from explant_shared.relay import Relay


@pytest.mark.parametrize("ruim", ["", "A", "x; drop", "1a", "a-b", "abc\n", "a" * 64, None, 5])
def test_schema_invalido_em_todos_os_pontos(ruim):
    with pytest.raises(ValueError):
        schema_valido(ruim)
    for f in (ddl_inbox, ddl_outbox, canal_notify):
        with pytest.raises(ValueError):
            f(ruim)
    with pytest.raises(ValueError):
        Relay(None, None, ruim)


def test_schema_valido_aceita_63():
    assert schema_valido("a" * 63) == "a" * 63
    assert schema_valido("_ok_1") == "_ok_1"


async def test_limpar_recusa_schema_invalido():
    with pytest.raises(ValueError):
        await limpar(None, "x\n")


def test_motivo_sem_dados_do_sqlalchemy():
    e = OperationalError("INSERT INTO t VALUES ('segredo')", {"senha": "s3"}, Exception("host=db user=adm"))
    m = motivo_falha(e)
    assert m == "OperationalError (banco)"
    assert "segredo" not in m and "host" not in m


def test_motivo_classifica():
    class M(BaseModel):
        a: int

    with pytest.raises(ValidationError) as ve:
        M(a="x")
    assert motivo_falha(ve.value) == "ValidationError (payload)"
    assert motivo_falha(ConnectionError("senha")) == "ConnectionError (conexao)"
    assert motivo_falha(RuntimeError("banco fora")) == "RuntimeError (handler)"
