import pytest

from explant_shared.outbox import canal_notify, ddl_outbox


def test_ddl_usa_o_schema():
    ddl = "\n".join(ddl_outbox("simulacao"))
    assert "simulacao.outbox" in ddl
    assert "enviado_em" in ddl and "tentativas" in ddl and "jsonb" in ddl


@pytest.mark.parametrize("ruim", ["a;drop", "A", "x y", "", "1a"])
def test_schema_invalido_e_recusado(ruim):
    with pytest.raises(ValueError):
        ddl_outbox(ruim)
    with pytest.raises(ValueError):
        canal_notify(ruim)


def test_canal_por_schema():
    assert canal_notify("gateway") == "gateway_outbox"
