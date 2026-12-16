"""Fusão e ET0 (cenários "Dia de exemplo", "Origem mista" e bordas)."""
from datetime import date

import pytest

from app import serie

D = date(2025, 1, 10)


def test_et0_dia_de_exemplo():
    assert serie.et0_hargreaves(30, 20, 20) == pytest.approx(2.54, abs=0.005)


def test_et0_tmax_igual_tmin_e_zero():
    assert serie.et0_hargreaves(25, 25, 20) == 0.0


def test_dias_do_intervalo():
    assert len(serie.dias_do_intervalo(date(2024, 10, 15), date(2025, 3, 15))) == 152
    assert serie.dias_do_intervalo(D, D) == [D]


def _nasa(**kw):
    v = {"tmax_c": 31.0, "tmin_c": 19.0, "chuva_mm": 4.0, "rs_mj_m2": 22.0}
    v.update(kw)
    return {D: v}


def test_origem_mista_temperatura_de_estacoes_radiacao_da_nasa():
    est = {D: {"tmax_c": (30.0, 2), "tmin_c": (20.0, 2), "chuva_mm": (1.5, 2)}}
    regs, ausentes = serie.fundir([D], est, _nasa())
    assert ausentes == []
    r = regs[0]
    assert r["origem"] == {"tmax_c": "estacoes:2", "tmin_c": "estacoes:2", "chuva_mm": "estacoes:2", "rs_mj_m2": "nasa_power"}
    assert (r["tmax_c"], r["tmin_c"], r["chuva_mm"], r["rs_mj_m2"]) == (30.0, 20.0, 1.5, 22.0)
    assert r["et0_mm"] == pytest.approx(serie.et0_hargreaves(30.0, 20.0, 22.0))


def test_so_nasa_quando_nao_ha_estacao():
    regs, ausentes = serie.fundir([D], {}, _nasa())
    assert ausentes == [] and set(regs[0]["origem"].values()) == {"nasa_power"}


def test_dia_ausente_na_nasa_sem_estacao():
    assert serie.fundir([D], {}, _nasa(rs_mj_m2=None)) == ([], [D])
    assert serie.fundir([D], {}, {}) == ([], [D])


def test_ausente_da_nasa_em_variavel_coberta_por_estacao_e_ignorado():
    est = {D: {"rs_mj_m2": (20.0, 1)}}
    regs, ausentes = serie.fundir([D], est, _nasa(rs_mj_m2=None))
    assert ausentes == [] and regs[0]["origem"]["rs_mj_m2"] == "estacoes:1"


def test_tmax_menor_que_tmin_vira_dia_ausente():
    assert serie.fundir([D], {}, _nasa(tmax_c=10.0, tmin_c=15.0)) == ([], [D])


def test_dias_que_precisam_da_nasa():
    cheio = {c: (1.0, 1) for c in serie.CAMPOS}
    d2 = date(2025, 1, 11)
    assert serie.dias_que_precisam_da_nasa([D, d2], {D: cheio, d2: {"tmax_c": (1.0, 1)}}) == [d2]
    assert serie.dias_que_precisam_da_nasa([D], {D: cheio}) == []


@pytest.mark.parametrize("campo", serie.CAMPOS)
@pytest.mark.parametrize("ruim", [float("nan"), float("inf"), float("-inf")])
def test_valor_nao_finito_da_nasa_vira_dia_ausente(campo, ruim):
    assert serie.fundir([D], {}, _nasa(**{campo: ruim})) == ([], [D])


def test_valor_nao_finito_de_estacao_cai_na_nasa():
    est = {D: {"tmax_c": (float("nan"), 2), "tmin_c": (20.0, 2), "chuva_mm": (1.0, 2), "rs_mj_m2": (20.0, 2)}}
    assert serie.dias_que_precisam_da_nasa([D], est) == [D]
    regs, ausentes = serie.fundir([D], est, _nasa())
    assert ausentes == [] and regs[0]["origem"]["tmax_c"] == "nasa_power" and regs[0]["tmax_c"] == 31.0
