"""Contratos climate.series.* v1 (spec climate-series, design D6)."""
import pytest

from explant_shared import CATALOGO, Envelope, PayloadInvalido, validar
from explant_shared.contratos import SERIE_DIAS_MAXIMO


def _v(tipo, payload):
    return validar(Envelope.criar(tipo, payload, "climate-worker").para_json())[1]


def _dia(i=1, **kw):
    d = {
        "data": f"2025-01-{i:02d}", "tmax_c": 30.0, "tmin_c": 20.0, "chuva_mm": 0.0,
        "rs_mj_m2": 20.0, "et0_mm": 2.54,
        "origem": {"tmax_c": "estacoes:2", "tmin_c": "estacoes:2", "chuva_mm": "nasa_power", "rs_mj_m2": "nasa_power"},
    }
    d.update(kw)
    return d


def test_catalogo_tem_os_tres_tipos_v1():
    for tipo in ("climate.series.build", "climate.series.ready", "climate.series.failed"):
        assert set(CATALOGO[tipo]) == {1}


def test_build_valido_e_campos_obrigatorios():
    p = _v("climate.series.build", {"latitude": -18.9186, "longitude": -48.2772,
                                    "inicio": "2024-10-15", "fim": "2025-03-15"})
    assert p.inicio.isoformat() == "2024-10-15" and p.latitude == -18.9186
    for ruim in (
        {"latitude": -18.9, "longitude": -48.2, "inicio": "2024-10-15"},
        {"latitude": "x", "longitude": -48.2, "inicio": "2024-10-15", "fim": "2025-03-15"},
        {"latitude": -18.9, "longitude": -48.2, "inicio": "15/10/2024", "fim": "2025-03-15"},
        {"latitude": -18.9, "longitude": -48.2, "inicio": "2024-10-15", "fim": "2025-03-15", "x": 1},
    ):
        with pytest.raises(PayloadInvalido):
            _v("climate.series.build", ruim)


def test_build_deixa_faixa_e_ordem_para_o_servico():
    # o serviço responde failed/parametros_invalidos; o contrato não manda a mensagem à DLQ
    p = _v("climate.series.build", {"latitude": 123, "longitude": -48.2,
                                    "inicio": "2025-03-15", "fim": "2024-10-15"})
    assert p.latitude == 123


def test_ready_valido():
    p = _v("climate.series.ready", {"dias": [_dia(1), _dia(2)]})
    assert len(p.dias) == 2 and p.dias[0].origem.tmax_c == "estacoes:2"


def test_ready_limite_de_400_dias():
    dias = [_dia(1, data=f"2024-01-{1 + i % 28:02d}") for i in range(SERIE_DIAS_MAXIMO)]
    assert len(_v("climate.series.ready", {"dias": dias}).dias) == SERIE_DIAS_MAXIMO
    with pytest.raises(PayloadInvalido):
        _v("climate.series.ready", {"dias": dias + [_dia(1)]})
    with pytest.raises(PayloadInvalido):
        _v("climate.series.ready", {"dias": []})


@pytest.mark.parametrize("ruim", [
    _dia(tmax_c="abc"),
    _dia(origem={"tmax_c": "inmet", "tmin_c": "nasa_power", "chuva_mm": "nasa_power", "rs_mj_m2": "nasa_power"}),
    _dia(origem={"tmax_c": "estacoes:0", "tmin_c": "nasa_power", "chuva_mm": "nasa_power", "rs_mj_m2": "nasa_power"}),
    _dia(origem={"tmax_c": "nasa_power"}),
    {k: v for k, v in _dia().items() if k != "et0_mm"},
])
def test_ready_dia_invalido(ruim):
    with pytest.raises(PayloadInvalido):
        _v("climate.series.ready", {"dias": [ruim]})


def test_failed_motivos_e_datas():
    p = _v("climate.series.failed", {"motivo": "clima_indisponivel", "datas_ausentes": ["2025-01-02", "2025-01-03"]})
    assert [d.isoformat() for d in p.datas_ausentes] == ["2025-01-02", "2025-01-03"]
    assert _v("climate.series.failed", {"motivo": "parametros_invalidos"}).datas_ausentes == []
    for ruim in (
        {"motivo": "timeout"},
        {"datas_ausentes": []},
        {"motivo": "clima_indisponivel", "datas_ausentes": ["ontem"]},
    ):
        with pytest.raises(PayloadInvalido):
            _v("climate.series.failed", ruim)


def test_versao_2_nao_suportada():
    from explant_shared import VersaoNaoSuportada
    env = Envelope.criar("climate.series.failed", {"motivo": "parametros_invalidos"}, "x", version=2)
    with pytest.raises(VersaoNaoSuportada):
        validar(env.para_json())
