"""Configuração do climate-worker, vinda do ambiente (compose)."""
from __future__ import annotations

import os
from dataclasses import dataclass


@dataclass(frozen=True)
class Config:
    raio_km: float = 30.0
    cobertura_min_horas: int = 20
    nasa_timeout_s: float = 30.0


def _numero(env, nome: str, padrao, tipo, minimo):
    bruto = env.get(nome)
    if bruto in (None, ""):
        return padrao
    try:
        v = tipo(bruto)
    except ValueError:
        raise ValueError(f"{nome} inválida: {bruto!r}") from None
    if not v >= minimo:
        raise ValueError(f"{nome} deve ser >= {minimo}: {bruto!r}")
    return v


def desde_ambiente(env=os.environ) -> Config:
    """`CLIMATE_RAIO_KM` (> 0), `CLIMATE_COBERTURA_MIN_HORAS` (1 a 24) e `NASA_POWER_TIMEOUT_S` (> 0)."""
    cfg = Config(
        raio_km=_numero(env, "CLIMATE_RAIO_KM", 30.0, float, 0.001),
        cobertura_min_horas=_numero(env, "CLIMATE_COBERTURA_MIN_HORAS", 20, int, 1),
        nasa_timeout_s=_numero(env, "NASA_POWER_TIMEOUT_S", 30.0, float, 0.001),
    )
    if cfg.cobertura_min_horas > 24:
        raise ValueError("CLIMATE_COBERTURA_MIN_HORAS deve ser <= 24")
    return cfg
