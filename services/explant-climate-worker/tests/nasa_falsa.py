"""Resposta determinística da NASA POWER (formato `properties.parameter`) para os testes: sem rede."""
from __future__ import annotations

from datetime import date, timedelta

PARAMETROS = ("T2M_MAX", "T2M_MIN", "PRECTOTCORR", "ALLSKY_SFC_SW_DWN")


def valores_do_dia(i: int) -> dict[str, float]:
    return {"T2M_MAX": 30.0 + i % 5, "T2M_MIN": 20.0 + i % 3, "PRECTOTCORR": float(i % 4), "ALLSKY_SFC_SW_DWN": 18.0 + i % 4}


def corpo(inicio: date, fim: date, ausentes: dict[date, tuple[str, ...]] | None = None, omitir: tuple[date, ...] = ()) -> dict:
    """`ausentes`: dia -> parâmetros que vêm com -999; `omitir`: dias que a resposta nem traz."""
    ausentes = ausentes or {}
    parametros: dict[str, dict[str, float]] = {p: {} for p in PARAMETROS}
    for i in range((fim - inicio).days + 1):
        d = inicio + timedelta(days=i)
        if d in omitir:
            continue
        for p, v in valores_do_dia(i).items():
            parametros[p][d.strftime("%Y%m%d")] = -999 if p in ausentes.get(d, ()) else v
    return {"properties": {"parameter": parametros}}
