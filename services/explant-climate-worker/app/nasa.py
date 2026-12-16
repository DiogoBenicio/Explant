"""Cliente da NASA POWER (diário, por ponto), com os mesmos parâmetros da Lambda (design D2, D5).

Sem `time-standard`: a equivalência com `buscar_dados_nasa_power` não depende da base de tempo.
"""
from __future__ import annotations

import asyncio
import math
from datetime import date, datetime

import httpx

URL = "https://power.larc.nasa.gov/api/temporal/daily/point"
# parâmetro da NASA -> campo da série
PARAMETROS = {"T2M_MAX": "tmax_c", "T2M_MIN": "tmin_c", "PRECTOTCORR": "chuva_mm", "ALLSKY_SFC_SW_DWN": "rs_mj_m2"}
AUSENTE = -999

DiaNasa = dict[str, "float | None"]  # campo -> valor (None = ausente)


class NasaIndisponivel(Exception):
    """Timeout, erro HTTP ou resposta fora do formato; o handler converte em `clima_indisponivel`."""


def arredondar(valor: float) -> float:
    """Coordenada do comando com 4 casas: chave do cache e parâmetro da consulta."""
    return round(float(valor), 4) + 0.0  # + 0.0 troca -0.0 por 0.0 (chave do cache e consulta)


def interpretar(corpo: dict) -> dict[date, DiaNasa]:
    """Lê `properties.parameter`; -999 (ou parâmetro/dia ausente) vira None."""
    try:
        parametros = corpo["properties"]["parameter"]
        series = {campo: parametros[nome] for nome, campo in PARAMETROS.items()}
        chaves = set().union(*(set(s) for s in series.values()))
        dias: dict[date, DiaNasa] = {}
        for chave in sorted(chaves):
            dia = datetime.strptime(chave, "%Y%m%d").date()
            valores: DiaNasa = {}
            for campo, serie in series.items():
                v = serie.get(chave)
                v = None if v is None or v == AUSENTE else float(v)
                valores[campo] = v if v is not None and math.isfinite(v) else None
            dias[dia] = valores
        return dias
    except (KeyError, TypeError, ValueError, AttributeError) as exc:
        raise NasaIndisponivel(f"resposta fora do formato: {type(exc).__name__}") from exc


async def consultar(lat: float, lon: float, inicio: date, fim: date, timeout_s: float) -> dict[date, DiaNasa]:
    """Uma consulta para o intervalo. O tempo total é limitado a `timeout_s` (o do httpx é por fase)."""
    params = {
        "parameters": ",".join(PARAMETROS),
        "community": "AG",
        "longitude": lon,
        "latitude": lat,
        "start": inicio.strftime("%Y%m%d"),
        "end": fim.strftime("%Y%m%d"),
        "format": "JSON",
    }

    async def _buscar() -> dict:
        async with httpx.AsyncClient(timeout=timeout_s) as cliente:
            resposta = await cliente.get(URL, params=params)
            resposta.raise_for_status()
            return resposta.json()

    try:
        corpo = await asyncio.wait_for(_buscar(), timeout=timeout_s)
    except asyncio.TimeoutError as exc:
        raise NasaIndisponivel("timeout") from exc
    except httpx.HTTPStatusError as exc:
        raise NasaIndisponivel(f"http {exc.response.status_code}") from exc
    except (httpx.HTTPError, ValueError) as exc:
        raise NasaIndisponivel(type(exc).__name__) from exc
    return interpretar(corpo)
