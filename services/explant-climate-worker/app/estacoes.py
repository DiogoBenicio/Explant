"""Agregação diária das estações próximas, lendo `leitura.*` (design D3, D4).

Dia civil de Brasília (UTC-3): o dia D vai de D 03:00Z a D+1 03:00Z (`hora_utc` é o início da hora).
Hora válida: `completa` e qualidade `ok` e a variável não nula (na radiação, zero conta como valor).
Por estação: max/min da temperatura, soma da chuva e da radiação; só entra a estação com pelo menos
`cobertura_min_horas` horas válidas da variável. Depois, a média entre as estações que entraram.
"""
from __future__ import annotations

from datetime import date, datetime, time, timedelta, timezone

from sqlalchemy import text

from explant_shared.geo import CAIXA_SQL, DISTANCIA_KM_SQL, parametros_proximidade

FUSO_UTC_MENOS_3 = timedelta(hours=3)

_SQL = f"""
WITH por_estacao AS (
    SELECT ((o.hora_utc AT TIME ZONE 'UTC') - interval '3 hours')::date AS dia,
           o.fonte, o.codigo,
           max(o.temperatura_c) FILTER (WHERE o.completa AND o.qualidade = 'ok') AS tmax,
           min(o.temperatura_c) FILTER (WHERE o.completa AND o.qualidade = 'ok') AS tmin,
           count(o.temperatura_c) FILTER (WHERE o.completa AND o.qualidade = 'ok') AS n_temp,
           sum(o.chuva_mm) FILTER (WHERE o.completa AND o.qualidade = 'ok') AS chuva,
           count(o.chuva_mm) FILTER (WHERE o.completa AND o.qualidade = 'ok') AS n_chuva,
           sum(o.radiacao_mj_m2) FILTER (WHERE o.completa AND o.qualidade = 'ok') AS rs,
           count(o.radiacao_mj_m2) FILTER (WHERE o.completa AND o.qualidade = 'ok') AS n_rs
    FROM leitura.observacao_horaria o
    JOIN leitura.estacao e ON e.fonte = o.fonte AND e.codigo = o.codigo
    WHERE {CAIXA_SQL} AND {DISTANCIA_KM_SQL} <= :raio_km
      AND o.hora_utc >= :de AND o.hora_utc < :ate
    GROUP BY 1, 2, 3
)
SELECT dia,
       avg(tmax) FILTER (WHERE n_temp >= :cobertura) AS tmax_c,
       avg(tmin) FILTER (WHERE n_temp >= :cobertura) AS tmin_c,
       count(*) FILTER (WHERE n_temp >= :cobertura) AS n_temp,
       avg(chuva) FILTER (WHERE n_chuva >= :cobertura) AS chuva_mm,
       count(*) FILTER (WHERE n_chuva >= :cobertura) AS n_chuva,
       avg(rs) FILTER (WHERE n_rs >= :cobertura) AS rs_mj_m2,
       count(*) FILTER (WHERE n_rs >= :cobertura) AS n_rs
FROM por_estacao
GROUP BY dia
ORDER BY dia
"""


def limites_utc(inicio: date, fim: date) -> tuple[datetime, datetime]:
    """[de, ate) em UTC que cobre os dias civis de Brasília de `inicio` a `fim`."""
    de = datetime.combine(inicio, time(0), tzinfo=timezone.utc) + FUSO_UTC_MENOS_3
    ate = datetime.combine(fim + timedelta(days=1), time(0), tzinfo=timezone.utc) + FUSO_UTC_MENOS_3
    return de, ate


async def agregar(
    sessao, lat: float, lon: float, inicio: date, fim: date, raio_km: float, cobertura_min_horas: int
) -> dict[date, dict[str, tuple[float, int]]]:
    """dia -> campo -> (valor, número de estações). Variável sem estação que atenda não aparece."""
    de, ate = limites_utc(inicio, fim)
    params = {**parametros_proximidade(lat, lon, raio_km), "de": de, "ate": ate, "cobertura": cobertura_min_horas}
    resultado = await sessao.execute(text(_SQL), params)
    saida: dict[date, dict[str, tuple[float, int]]] = {}
    for r in resultado.mappings():
        dia: dict[str, tuple[float, int]] = {}
        for campo, n in (("tmax_c", "n_temp"), ("tmin_c", "n_temp"), ("chuva_mm", "n_chuva"), ("rs_mj_m2", "n_rs")):
            if r[n] and r[campo] is not None:
                dia[campo] = (float(r[campo]), int(r[n]))
        if dia:
            saida[r["dia"]] = dia
    return saida
