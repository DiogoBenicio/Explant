"""Equivalência local entre `modelo.py` do worker e `simular_crescimento` da Lambda (tarefa 1.2, design D1).

A mesma série climática alimenta os dois lados: `buscar_dados_nasa_power` da Lambda lê uma resposta gravada da
NASA POWER (sem rede) e o DataFrame resultante vira a lista `dias` do worker. Só `requests` é substituído por stub
(a imagem não o instala); `pandas` e `aquacrop` são os reais. Spec: cenário "Equivalência com a Lambda".

Rodar (a partir da raiz do repositório; imagem pesada, com AquaCrop):
  EXPLANT_BUILD_TARGET=teste docker compose run --rm --build --no-deps \
    -v "$PWD/proj-lambda:/lambda:ro" -e LAMBDA_DIR=/lambda explant-simulation-worker pytest tests/test_equivalencia_lambda.py
"""
import importlib.util
import json
import os
import sys
import time
import types
from pathlib import Path

import pytest

from explant_simulation import modelo

FIXTURE = Path(__file__).parent / "fixtures" / "nasa_regiao1_2024-10-15_2025-03-15.json"
REGIAO, DT_I, DT_F = 60, "2024-10-15", "2025-03-15"
TOLERANCIA_PROD = 0.01  # 1 % (spec)


def _lambda_dir() -> Path:
    if os.environ.get("LAMBDA_DIR"):
        return Path(os.environ["LAMBDA_DIR"])
    pais = Path(__file__).resolve().parents
    return pais[3] / "proj-lambda" if len(pais) > 3 else Path("/nao-existe/proj-lambda")


LAMBDA_DIR = _lambda_dir()
if not (LAMBDA_DIR / "lambda_function.py").is_file():
    pytest.skip("proj-lambda indisponível: defina LAMBDA_DIR (volume somente leitura)", allow_module_level=True)


@pytest.fixture(scope="module")
def lambda_fn():
    corpo = json.loads(FIXTURE.read_text())

    class Resposta:
        def raise_for_status(self):
            pass

        def json(self):
            return corpo

    requests = types.ModuleType("requests")
    requests.RequestException = type("RequestException", (Exception,), {})
    requests.get = lambda *a, **k: Resposta()
    anterior = sys.modules.get("requests")
    sys.modules["requests"] = requests
    try:
        spec = importlib.util.spec_from_file_location("lambda_function_equiv", LAMBDA_DIR / "lambda_function.py")
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
    finally:
        if anterior is None:
            sys.modules.pop("requests", None)
        else:
            sys.modules["requests"] = anterior
    return mod


@pytest.fixture(scope="module")
def serie(lambda_fn):
    """(DataFrame da Lambda, `dias` equivalentes para o worker) a partir da mesma resposta da NASA."""
    df = lambda_fn.buscar_dados_nasa_power(-18.9186, -48.2772, DT_I, DT_F)
    dias = [
        {"data": d.date().isoformat(), "tmin_c": tmin, "tmax_c": tmax, "chuva_mm": p, "et0_mm": et0}
        for d, tmin, tmax, p, et0 in zip(df["Date"], df["MinTemp"], df["MaxTemp"], df["Precipitation"], df["ReferenceET"])
    ]
    assert len(dias) == 152
    return df, dias


def test_catalogo_do_worker_igual_ao_da_lambda(lambda_fn):
    assert modelo.REGIOES == lambda_fn.REGIOES


@pytest.mark.parametrize("daily", [True, False])
def test_equivalencia_com_a_lambda(lambda_fn, serie, monkeypatch, daily):
    df, dias = serie
    monkeypatch.setattr(lambda_fn, "buscar_dados_nasa_power", lambda *a, **k: df.copy())
    cres_l, solo_l = lambda_fn.simular_crescimento(REGIAO, DT_I, DT_F, daily=daily, agua="FC", crop="Maize")

    t0 = time.perf_counter()
    cres_w, solo_w = modelo.simular_crescimento(REGIAO, DT_I, DT_F, dias, daily=daily, agua="FC", crop="Maize")
    print(f"\nmodelo.py daily={daily}: {time.perf_counter() - t0:.2f} s, {len(cres_w)} pontos, prod={solo_w['prod']}")

    assert len(cres_w) == len(cres_l) > 0
    assert solo_w["regiao"] == solo_l["regiao"]
    assert solo_w["prod"] == pytest.approx(solo_l["prod"], rel=TOLERANCIA_PROD)
