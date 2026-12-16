"""Cenários da spec weather-query que não dependem de dados: validação (400), 503, atualidade e docs."""
from datetime import datetime, timedelta, timezone

import httpx
import pytest
from sqlalchemy.exc import DBAPIError

from app.dependencias import Dependencias
from app.main import criar_app


class _Resultado:
    def __init__(self, linhas=(), escalar=None):
        self._linhas, self._escalar = list(linhas), escalar

    def fetchall(self):
        return self._linhas

    def scalar(self):
        return self._escalar


class _Con:
    def __init__(self, roteiro):
        self.roteiro = roteiro
        self.sqls = []

    async def execute(self, stmt, params=None):
        sql = str(stmt)
        self.sqls.append(sql)
        return self.roteiro(sql, params)


class _Begin:
    def __init__(self, con):
        self.con = con

    async def __aenter__(self):
        return self.con

    async def __aexit__(self, *a):
        return False


class EngineFalso:
    def __init__(self, roteiro=lambda sql, params: _Resultado()):
        self.con = _Con(roteiro)

    def begin(self):
        return _Begin(self.con)


class _Broker:
    async def ping(self, timeout):
        return True


def app_com(engine=None, **kw):
    return criar_app(Dependencias(engine or EngineFalso(), _Broker()), **kw)


def cliente(app):
    return httpx.AsyncClient(transport=httpx.ASGITransport(app=app, raise_app_exceptions=False), base_url="http://t")


async def get(url, engine=None, **kw):
    app = app_com(engine, **kw)
    async with cliente(app) as c:
        return await c.get(url)


# --- validação: 400 com mensagem própria, sem tocar no banco -----------------------------------

@pytest.mark.parametrize("url,msg", [
    ("/api/stations?limit=1000", "limit deve estar entre 1 e 500"),
    ("/api/stations?limit=0", "limit deve estar entre 1 e 500"),
    ("/api/stations?limit=abc", "limit deve ser um número inteiro"),
    ("/api/stations?offset=-1", "offset deve estar entre 0 e 10000000"),
    ("/api/stations?offset=10000001", "offset deve estar entre 0 e 10000000"),
    ("/api/stations?offset=1_0", "offset deve ser um número inteiro"),
    ("/api/stations?limit=1_0", "limit deve ser um número inteiro"),
    ("/api/stations?limit=%D9%A1%D9%A2", "limit deve ser um número inteiro"),  # dígitos árabe-índicos
    ("/api/stations?offset=" + "9" * 5000, "offset deve ser um número inteiro"),
    ("/api/stations?fonte=a%00b", "fonte contém caracteres inválidos"),
    ("/api/stations?uf=R%0AJ", "uf contém caracteres inválidos"),
    ("/api/observations?fonte=f&estacao=X%01&inicio=2026-01-01&fim=2026-01-02", "estacao contém caracteres inválidos"),
    ("/api/observations?fonte=f&estacao=X&inicio=0001-01-01T00:00:00%2B05:00&fim=2026-01-02",
     "inicio deve ser um instante ISO-8601 em UTC"),
    ("/api/observations?fonte=f&estacao=X&inicio=2026-01-01&fim=9999-12-31T23:59:59-05:00",
     "fim deve ser um instante ISO-8601 em UTC"),
    ("/api/stations?uf=", "uf não pode ser vazio"),
    ("/api/stations/nearest?lat=95&lon=-43", "lat deve estar entre -90 e 90"),
    ("/api/stations/nearest?lat=-22&lon=181", "lon deve estar entre -180 e 180"),
    ("/api/stations/nearest?lon=-43", "lat é obrigatório"),
    ("/api/stations/nearest?lat=-22", "lon é obrigatório"),
    ("/api/stations/nearest?lat=nan&lon=-43", "lat deve estar entre -90 e 90"),
    ("/api/stations/nearest?lat=-22&lon=-43&raio_km=201", "raio_km deve ser maior que 0 e até 200"),
    ("/api/stations/nearest?lat=-22&lon=-43&raio_km=0", "raio_km deve ser maior que 0 e até 200"),
    ("/api/stations/nearest?lat=-22&lon=-43&limit=51", "limit deve estar entre 1 e 50"),
    ("/api/observations?estacao=X&inicio=2026-01-01&fim=2026-01-02", "fonte é obrigatório"),
    ("/api/observations?fonte=f&inicio=2026-01-01&fim=2026-01-02", "estacao é obrigatório"),
    ("/api/observations?fonte=f&estacao=X&fim=2026-01-02", "inicio é obrigatório"),
    ("/api/observations?fonte=f&estacao=X&inicio=2026-01-01", "fim é obrigatório"),
    ("/api/observations?fonte=f&estacao=X&inicio=ontem&fim=2026-01-02", "inicio deve ser um instante ISO-8601 em UTC"),
    ("/api/observations?fonte=f&estacao=X&inicio=2026-01-02&fim=2026-01-01", "fim deve ser posterior a inicio"),
    ("/api/observations?fonte=f&estacao=X&inicio=2026-01-01&fim=2026-01-01", "fim deve ser posterior a inicio"),
    ("/api/observations?fonte=f&estacao=X&inicio=2026-01-01T00:00:00Z&fim=2026-02-10T00:00:00Z",
     "Intervalo máximo de 31 dias"),
    ("/api/observations/latest?lat=-22", "lat e lon devem ser informados juntos"),
    ("/api/observations/latest?raio_km=10", "raio_km exige lat e lon"),
    ("/api/observations/latest?lat=-22&lon=-43&raio_km=500", "raio_km deve ser maior que 0 e até 200"),
])
async def test_parametro_invalido_responde_400(url, msg):
    engine = EngineFalso()
    r = await get(url, engine)
    assert r.status_code == 400, r.text
    assert r.json() == {"error": msg}
    assert r.headers["x-correlation-id"]
    assert engine.con.sqls == []  # a validação vem antes de qualquer consulta


async def test_intervalo_de_31_dias_e_aceito():
    r = await get("/api/observations?fonte=f&estacao=X&inicio=2026-01-01T00:00:00Z&fim=2026-02-01T00:00:00Z",
                  EngineFalso(lambda sql, p: _Resultado(escalar=True if "EXISTS" in sql else None)))
    assert r.status_code == 200


# --- 404 e 503 ---------------------------------------------------------------------------------

async def test_estacao_inexistente_404_com_mensagem_propria():
    def roteiro(sql, params):
        if "EXISTS" in sql:
            return _Resultado(escalar=False)
        return _Resultado()
    r = await get("/api/observations?fonte=f&estacao=X&inicio=2026-01-01&fim=2026-01-02", EngineFalso(roteiro))
    assert r.status_code == 404
    assert r.json() == {"error": "Estação não encontrada"}


class _Cancelada(Exception):
    sqlstate = "57014"


async def test_consulta_lenta_vira_503_sem_detalhe():
    def roteiro(sql, params):
        if "FROM leitura.estacao" in sql:
            raise DBAPIError("SELECT ...", None, _Cancelada("canceling statement due to statement timeout"))
        return _Resultado()
    engine = EngineFalso(roteiro)
    r = await get("/api/stations", engine)
    assert r.status_code == 503
    assert r.json() == {"error": "Serviço indisponível"}
    assert "statement_timeout" not in r.text and "canceling" not in r.text
    assert engine.con.sqls[:2] == ["SET TRANSACTION READ ONLY", "SET LOCAL statement_timeout = '2s'"]


async def test_outro_erro_de_banco_continua_500():
    def roteiro(sql, params):
        if "FROM leitura.estacao" in sql:
            raise DBAPIError("SELECT ...", None, RuntimeError("relação inexistente"))
        return _Resultado()
    r = await get("/api/stations", EngineFalso(roteiro))
    assert r.status_code == 500
    assert r.json() == {"error": "Erro interno do servidor"}


# --- atualidade --------------------------------------------------------------------------------

async def test_projecao_parada_declara_o_instante_da_ultima_projecao():
    ultimo = datetime.now(timezone.utc) - timedelta(hours=1)

    def roteiro(sql, params):
        if "max(atualizado_em)" in sql:
            return _Resultado(escalar=ultimo)
        return _Resultado(escalar=0)
    r = await get("/api/stations", EngineFalso(roteiro))
    assert r.status_code == 200
    corpo = r.json()
    assert corpo["itens"] == [] and corpo["total"] == 0
    assert datetime.fromisoformat(corpo["atualizado_em"]) == ultimo.replace(microsecond=ultimo.microsecond)


async def test_atualizado_em_nulo_sem_saude_projetada():
    r = await get("/api/sources")
    assert r.status_code == 200
    assert r.json() == {"itens": [], "atualizado_em": None}


# --- OpenAPI opcional --------------------------------------------------------------------------

@pytest.mark.parametrize("url", ["/api/docs", "/api/openapi.json"])
async def test_docs_desligados_por_padrao(url, monkeypatch):
    monkeypatch.delenv("EXPLANT_API_DOCS", raising=False)
    r = await get(url)
    assert r.status_code == 404
    assert r.json() == {"error": "Rota não encontrada"}


@pytest.mark.parametrize("valor,ligado", [("true", True), ("TRUE", True), ("false", False), ("", False)])
async def test_docs_pela_variavel(valor, ligado, monkeypatch):
    monkeypatch.setenv("EXPLANT_API_DOCS", valor)
    r = await get("/api/openapi.json")
    assert (r.status_code == 200) is ligado
    if ligado:
        assert "/api/observations/latest" in r.json()["paths"]


async def test_docs_ligados_por_argumento():
    r = await get("/api/docs", api_docs=True)
    assert r.status_code == 200
