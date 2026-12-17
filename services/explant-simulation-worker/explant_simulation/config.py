"""Configuração do simulation-worker, vinda do ambiente (compose)."""
from __future__ import annotations

import os
from dataclasses import dataclass


@dataclass(frozen=True)
class Config:
    saga_timeout_s: float = 180.0
    concorrencia: int = 2


def _numero(env, nome: str, padrao, tipo, minimo):
    bruto = env.get(nome)
    if bruto in (None, ""):
        return padrao
    try:
        v = tipo(bruto)
    except ValueError:
        raise ValueError(f"{nome} inválido: {bruto!r}") from None
    if v < minimo:
        raise ValueError(f"{nome} deve ser >= {minimo}")
    return v


def desde_ambiente(env=None) -> Config:
    env = os.environ if env is None else env
    return Config(
        saga_timeout_s=_numero(env, "SIMULATION_SAGA_TIMEOUT_S", 180.0, float, 1),
        concorrencia=_numero(env, "SIMULATION_CONCORRENCIA", 2, int, 1),
    )
