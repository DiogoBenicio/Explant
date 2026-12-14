"""Cenários da spec api-gateway com dependências falsas."""
import httpx
import pytest

from app import config
from app.main import criar_app
from app.dependencias import Dependencias


class _Con:
    def __init__(self, falha):
        self.falha = falha

    async def __aenter__(self):
        if self.falha:
            raise ConnectionError("banco fora: host interno")
        return self

    async def __aexit__(self, *a):
        return False

    async def execute(self, *a, **k):
        return None


class EngineFalso:
    def __init__(self, falha=False):
        self.falha = falha

    def connect(self):
        return _Con(self.falha)


class BrokerFalso:
    def __init__(self, ok=True):
        self.ok = ok

    async def ping(self, timeout):
        if not self.ok:
            raise ConnectionError("broker fora")
        return True


def cliente(app):
    return httpx.AsyncClient(transport=httpx.ASGITransport(app=app, raise_app_exceptions=False), base_url="http://t")


async def test_tudo_saudavel():
    app = criar_app(Dependencias(EngineFalso(), BrokerFalso()))
    async with cliente(app) as c:
        r = await c.get("/api/health")
    assert r.status_code == 200
    assert r.json() == {"status": "ok", "dependencias": {"broker": "ok", "database": "ok"}}
    assert r.headers["x-correlation-id"]


async def test_broker_fora():
    app = criar_app(Dependencias(EngineFalso(), BrokerFalso(ok=False)))
    async with cliente(app) as c:
        r = await c.get("/api/health")
    assert r.status_code == 503
    assert r.json()["dependencias"] == {"broker": "indisponivel", "database": "ok"}


async def test_banco_fora_nao_vaza_detalhe():
    app = criar_app(Dependencias(EngineFalso(falha=True), BrokerFalso()))
    async with cliente(app) as c:
        r = await c.get("/api/health")
    assert r.status_code == 503
    assert r.json()["dependencias"]["database"] == "indisponivel"
    assert "host interno" not in r.text


async def test_rota_inexistente():
    app = criar_app(Dependencias(EngineFalso(), BrokerFalso()))
    async with cliente(app) as c:
        r = await c.get("/api/nao-existe")
    assert r.status_code == 404
    assert r.json() == {"error": "Rota não encontrada"}


async def test_falha_inesperada():
    app = criar_app(Dependencias(EngineFalso(), BrokerFalso()))

    @app.get("/api/explode")
    async def explode():
        raise RuntimeError("SELECT * FROM segredo; traceback interno")

    async with cliente(app) as c:
        r = await c.get("/api/explode", headers={"X-Correlation-Id": "abc-123"})
    assert r.status_code == 500
    assert r.json() == {"error": "Erro interno do servidor"}
    assert r.headers["x-correlation-id"] == "abc-123"


async def test_correlation_id_invalido_e_substituido():
    app = criar_app(Dependencias(EngineFalso(), BrokerFalso()))
    async with cliente(app) as c:
        r = await c.get("/api/health", headers={"X-Correlation-Id": "x\"; DROP"})
    assert r.headers["x-correlation-id"] != 'x"; DROP'


async def test_eco_sse_so_com_flag():
    d = Dependencias(EngineFalso(), BrokerFalso())
    async with cliente(criar_app(d, teste_sse=False)) as c:
        assert (await c.get("/api/teste/eco/events")).status_code == 404
    app = criar_app(d, teste_sse=True)
    rotas = {r.path for r in app.routes}
    assert "/api/teste/eco/events" in rotas
