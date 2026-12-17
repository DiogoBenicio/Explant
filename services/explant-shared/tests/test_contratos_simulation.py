"""Contratos simulation.* v1 (change add-async-simulation-saga, design D0)."""
import uuid

import pytest

from explant_shared import CATALOGO, Envelope, PayloadInvalido, validar

SID = str(uuid.uuid4())
TIPOS = ("simulation.run", "simulation.status_changed", "simulation.completed", "simulation.failed")


def _v(tipo, payload):
    return validar(Envelope.criar(tipo, payload, "simulation-worker").para_json())[1]


def _run(**kw):
    d = {"simulacao_id": SID, "regiao": 1, "dt_i": "2024-10-15", "dt_f": "2025-03-15",
         "daily": True, "agua": "FC", "crop": "Maize"}
    d.update(kw)
    return d


def test_catalogo_tem_os_quatro_tipos_v1():
    for t in TIPOS:
        assert set(CATALOGO[t]) == {1}


def test_run_valido_e_campo_extra_ou_ausente():
    p = _v("simulation.run", _run())
    assert str(p.simulacao_id) == SID and p.dt_f.isoformat() == "2025-03-15"
    with pytest.raises(PayloadInvalido):
        _v("simulation.run", _run(extra=1))
    d = _run()
    del d["crop"]
    with pytest.raises(PayloadInvalido):
        _v("simulation.run", d)
    with pytest.raises(PayloadInvalido):
        _v("simulation.run", _run(simulacao_id="nao-uuid"))


@pytest.mark.parametrize("status", ["recebida", "clima_solicitado", "simulando"])
def test_status_changed_valido(status):
    assert _v("simulation.status_changed", {"simulacao_id": SID, "status": status, "seq": 1}).status == status


@pytest.mark.parametrize("kw", [{"status": "concluida"}, {"seq": 0}, {"extra": 1}])
def test_status_changed_invalido(kw):
    d = {"simulacao_id": SID, "status": "recebida", "seq": 1, **kw}
    with pytest.raises(PayloadInvalido):
        _v("simulation.status_changed", d)


def test_completed_valido_e_invalido():
    ok = {"simulacao_id": SID, "seq": 4, "resultado": {"crescimento": [{"dap": 1}], "solo": {"fc": 0.3}}}
    assert _v("simulation.completed", ok).seq == 4
    with pytest.raises(PayloadInvalido):
        _v("simulation.completed", {**ok, "resultado": {"crescimento": []}})
    with pytest.raises(PayloadInvalido):
        _v("simulation.completed", {**ok, "extra": 1})


@pytest.mark.parametrize("motivo", ["parametros_invalidos", "clima_indisponivel", "tempo_esgotado", "erro_interno"])
def test_failed_motivos_validos(motivo):
    assert _v("simulation.failed", {"simulacao_id": SID, "seq": 2, "motivo": motivo, "error": "x"}).motivo == motivo


def test_failed_motivo_fora_da_lista_e_campo_extra():
    base = {"simulacao_id": SID, "seq": 2, "motivo": "erro_interno", "error": "x"}
    with pytest.raises(PayloadInvalido):
        _v("simulation.failed", {**base, "motivo": "outro"})
    with pytest.raises(PayloadInvalido):
        _v("simulation.failed", {**base, "extra": 1})


def test_failed_datas_ausentes_so_em_clima_indisponivel():
    base = {"simulacao_id": SID, "seq": 2, "error": "x", "datas_ausentes": ["2025-01-02"]}
    p = _v("simulation.failed", {**base, "motivo": "clima_indisponivel"})
    assert p.datas_ausentes[0].isoformat() == "2025-01-02"
    with pytest.raises(PayloadInvalido):
        _v("simulation.failed", {**base, "motivo": "erro_interno"})
    with pytest.raises(PayloadInvalido):
        _v("simulation.failed", {**base, "motivo": "clima_indisponivel", "datas_ausentes": ["2025-01-01"] * 401})
