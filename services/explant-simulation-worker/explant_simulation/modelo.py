"""Modelo AquaCrop do worker (design D1): lógica de `simular_crescimento` da Lambda, sem buscar a NASA.

Recebe a série diária de `climate.series.ready` (`dias`) e devolve `(crescimento, solo)` no formato do corpo
200 da simulation-api. A Lambda (`proj-lambda/`) segue intacta; `tests/test_equivalencia_lambda.py` compara os dois.
Código síncrono e CPU-bound: o chamador roda num pool de processos (D3).
"""
from __future__ import annotations

import pandas as pd
from aquacrop import AquaCropModel, Crop, InitialWaterContent, Soil

from .erros import ParametroInvalido
from .regioes import REGIOES, carregar_regioes  # noqa: E402,F401  (catálogo sem AquaCrop; reexportado)

CULTURAS_VALIDAS = ["Maize", "Wheat", "Rice", "Cotton", "Potato", "Tomato", "Soybean"]
AGUA_NOMINAL = ("FC", "WP", "SAT")
AGUA_FORMATO = '"FC", "WP", "SAT" ou percentual de 0 a 100'


def interpretar_agua(agua):
    """Devolve ('nominal', 'FC') ou ('pct', float); None se inválido."""
    if isinstance(agua, bool):
        return None
    if isinstance(agua, str) and agua in AGUA_NOMINAL:
        return ("nominal", agua)
    if isinstance(agua, (int, float, str)):
        try:
            valor = float(agua)
        except ValueError:
            return None
        if valor == valor and 0 <= valor <= 100:
            return ("pct", valor)
    return None


def _campo(dia, nome):
    return dia[nome] if isinstance(dia, dict) else getattr(dia, nome)


def tabela_climatica(dias) -> pd.DataFrame:
    """Série de `climate.series.ready` (objetos `DiaClimatico` ou dicts) → DataFrame do AquaCrop (D1)."""
    return pd.DataFrame({
        "MinTemp": [_campo(d, "tmin_c") for d in dias],
        "MaxTemp": [_campo(d, "tmax_c") for d in dias],
        "Precipitation": [_campo(d, "chuva_mm") for d in dias],
        "ReferenceET": [_campo(d, "et0_mm") for d in dias],
        "Date": pd.to_datetime([str(_campo(d, "data")) for d in dias], format="%Y-%m-%d"),
    })


def simular_crescimento(regiao, dt_i, dt_f, dias, daily=True, agua="FC", crop="Maize"):
    """Simula o crescimento de uma cultura com AquaCrop sobre a série `dias`; devolve `(crescimento, solo)`."""
    if regiao not in REGIOES:
        raise ParametroInvalido(f"Região {regiao} não existe. Regiões válidas: {list(REGIOES.keys())}")
    if crop not in CULTURAS_VALIDAS:
        raise ParametroInvalido(f"Cultura {crop} não existe. Culturas válidas: {CULTURAS_VALIDAS}")
    reg = REGIOES[regiao]
    weather = tabela_climatica(dias)

    tipo_agua = interpretar_agua(agua)
    if tipo_agua is None:
        raise ParametroInvalido(f"Valor de agua inválido. Use {AGUA_FORMATO}")
    if tipo_agua[0] == "pct":
        umidade = InitialWaterContent(wc_type="Pct", value=[tipo_agua[1]])
    else:
        umidade = InitialWaterContent(value=[tipo_agua[1]])

    modelo = AquaCropModel(
        sim_start_time=dt_i.replace("-", "/"),
        sim_end_time=dt_f.replace("-", "/"),
        weather_df=weather,
        soil=Soil(soil_type=reg["solo"]),
        crop=Crop(crop, planting_date=dt_i.split("-")[1] + "/" + dt_i.split("-")[2]),
        initial_water_content=umidade,
    )

    modelo.run_model(till_termination=True)
    cg = modelo._outputs.crop_growth
    wf = modelo._outputs.water_flux
    fs = modelo._outputs.final_stats

    positivos = cg[cg["biomass"] > 0]
    fim = positivos.index.max() if len(positivos) > 0 else None

    if fim is None:
        res = pd.DataFrame({"alt_cm": [], "bio_ton": []})
    elif daily:
        res = pd.DataFrame({
            "alt_cm": (cg["z_root"] * 100).round(1),
            "bio_ton": (cg["biomass"] / 1000).round(2),
        }).iloc[:fim + 1]
    else:
        cg["week"] = (cg.index // 7) + 1
        w = cg.groupby("week").agg({"z_root": "last", "biomass": "last"}).reset_index()
        res = pd.DataFrame({
            "alt_cm": (w["z_root"] * 100).round(1),
            "bio_ton": (w["biomass"] / 1000).round(2),
        })
        res = res[res.index < (fim // 7) + 1]

    tr_sum = wf["Tr"].sum()
    prod_final = fs.iloc[0, 4] if len(fs) > 0 else 0

    solo = {
        "regiao": reg["nome"],
        "infilt": round(wf["Infl"].sum(), 1),
        "escoa": round(wf["Runoff"].sum(), 1),
        "percol": round(wf["DeepPerc"].sum(), 1),
        "stress": round(wf["TrPot"].sum() - tr_sum, 1),
        "efic": round((prod_final / tr_sum * 100), 2) if (tr_sum > 0 and len(fs) > 0) else 0,
        "prod": round(prod_final, 2) if len(fs) > 0 else 0,
    }
    return res.to_dict("records"), solo
