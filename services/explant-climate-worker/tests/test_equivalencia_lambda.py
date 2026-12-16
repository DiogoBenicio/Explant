"""Equivalência offline entre a série do worker (sem estação) e `buscar_dados_nasa_power` da Lambda (tarefa 3.1).

Uma única resposta real da NASA POWER (região 1, 2024-10-15 a 2025-03-15, gravada em `fixtures/`) alimenta
os dois lados. O código da Lambda vem de `proj-lambda/` (volume somente leitura em /lambda, ou o caminho
do repositório fora do container). O módulo é carregado com `requests`, `pandas` e `aquacrop` substituídos
por stubs mínimos (a imagem de teste não os tem e não se adiciona dependência): o que se prova é o
parse, a ordem dos valores e a expressão de ET0 da função, que são Python puro; `DataFrame` vira o dict.

Rodar (a partir da raiz do repositório):
  docker compose run --rm --no-deps -v "$PWD/proj-lambda:/lambda:ro" -e LAMBDA_DIR=/lambda \
    explant-climate-worker pytest tests/test_equivalencia_lambda.py
"""
import importlib.util
import json
import os
import sys
import types
from datetime import date, datetime
from pathlib import Path

import pytest
import respx
from httpx import Response

from app import nasa
from app.comando import Servico
from app.config import Config
from conftest import comando
from explant_shared import validar
from test_comando import banco  # noqa: F401  (fixture: sem estação e sem cache)

FIXTURE = Path(__file__).parent / "fixtures" / "nasa_regiao1_2024-10-15_2025-03-15.json"
# fora do container, o padrão é o proj-lambda/ do repositório; no container, defina LAMBDA_DIR
def _lambda_dir() -> Path:
    if os.environ.get("LAMBDA_DIR"):
        return Path(os.environ["LAMBDA_DIR"])
    pais = Path(__file__).resolve().parents
    return pais[3] / "proj-lambda" if len(pais) > 3 else Path("/nao-existe/proj-lambda")


LAMBDA_DIR = _lambda_dir()
if not (LAMBDA_DIR / "lambda_function.py").is_file():
    pytest.skip("proj-lambda indisponível: defina LAMBDA_DIR (volume somente leitura)", allow_module_level=True)
REGIAO_1 = {"lat": -18.9186, "lon": -48.2772}  # regions.json, id 1 (conferido abaixo contra o catálogo)
DT_I, DT_F = "2024-10-15", "2025-03-15"
# ET0 sai da mesma expressão nos dois lados: só ruído de ponto flutuante; a spec exige ≤ 0,01 mm.
TOLERANCIA_ET0_MM = 0.01
TOLERANCIA_CAMPOS = 1e-9
HOJE = date(2026, 1, 10)


class _Quadro(dict):
    """Stub de `pd.DataFrame(dict)`."""


def _carregar_lambda(monkeypatch):
    requests = types.ModuleType("requests")
    requests.RequestException = type("RequestException", (Exception,), {})
    requests.get = lambda *a, **k: pytest.fail("requests.get sem monkeypatch")
    pandas = types.ModuleType("pandas")
    pandas.DataFrame = _Quadro
    pandas.to_datetime = lambda valores, format: [datetime.strptime(v, format) for v in valores]
    aquacrop = types.ModuleType("aquacrop")
    for nome in ("AquaCropModel", "Soil", "Crop", "InitialWaterContent"):
        setattr(aquacrop, nome, object)
    for nome, mod in (("requests", requests), ("pandas", pandas), ("aquacrop", aquacrop)):
        monkeypatch.setitem(sys.modules, nome, mod)
    spec = importlib.util.spec_from_file_location("lambda_function_equiv", LAMBDA_DIR / "lambda_function.py")
    modulo = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(modulo)
    return modulo


@pytest.fixture(scope="module")
def corpo_nasa() -> dict:
    return json.loads(FIXTURE.read_text())


@pytest.fixture
def lambda_fn(monkeypatch, corpo_nasa):
    """(módulo da Lambda, lista das chamadas a `requests.get`) com o HTTP trocado pela fixture."""
    modulo = _carregar_lambda(monkeypatch)
    chamadas = []

    class Resposta:
        def raise_for_status(self):
            pass

        def json(self):
            return corpo_nasa

    def get(url, params=None, timeout=None):
        chamadas.append((url, params, timeout))
        return Resposta()

    monkeypatch.setattr(modulo.requests, "get", get)
    return modulo, chamadas


async def _serie_do_worker(sessao, corpo_nasa):
    async def consultar(lat, lon, inicio, fim, timeout_s):
        return nasa.interpretar(corpo_nasa)

    env = comando(latitude=REGIAO_1["lat"], longitude=REGIAO_1["lon"], inicio=DT_I, fim=DT_F)
    await Servico(Config(nasa_timeout_s=30), consultar_nasa=consultar, hoje=lambda: HOJE).tratar(
        sessao, env, validar(env.para_json())[1])
    [(rk, resp)] = sessao.respostas()
    assert rk == "climate.series.ready"
    return validar(resp.para_json())[1].dias


def test_fixture_e_regiao_1_do_catalogo():
    catalogo = json.loads((LAMBDA_DIR / "regions.json").read_text(encoding="utf-8"))
    r1 = next(r for r in catalogo if r["id"] == 1)
    assert (r1["lat"], r1["lon"]) == (REGIAO_1["lat"], REGIAO_1["lon"])


def test_fixture_cobre_152_dias_sem_ausentes(corpo_nasa):
    for serie in corpo_nasa["properties"]["parameter"].values():
        assert len(serie) == 152 and -999 not in serie.values()


async def test_series_equivalentes_dia_a_dia(sessao, banco, lambda_fn, corpo_nasa):  # noqa: F811
    modulo, chamadas = lambda_fn
    df = modulo.buscar_dados_nasa_power(REGIAO_1["lat"], REGIAO_1["lon"], DT_I, DT_F)
    dias = await _serie_do_worker(sessao, corpo_nasa)

    assert len(chamadas) == 1
    assert len(dias) == 152 == len(df["Date"])
    for i, dia in enumerate(dias):
        assert df["Date"][i].date() == dia.data, f"data do dia {i}"
        assert dia.tmax_c == pytest.approx(df["MaxTemp"][i], abs=TOLERANCIA_CAMPOS)
        assert dia.tmin_c == pytest.approx(df["MinTemp"][i], abs=TOLERANCIA_CAMPOS)
        assert dia.chuva_mm == pytest.approx(df["Precipitation"][i], abs=TOLERANCIA_CAMPOS)
        assert abs(dia.et0_mm - df["ReferenceET"][i]) <= TOLERANCIA_ET0_MM, f"ET0 de {dia.data}"
    # rs não sai do DataFrame da Lambda: confere com o valor bruto da fixture
    rad = corpo_nasa["properties"]["parameter"]["ALLSKY_SFC_SW_DWN"]
    assert [d.rs_mj_m2 for d in dias] == [rad[d.data.strftime("%Y%m%d")] for d in dias]


@respx.mock
async def test_parametros_da_consulta_iguais_aos_da_lambda(lambda_fn, corpo_nasa):
    modulo, chamadas = lambda_fn
    modulo.buscar_dados_nasa_power(REGIAO_1["lat"], REGIAO_1["lon"], DT_I, DT_F)
    rota = respx.get(nasa.URL).mock(return_value=Response(200, json=corpo_nasa))
    await nasa.consultar(REGIAO_1["lat"], REGIAO_1["lon"], date(2024, 10, 15), date(2025, 3, 15), 30)

    url_lambda, params_lambda, timeout_lambda = chamadas[0]
    assert url_lambda == nasa.URL and timeout_lambda == 30
    assert dict(rota.calls.last.request.url.params) == {k: str(v) for k, v in params_lambda.items()}
