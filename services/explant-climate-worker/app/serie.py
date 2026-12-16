"""Fusão por dia e variável (estações, senão NASA POWER) e ET0 de Hargreaves (design D3, D8)."""
from __future__ import annotations

import math
from datetime import date, timedelta
from typing import Mapping, Optional

from .nasa import DiaNasa

CAMPOS = ("tmax_c", "tmin_c", "chuva_mm", "rs_mj_m2")
DiaEstacoes = Mapping[str, "tuple[float, int]"]


def dias_do_intervalo(inicio: date, fim: date) -> list[date]:
    return [inicio + timedelta(days=i) for i in range((fim - inicio).days + 1)]


def et0_hargreaves(tmax: float, tmin: float, rs: float) -> float:
    """Mesma expressão (e ordem de operações) de `buscar_dados_nasa_power` na Lambda, em mm/dia."""
    return 0.0023 * ((tmax + tmin) / 2 + 17.8) * ((tmax - tmin) ** 0.5) * (rs * 0.408)


def _estacao(estacoes: Mapping[date, DiaEstacoes], d: date, campo: str):
    """(valor, n) da estação, ou None se não há estação que atenda ou o valor não é finito."""
    est = estacoes.get(d, {}).get(campo)
    return est if est is not None and math.isfinite(est[0]) else None


def dias_que_precisam_da_nasa(dias: list[date], estacoes: Mapping[date, DiaEstacoes]) -> list[date]:
    """Dias em que alguma variável não tem estação que atenda."""
    return [d for d in dias if any(_estacao(estacoes, d, c) is None for c in CAMPOS)]


def fundir(
    dias: list[date], estacoes: Mapping[date, DiaEstacoes], nasa: Mapping[date, DiaNasa]
) -> tuple[list[dict], list[date]]:
    """Devolve (registros diários, datas ausentes).

    Dia ausente: variável sem estação e sem valor da NASA (-999, fora da resposta ou fora do prazo),
    ou valores incoerentes (Tmax < Tmin, que não têm raiz real na ET0), ou não finitos (NaN/Inf). Só as variáveis que a NASA
    precisa fornecer contam: -999 numa variável coberta por estação é ignorado.
    """
    registros: list[dict] = []
    ausentes: list[date] = []
    for d in dias:
        valores: dict[str, float] = {}
        origem: dict[str, str] = {}
        completo = True
        for campo in CAMPOS:
            est = _estacao(estacoes, d, campo)
            if est is not None:
                valores[campo], origem[campo] = est[0], f"estacoes:{est[1]}"
                continue
            v: Optional[float] = nasa.get(d, {}).get(campo)
            if v is None or not math.isfinite(v):
                completo = False
                break
            valores[campo], origem[campo] = v, "nasa_power"
        if not completo or valores["tmax_c"] < valores["tmin_c"]:
            ausentes.append(d)
            continue
        registros.append({
            "data": d.isoformat(), **valores,
            "et0_mm": et0_hargreaves(valores["tmax_c"], valores["tmin_c"], valores["rs_mj_m2"]),
            "origem": origem,
        })
    return registros, ausentes
