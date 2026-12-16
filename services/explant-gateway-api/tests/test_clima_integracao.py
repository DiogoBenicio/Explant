"""Integração das rotas de clima: postgres real; os dados entram como `explant_projector` (dono de `leitura`),
sempre com fonte de prefixo `teste_clima` e apagados antes e depois. O gateway lê com o papel dele."""
from datetime import datetime, timedelta, timezone

import httpx
import pytest
import pytest_asyncio
from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine

from app.dependencias import Dependencias
from app.main import criar_app
from explant_shared.geo import haversine_km

from .conftest import PG_GATEWAY, PG_PROJECTOR

pytestmark = pytest.mark.integracao

FA, FB, FM = "teste_clima_a", "teste_clima_b", "teste_clima_massa"
DIA = datetime(2026, 1, 10, tzinfo=timezone.utc)
CENTRO = (-22.91, -43.17)
_LIMPAR = [
    "DELETE FROM leitura.observacao_horaria WHERE fonte LIKE 'teste\\_clima%'",
    "DELETE FROM leitura.estacao WHERE fonte LIKE 'teste\\_clima%'",
    "DELETE FROM leitura.fonte_saude WHERE fonte LIKE 'teste\\_clima%'",
]

ESTACOES = [  # fonte, codigo, nome, lat, lon, uf
    (FA, "A1", "Centro", -22.90, -43.17, "RJ"),
    (FA, "A2", "Botafogo", -22.95, -43.20, "RJ"),
    (FA, "A3", "Longe", -22.99, -43.40, "RJ"),
    (FA, "A4", "Sem observação", -23.55, -46.63, "SP"),
    (FB, "B1", "Outra fonte", -22.92, -43.18, "RJ"),
]


async def _inserir(con):
    await con.execute(text(
        "INSERT INTO leitura.estacao (fonte, codigo, nome, lat, lon, uf, occurred_at) "
        "VALUES (:f, :c, :n, :lat, :lon, :uf, now())"),
        [dict(f=f, c=c, n=n, lat=lat, lon=lon, uf=uf) for f, c, n, lat, lon, uf in ESTACOES])
    # A1: as 24 h do dia; A2: duas horas; A3: uma hora; B1: uma hora; ORF: sem estação no catálogo
    horas = [(FA, "A1", DIA + timedelta(hours=h)) for h in range(24)]
    horas += [(FA, "A2", DIA + timedelta(hours=5)), (FA, "A2", DIA + timedelta(hours=9)),
              (FA, "A3", DIA + timedelta(hours=1)), (FB, "B1", DIA + timedelta(hours=2))]
    horas += [(FA, "ORF", DIA + timedelta(hours=h)) for h in (0, 1, 2)]
    await con.execute(text(
        "INSERT INTO leitura.observacao_horaria (fonte, codigo, hora_utc, chuva_mm, temperatura_c, qualidade, "
        "completa, occurred_at) VALUES (:f, :c, :h, 1.5, 25.0, 'ok', :ok, now())"),
        [dict(f=f, c=c, h=h, ok=(c == "A1")) for f, c, h in horas])
    await con.execute(text(
        "INSERT INTO leitura.fonte_saude (fonte, nome, habilitada, status, ultimo_sucesso, occurred_at) VALUES "
        "('teste_clima_ok', 'Fonte ok', true, 'ok', :d, now()), "
        "('teste_clima_semcred', 'Sem credencial', true, 'sem_credencial', NULL, now()), "
        "('teste_clima_off', 'Desabilitada', false, 'desabilitada', NULL, now())"), {"d": DIA})


@pytest_asyncio.fixture
async def dados():
    eng = create_async_engine(PG_PROJECTOR)
    async with eng.begin() as con:
        for s in _LIMPAR:
            await con.exec_driver_sql(s)
        await _inserir(con)
    yield eng
    async with eng.begin() as con:
        for s in _LIMPAR:
            await con.exec_driver_sql(s)
    await eng.dispose()


@pytest_asyncio.fixture
async def http(dados):
    gw = create_async_engine(PG_GATEWAY)
    app = criar_app(Dependencias(gw, None))
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app, raise_app_exceptions=False),
                                 base_url="http://t", timeout=30) as c:
        yield c
    await gw.dispose()


def _por_chave(itens):
    return {(i["fonte"], i["codigo"]): i for i in itens}


# --- fontes ------------------------------------------------------------------------------------

async def test_fonte_sem_credencial(http):
    r = await http.get("/api/sources")
    assert r.status_code == 200
    f = {i["id"]: i for i in r.json()["itens"]}["teste_clima_semcred"]
    assert f == {"id": "teste_clima_semcred", "nome": "Sem credencial", "habilitada": True,
                 "status": "sem_credencial", "ultimo_sucesso": None}


async def test_fonte_desabilitada(http):
    f = {i["id"]: i for i in (await http.get("/api/sources")).json()["itens"]}["teste_clima_off"]
    assert f["habilitada"] is False and f["status"] == "desabilitada" and f["ultimo_sucesso"] is None


async def test_fonte_ok_traz_ultimo_sucesso(http):
    f = {i["id"]: i for i in (await http.get("/api/sources")).json()["itens"]}["teste_clima_ok"]
    assert f["status"] == "ok" and f["ultimo_sucesso"] == "2026-01-10T00:00:00Z"


# --- estações ----------------------------------------------------------------------------------

async def test_filtro_por_uf(http):
    r = await http.get("/api/stations?uf=RJ&limit=10")
    corpo = r.json()
    assert r.status_code == 200
    assert 1 <= len(corpo["itens"]) <= 10
    assert all(i["uf"] == "RJ" for i in corpo["itens"])
    assert corpo["total"] >= 4  # as 4 estações RJ do teste, mais as reais que existirem


async def test_filtro_por_fonte_e_uf_total_exato_e_ultima_hora(http):
    r = await http.get(f"/api/stations?fonte={FA}&uf=rj")
    corpo = r.json()
    assert corpo["total"] == 3
    est = _por_chave(corpo["itens"])
    assert set(est) == {(FA, "A1"), (FA, "A2"), (FA, "A3")}
    assert est[(FA, "A1")]["ultima_hora"] == "2026-01-10T23:00:00Z"
    assert est[(FA, "A2")]["ultima_hora"] == "2026-01-10T09:00:00Z"
    assert est[(FA, "A1")]["nome"] == "Centro" and est[(FA, "A1")]["lat"] == -22.90
    assert corpo["atualizado_em"] is not None


async def test_estacao_sem_observacao_tem_ultima_hora_nula(http):
    corpo = (await http.get(f"/api/stations?fonte={FA}&uf=SP")).json()
    assert corpo["total"] == 1 and corpo["itens"][0]["ultima_hora"] is None


async def test_paginacao(http):
    p1 = (await http.get(f"/api/stations?fonte={FA}&limit=2&offset=0")).json()
    p2 = (await http.get(f"/api/stations?fonte={FA}&limit=2&offset=2")).json()
    assert p1["total"] == p2["total"] == 4
    assert [i["codigo"] for i in p1["itens"]] == ["A1", "A2"]
    assert [i["codigo"] for i in p2["itens"]] == ["A3", "A4"]


async def test_limite_invalido(http):
    r = await http.get("/api/stations?limit=1000")
    assert r.status_code == 400
    assert r.json() == {"error": "limit deve estar entre 1 e 500"}


# --- próximas ----------------------------------------------------------------------------------

async def test_ponto_no_rio_de_janeiro(http):
    r = await http.get(f"/api/stations/nearest?lat={CENTRO[0]}&lon={CENTRO[1]}&raio_km=10")
    assert r.status_code == 200
    itens = r.json()["itens"]
    dist = [i["distancia_km"] for i in itens]
    assert dist == sorted(dist) and all(d <= 10 for d in dist)
    est = _por_chave(itens)
    assert (FA, "A1") in est and (FA, "A2") in est and (FB, "B1") in est
    assert (FA, "A3") not in est and (FA, "A4") not in est  # A3 a ~25 km, A4 em SP
    esperado = haversine_km(*CENTRO, -22.90, -43.17)
    assert est[(FA, "A1")]["distancia_km"] == pytest.approx(esperado, abs=0.01)
    assert est[(FA, "A1")]["ultima_hora"] == "2026-01-10T23:00:00Z"


async def test_proximas_respeita_limit(http):
    itens = (await http.get(f"/api/stations/nearest?lat={CENTRO[0]}&lon={CENTRO[1]}&raio_km=10&limit=1")).json()["itens"]
    assert len(itens) == 1


async def test_nenhuma_estacao_no_raio(http):
    r = await http.get("/api/stations/nearest?lat=-60&lon=-20&raio_km=5")
    assert r.status_code == 200
    assert r.json()["itens"] == []
    assert "atualizado_em" in r.json()


async def test_coordenada_invalida(http):
    r = await http.get("/api/stations/nearest?lat=95&lon=-43")
    assert r.status_code == 400
    assert r.json() == {"error": "lat deve estar entre -90 e 90"}


# --- série -------------------------------------------------------------------------------------

def _serie(estacao, ini="2026-01-10T00:00:00Z", fim="2026-01-11T00:00:00Z", fonte=FA):
    return f"/api/observations?fonte={fonte}&estacao={estacao}&inicio={ini}&fim={fim}"


async def test_serie_de_um_dia(http):
    r = await http.get(_serie("A1"))
    assert r.status_code == 200
    corpo = r.json()
    itens = corpo["itens"]
    assert len(itens) == 24
    horas = [i["hora_utc"] for i in itens]
    assert horas == sorted(horas) and horas[0] == "2026-01-10T00:00:00Z" and horas[-1] == "2026-01-10T23:00:00Z"
    assert all("qualidade" in i and "completa" in i for i in itens)
    assert itens[0]["chuva_mm"] == 1.5 and itens[0]["temperatura_c"] == 25.0 and itens[0]["umidade_pct"] is None
    assert itens[0]["qualidade"] == "ok" and itens[0]["completa"] is True
    assert corpo["fonte"] == FA and corpo["estacao"] == "A1"


async def test_serie_aceita_mais_sem_codificar_no_fuso(http):
    r = await http.get(_serie("A1", "2026-01-10T00:00:00+00:00", "2026-01-10T03:00:00+00:00"))
    assert r.status_code == 200 and len(r.json()["itens"]) == 3  # [inicio, fim)


async def test_intervalo_longo_demais(http):
    r = await http.get(_serie("A1", "2026-01-01T00:00:00Z", "2026-02-10T00:00:00Z"))
    assert r.status_code == 400
    assert r.json() == {"error": "Intervalo máximo de 31 dias"}


async def test_estacao_inexistente(http):
    r = await http.get(_serie("NAOEXISTE"))
    assert r.status_code == 404
    assert r.json() == {"error": "Estação não encontrada"}
    assert (await http.get(_serie("A1", fonte="teste_clima_inexistente"))).status_code == 404


async def test_estacao_so_com_observacoes(http):
    r = await http.get(_serie("ORF"))
    assert r.status_code == 200
    assert len(r.json()["itens"]) == 3


async def test_estacao_cadastrada_sem_horas_no_intervalo_e_200_vazio(http):
    r = await http.get(_serie("A4"))
    assert r.status_code == 200 and r.json()["itens"] == []
    r = await http.get(_serie("A1", "2026-03-01T00:00:00Z", "2026-03-02T00:00:00Z"))
    assert r.status_code == 200 and r.json()["itens"] == []


# --- últimas -----------------------------------------------------------------------------------

async def test_ultimas_do_rj(http):
    r = await http.get(f"/api/observations/latest?uf=RJ&fonte={FA}")
    assert r.status_code == 200
    itens = r.json()["itens"]
    assert [i["codigo"] for i in itens] == ["A1", "A2", "A3"]  # A4 (SP) e ORF (sem catálogo) fora
    est = _por_chave(itens)
    assert est[(FA, "A1")]["hora_utc"] == "2026-01-10T23:00:00Z"
    assert est[(FA, "A2")]["hora_utc"] == "2026-01-10T09:00:00Z"
    assert est[(FA, "A1")]["uf"] == "RJ" and est[(FA, "A1")]["chuva_mm"] == 1.5
    assert "qualidade" in itens[0] and "completa" in itens[0] and "distancia_km" not in itens[0]


async def test_ultimas_so_uf_sem_repetir_estacao(http):
    itens = (await http.get("/api/observations/latest?uf=RJ")).json()["itens"]
    chaves = [(i["fonte"], i["codigo"]) for i in itens]
    assert len(chaves) == len(set(chaves)) and all(i["uf"] == "RJ" for i in itens)
    assert (FA, "A1") in chaves and (FB, "B1") in chaves


async def test_ultimas_filtros_combinam_por_and_com_raio(http):
    r = await http.get(f"/api/observations/latest?uf=RJ&fonte={FA}&lat={CENTRO[0]}&lon={CENTRO[1]}&raio_km=10")
    itens = r.json()["itens"]
    assert [i["codigo"] for i in itens] == ["A1", "A2"]
    assert itens[0]["distancia_km"] <= itens[1]["distancia_km"] <= 10


async def test_ultimas_sem_filtro_corta_em_500(http, dados):
    async with dados.begin() as con:
        await con.execute(text(
            "INSERT INTO leitura.estacao (fonte, codigo, nome, lat, lon, uf, occurred_at) "
            "SELECT :f, 'M' || lpad(CAST(g AS text), 4, '0'), 'massa', -10, -40, 'BA', now() "
            "FROM generate_series(1, 510) g"), {"f": FM})
        await con.execute(text(
            "INSERT INTO leitura.observacao_horaria (fonte, codigo, hora_utc, occurred_at) "
            "SELECT :f, 'M' || lpad(CAST(g AS text), 4, '0'), :h, now() FROM generate_series(1, 510) g"),
            {"f": FM, "h": DIA})
    # sem filtro: o corte vale para as 500 primeiras estações; as sem observação (reais, no banco) saem do resultado
    r = await http.get("/api/observations/latest")
    itens = r.json()["itens"]
    assert r.status_code == 200 and 0 < len(itens) <= 500
    chaves = [(i["fonte"], i["codigo"]) for i in itens]
    assert chaves == sorted(chaves)
    # com todas as estações da fonte com observação, o corte é exatamente 500
    r = await http.get(f"/api/observations/latest?fonte={FM}")
    chaves = [(i["fonte"], i["codigo"]) for i in r.json()["itens"]]
    assert len(chaves) == 500 and chaves == sorted(chaves) and chaves[-1][1] == "M0500"


async def test_ultimas_corta_estacoes_antes_da_observacao(http, dados):
    """Estação sem observação ocupa vaga do corte de 500 e não aparece (design D6)."""
    async with dados.begin() as con:
        await con.execute(text(
            "INSERT INTO leitura.estacao (fonte, codigo, nome, lat, lon, uf, occurred_at) "
            "SELECT :f, 'M' || lpad(CAST(g AS text), 4, '0'), 'massa', -10, -40, 'BA', now() "
            "FROM generate_series(1, 510) g"), {"f": FM})
        await con.execute(text(
            "INSERT INTO leitura.observacao_horaria (fonte, codigo, hora_utc, occurred_at) "
            "SELECT :f, 'M' || lpad(CAST(g AS text), 4, '0'), :h, now() FROM generate_series(1, 510) g "
            "WHERE g IN (1, 2, 3, 509, 510)"), {"f": FM, "h": DIA})
    itens = (await http.get(f"/api/observations/latest?fonte={FM}")).json()["itens"]
    assert [i["codigo"] for i in itens] == ["M0001", "M0002", "M0003"]


async def test_ultimas_parametro_invalido(http):
    r = await http.get("/api/observations/latest?lat=-22")
    assert r.status_code == 400
    assert r.json() == {"error": "lat e lon devem ser informados juntos"}


# --- atualidade e papel ------------------------------------------------------------------------

async def test_atualizado_em_e_o_maximo_da_saude(http, dados):
    async with dados.connect() as con:
        maximo = (await con.exec_driver_sql("SELECT max(atualizado_em) FROM leitura.fonte_saude")).scalar()
    for url in ("/api/sources", "/api/stations?limit=1", f"/api/stations/nearest?lat=-60&lon=-20",
                _serie("A1"), "/api/observations/latest?fonte=" + FB):
        r = await http.get(url)
        assert r.status_code == 200, url
        assert datetime.fromisoformat(r.json()["atualizado_em"]) == maximo, url
