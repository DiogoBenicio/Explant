"""Cliente da NASA POWER (cenário "NASA com dia ausente"; sem rede: respx)."""
import asyncio
from datetime import date

import httpx
import pytest
import respx

from app import nasa
from nasa_falsa import corpo

I, F = date(2024, 10, 15), date(2024, 10, 19)


@respx.mock
async def test_parametros_iguais_aos_da_lambda_e_sem_time_standard():
    rota = respx.get(nasa.URL).respond(json=corpo(I, F))
    dias = await nasa.consultar(-18.9186, -48.2772, I, F, timeout_s=5)
    q = dict(rota.calls.last.request.url.params)
    assert q == {"parameters": "T2M_MAX,T2M_MIN,PRECTOTCORR,ALLSKY_SFC_SW_DWN", "community": "AG",
                 "longitude": "-48.2772", "latitude": "-18.9186", "start": "20241015", "end": "20241019", "format": "JSON"}
    assert len(dias) == 5 and dias[I] == {"tmax_c": 30.0, "tmin_c": 20.0, "chuva_mm": 0.0, "rs_mj_m2": 18.0}


@respx.mock
async def test_menos_999_vira_ausente_so_no_parametro_afetado():
    d = date(2024, 10, 17)
    respx.get(nasa.URL).respond(json=corpo(I, F, ausentes={d: ("ALLSKY_SFC_SW_DWN",)}))
    dias = await nasa.consultar(-18.9, -48.2, I, F, timeout_s=5)
    assert dias[d]["rs_mj_m2"] is None and dias[d]["tmax_c"] is not None


@respx.mock
async def test_dia_fora_da_resposta_nao_aparece():
    d = date(2024, 10, 17)
    respx.get(nasa.URL).respond(json=corpo(I, F, omitir=(d,)))
    assert d not in await nasa.consultar(-18.9, -48.2, I, F, timeout_s=5)


@respx.mock
@pytest.mark.parametrize("resposta", [
    httpx.Response(500), httpx.Response(422, json={"messages": ["x"]}),
    httpx.Response(200, text="<html>"), httpx.Response(200, json={"properties": {}}),
    httpx.Response(200, json={"properties": {"parameter": {"T2M_MAX": {"2024-10-15": 1}, "T2M_MIN": {}, "PRECTOTCORR": {}, "ALLSKY_SFC_SW_DWN": {}}}}),
])
async def test_erros_viram_nasa_indisponivel(resposta):
    respx.get(nasa.URL).mock(return_value=resposta)
    with pytest.raises(nasa.NasaIndisponivel):
        await nasa.consultar(-18.9, -48.2, I, F, timeout_s=5)


@respx.mock
async def test_erro_de_rede_vira_nasa_indisponivel():
    respx.get(nasa.URL).mock(side_effect=httpx.ConnectError("sem rede"))
    with pytest.raises(nasa.NasaIndisponivel):
        await nasa.consultar(-18.9, -48.2, I, F, timeout_s=5)


@respx.mock
async def test_timeout_total():
    async def lenta(request):
        await asyncio.sleep(2)
        return httpx.Response(200, json=corpo(I, F))

    respx.get(nasa.URL).mock(side_effect=lenta)
    with pytest.raises(nasa.NasaIndisponivel, match="timeout"):
        await nasa.consultar(-18.9, -48.2, I, F, timeout_s=0.1)


def test_arredondar_4_casas():
    assert nasa.arredondar(-18.918649) == -18.9186
    assert nasa.arredondar(-48.27725) == pytest.approx(-48.2773, abs=1e-4)


def test_arredondar_normaliza_zero_negativo():
    for v in (-0.0, -0.00001, 0.0):
        r = nasa.arredondar(v)
        assert r == 0.0 and str(r) == "0.0"


def test_interpretar_valor_nao_finito_vira_ausente():
    corpo_nan = corpo(I, I)
    corpo_nan["properties"]["parameter"]["T2M_MAX"]["20241015"] = float("nan")
    corpo_nan["properties"]["parameter"]["T2M_MIN"]["20241015"] = float("inf")
    d = nasa.interpretar(corpo_nan)[I]
    assert d["tmax_c"] is None and d["tmin_c"] is None and d["chuva_mm"] is not None
