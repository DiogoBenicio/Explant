import pytest

from app.config import Config, desde_ambiente


def test_padroes():
    assert desde_ambiente({}) == Config(30.0, 20, 30.0)
    assert desde_ambiente({"CLIMATE_RAIO_KM": ""}) == Config()


def test_valores_do_ambiente():
    c = desde_ambiente({"CLIMATE_RAIO_KM": "12.5", "CLIMATE_COBERTURA_MIN_HORAS": "18", "NASA_POWER_TIMEOUT_S": "5"})
    assert (c.raio_km, c.cobertura_min_horas, c.nasa_timeout_s) == (12.5, 18, 5.0)


@pytest.mark.parametrize("env", [
    {"CLIMATE_RAIO_KM": "abc"}, {"CLIMATE_RAIO_KM": "0"}, {"CLIMATE_RAIO_KM": "nan"},
    {"CLIMATE_COBERTURA_MIN_HORAS": "0"}, {"CLIMATE_COBERTURA_MIN_HORAS": "25"},
    {"NASA_POWER_TIMEOUT_S": "-1"},
])
def test_invalidos(env):
    with pytest.raises(ValueError):
        desde_ambiente(env)
