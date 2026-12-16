"""Cache da NASA POWER em `climate.nasa_cache` (design D5): coordenada exata (4 casas) e dia.

Valor obtido até 90 dias depois do dia é provisório (a NASA ainda o revisa) e vale 24 h; só o valor
obtido depois disso (`obtido_em > data + 90 dias`) não expira. Só dias completos (os 4 parâmetros
presentes) entram no cache. Não há limpeza da tabela ainda (design, Riscos).
"""
from __future__ import annotations

import json
from datetime import date

from sqlalchemy import text

from .nasa import DiaNasa

CONSOLIDACAO_DIAS = 90
VALIDADE_PROVISORIO_HORAS = 24


async def ler(sessao, lat: float, lon: float, inicio: date, fim: date) -> dict[date, DiaNasa]:
    linhas = await sessao.execute(
        text(
            "SELECT data, valores FROM climate.nasa_cache "
            "WHERE lat = :lat AND lon = :lon AND data BETWEEN :ini AND :fim "
            "AND (obtido_em > (data + make_interval(days => :dias)) AT TIME ZONE 'UTC' "
            "OR obtido_em > now() - make_interval(hours => :horas))"
        ),
        {"lat": lat, "lon": lon, "ini": inicio, "fim": fim,
         "dias": CONSOLIDACAO_DIAS, "horas": VALIDADE_PROVISORIO_HORAS},
    )
    saida: dict[date, DiaNasa] = {}
    for data, valores in linhas.all():
        saida[data] = json.loads(valores) if isinstance(valores, (str, bytes)) else dict(valores)
    return saida


async def gravar(sessao, lat: float, lon: float, dias: dict[date, DiaNasa]) -> int:
    """Grava (ou renova) os dias completos; devolve quantos."""
    n = 0
    for data, valores in dias.items():
        if any(v is None for v in valores.values()):
            continue
        await sessao.execute(
            text(
                "INSERT INTO climate.nasa_cache (lat, lon, data, valores, obtido_em) "
                "VALUES (:lat, :lon, :data, CAST(:v AS jsonb), now()) "
                "ON CONFLICT (lat, lon, data) DO UPDATE SET valores = EXCLUDED.valores, obtido_em = now()"
            ),
            {"lat": lat, "lon": lon, "data": data, "v": json.dumps(valores)},
        )
        n += 1
    return n
