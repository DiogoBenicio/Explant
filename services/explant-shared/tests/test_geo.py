import pytest

from explant_shared import geo


def test_haversine_rio_sao_paulo():
    # Rio (-22.9068, -43.1729) a São Paulo (-23.5505, -46.6333): ~360 km
    assert geo.haversine_km(-22.9068, -43.1729, -23.5505, -46.6333) == pytest.approx(360.7, abs=1)


def test_haversine_mesmo_ponto_zero():
    assert geo.haversine_km(-10, -40, -10, -40) == 0


def test_caixa_contem_o_circulo():
    c = geo.caixa(-22.91, -43.17, 30)
    assert c["lat_max"] - c["lat_min"] == pytest.approx(2 * 30 / geo.KM_POR_GRAU_LAT)
    # ponto a ~30 km ao norte e a ~30 km a leste estão dentro (bordas)
    assert c["lat_min"] < -22.91 - 29 / 111.195 and c["lat_max"] > -22.91 + 29 / 111.195
    assert c["lon_min"] < -43.17 < c["lon_max"]
    # ponto a 29,9 km a leste pelo haversine cai dentro da caixa
    lon_leste = -43.17 + 29.9 / (111.195 * 0.9209)
    assert geo.haversine_km(-22.91, -43.17, -22.91, lon_leste) <= 30
    assert c["lon_min"] <= lon_leste <= c["lon_max"]


def test_parametros_e_fragmentos_usam_nomes_esperados():
    p = geo.parametros_proximidade(-22.9, -43.2, 10)
    assert {"lat", "lon", "raio_km", "lat_min", "lat_max", "lon_min", "lon_max"} <= p.keys()
    for nome in p:
        if nome != "raio_km":
            assert f":{nome}" in geo.CAIXA_SQL + geo.DISTANCIA_KM_SQL
    assert "x.lat" in geo.caixa_sql("x") and "x.lon" in geo.distancia_km_sql("x")


def test_caixa_perto_do_polo_nao_divide_por_zero():
    c = geo.caixa(90, 0, 50)
    assert c["lon_min"] == -180 and c["lon_max"] == 180
