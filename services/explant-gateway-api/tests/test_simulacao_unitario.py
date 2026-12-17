"""Cenários da spec api-gateway (pedido e estado de simulação) sem banco nem broker."""
import uuid
from datetime import date, datetime, timedelta, timezone

import httpx
import pytest

from app import simulacao
from app.dependencias import Dependencias
from app.main import criar_app
from app.simulacao import validar_pedido

HOJE = date(2026, 6, 10)
OK = {"regiao": 60, "dt_i": "2024-10-15", "dt_f": "2025-03-15"}


def pedido(**mudancas):
    corpo = {**OK, **mudancas}
    return {k: v for k, v in corpo.items() if v is not ...}


def erro_de(corpo):
    p, e = validar_pedido(corpo, HOJE)
    assert p is None
    return e


# --- função pura: mesmas regras e mensagens do lambda_handler ----------------------------------

def test_pedido_valido_aplica_padroes_e_normaliza_agua():
    p, e = validar_pedido(OK, HOJE)
    assert e is None
    assert (p["daily"], p["agua"], p["crop"]) == (True, "FC", "Maize")
    assert p["dt_i"] == date(2024, 10, 15)


@pytest.mark.parametrize("agua,esperado", [("WP", "WP"), ("50", "50"), (50, "50"), (12.5, "12.5"), (0, "0")])
def test_agua_normalizada(agua, esperado):
    p, _ = validar_pedido(pedido(agua=agua), HOJE)
    assert p["agua"] == esperado


def test_regiao_obrigatoria():
    e = erro_de(pedido(regiao=...))
    assert e["error"] == 'Parâmetro "regiao" é obrigatório' and e["regioes_validas"]


def test_regiao_fora_do_catalogo():
    e = erro_de(pedido(regiao=99))
    assert "Região 99 não existe" in e["error"] and 60 in e["regioes_validas"]


@pytest.mark.parametrize("v", [True, False, "60", 60.0, 1.9, [60]])
def test_regiao_que_nao_e_inteiro(v):
    e = erro_de(pedido(regiao=v))
    assert "regioes_validas" in e and "invalid literal" not in e["error"]


@pytest.mark.parametrize("campo", ["dt_i", "dt_f"])
def test_datas_obrigatorias(campo):
    assert erro_de(pedido(**{campo: ...})) == {
        "error": 'Parâmetros "dt_i" e "dt_f" são obrigatórios', "formato": "YYYY-MM-DD"}


def test_datas_devem_ser_texto():
    assert erro_de(pedido(dt_i=20241015))["error"] == 'Parâmetros "dt_i" e "dt_f" devem ser texto'


@pytest.mark.parametrize("v", ["15/10/2024", "2024-13-01", "abc"])
def test_formato_de_data_invalido(v):
    assert erro_de(pedido(dt_i=v)) == {"error": "Formato de data inválido. Use YYYY-MM-DD"}


@pytest.mark.parametrize("dt_f", ["2024-10-15", "2024-10-01"])
def test_dt_f_deve_ser_posterior(dt_f):
    assert erro_de(pedido(dt_f=dt_f)) == {"error": '"dt_f" deve ser posterior a "dt_i"'}


def test_daily_booleano():
    assert erro_de(pedido(daily="true")) == {"error": '"daily" deve ser booleano (true ou false)'}


def test_cultura_fora_da_lista():
    e = erro_de(pedido(crop="Banana"))
    assert e["error"] == "Cultura não suportada" and "Maize" in e["culturas_validas"]
    assert erro_de(pedido(crop=3))["error"] == "Cultura não suportada"


@pytest.mark.parametrize("agua", ["XX", True, 101, -1, "nan", None, [1]])
def test_agua_invalida(agua):
    e = erro_de(pedido(agua=agua))
    assert e["error"] == 'Valor de "agua" inválido' and "formato" in e


@pytest.mark.parametrize("corpo", [[], "x", 3, None])
def test_corpo_que_nao_e_objeto(corpo):
    assert erro_de(corpo) == {"error": "JSON inválido"}


# --- limites do contrato de clima (D4) ---------------------------------------------------------

def test_fim_do_periodo_nao_fechado():
    e = erro_de(pedido(dt_i="2026-05-01", dt_f=HOJE.isoformat()))
    assert "anterior a hoje" in e["error"]
    p, _ = validar_pedido(pedido(dt_i="2026-05-01", dt_f="2026-06-09"), HOJE)
    assert p is not None


def test_inicio_antes_de_1981():
    assert "1981-01-01" in erro_de(pedido(dt_i="1980-12-31"))["error"]


def test_periodo_longo_demais():
    i = date(2024, 1, 1)
    assert validar_pedido(pedido(dt_i=i.isoformat(), dt_f=(i + timedelta(days=399)).isoformat()), HOJE)[1] is None
    e = erro_de(pedido(dt_i=i.isoformat(), dt_f=(i + timedelta(days=400)).isoformat()))  # 401 dias
    assert "400 dias" in e["error"]


# --- rotas ---------------------------------------------------------------------------------------

class _Resultado:
    def __init__(self, linha=None):
        self.linha = linha

    def fetchone(self):
        return self.linha

    def scalar(self):
        return self.linha


class _Linha:
    def __init__(self, **kw):
        self.__dict__.update(kw)


class _Con:
    def __init__(self, engine):
        self.engine = engine

    async def __aenter__(self):
        return self

    async def __aexit__(self, *a):
        return False

    async def execute(self, stmt, params=None):
        sql = str(stmt)
        self.engine.sqls.append((sql, params))
        if "count(*)" in sql:
            return _Resultado(self.engine.em_andamento)
        if "FROM leitura.simulacao" in sql:
            return _Resultado(self.engine.projecao)
        if "FROM gateway.simulacao_pedido" in sql:
            return _Resultado(self.engine.recibo)
        return _Resultado()


class EngineFalso:
    def __init__(self, projecao=None, recibo=None, em_andamento=0):
        self.projecao, self.recibo, self.sqls = projecao, recibo, []
        self.em_andamento = em_andamento

    def begin(self):
        return _Con(self)

    def connect(self):
        return _Con(self)


class _Broker:
    async def ping(self, timeout):
        return True


def app_com(engine):
    return criar_app(Dependencias(engine, _Broker()))


def cliente(app):
    return httpx.AsyncClient(transport=httpx.ASGITransport(app=app, raise_app_exceptions=False), base_url="http://t")


@pytest.fixture
def outbox(monkeypatch):
    gravadas = []

    async def falsa(con, envelope, exchange, rk, schema="public"):
        gravadas.append((envelope, exchange, rk, schema))

    monkeypatch.setattr(simulacao, "gravar_na_outbox", falsa)
    monkeypatch.setattr(simulacao, "hoje_brasilia", lambda: HOJE)
    return gravadas


async def test_pedido_aceito(outbox):
    eng = EngineFalso()
    async with cliente(app_com(eng)) as c:
        r = await c.post("/api/simulations", json={"regiao": 60, "dt_i": "2024-10-15", "dt_f": "2025-03-15"})
    assert r.status_code == 202
    corpo = r.json()
    assert corpo["status"] == "recebida" and corpo["eventos"] == f"/api/simulations/{corpo['id']}/events"
    uuid.UUID(corpo["id"])
    assert any("INSERT INTO gateway.simulacao_pedido" in s for s, _ in eng.sqls)
    (env, exchange, rk, schema), = outbox
    assert (exchange, rk, schema, env.type) == ("explant.commands", "simulation.run", "gateway", "simulation.run")
    assert env.payload["simulacao_id"] == corpo["id"] and env.payload["agua"] == "FC"


async def test_pedido_invalido_nao_publica_nem_grava(outbox):
    eng = EngineFalso()
    async with cliente(app_com(eng)) as c:
        r = await c.post("/api/simulations", json={**OK, "regiao": 99})
        r2 = await c.post("/api/simulations", json={**OK, "regiao": True})
        r3 = await c.post("/api/simulations", content=b"{nao json")
        r4 = await c.post("/api/simulations", json=[1])
    assert r.status_code == 400 and "Região 99 não existe" in r.json()["error"] and "regioes_validas" in r.json()
    assert r2.status_code == 400 and "regioes_validas" in r2.json()
    assert r3.status_code == r4.status_code == 400
    assert r3.json() == r4.json() == {"error": "JSON inválido"}
    assert outbox == [] and eng.sqls == []


async def test_periodo_invalido_via_http(outbox):
    async with cliente(app_com(EngineFalso())) as c:
        r = await c.post("/api/simulations", json={**OK, "dt_f": HOJE.isoformat()})
    assert r.status_code == 400 and "anterior a hoje" in r.json()["error"] and outbox == []


async def test_simulacao_concluida():
    sid = str(uuid.uuid4())
    t = [{"seq": 1, "status": "recebida", "instante": "2026-06-10T10:00:00+00:00"}]
    eng = EngineFalso(projecao=_Linha(status="concluida", seq=4, transicoes=t,
                                       resultado={"crescimento": [{"d": 1}], "solo": {}}, erro=None))
    async with cliente(app_com(eng)) as c:
        r = await c.get(f"/api/simulations/{sid}")
    assert r.status_code == 200
    j = r.json()
    assert j["status"] == "concluida" and "crescimento" in j["resultado"] and j["transicoes"] == t


async def test_consulta_logo_apos_o_202():
    sid = str(uuid.uuid4())
    eng = EngineFalso(recibo=_Linha(criado_em=datetime.now(timezone.utc), vigente=True, restante_s=100.0))
    async with cliente(app_com(eng)) as c:
        r = await c.get(f"/api/simulations/{sid}")
    assert r.status_code == 200 and r.json()["status"] == "recebida"


async def test_pedido_sem_resposta_do_servico(monkeypatch):
    monkeypatch.setenv("SIMULATION_SAGA_TIMEOUT_S", "180")
    sid = str(uuid.uuid4())
    eng = EngineFalso(recibo=_Linha(criado_em=datetime.now(timezone.utc) - timedelta(seconds=300), vigente=False, restante_s=-90.0))
    async with cliente(app_com(eng)) as c:
        r = await c.get(f"/api/simulations/{sid}")
    j = r.json()
    assert r.status_code == 200 and j["status"] == "falhou" and j["erro"]["motivo"] == "tempo_esgotado"
    (_, params), = [x for x in eng.sqls if "simulacao_pedido" in x[0]]
    assert params["s"] == 210  # SIMULATION_SAGA_TIMEOUT_S + 30 s


@pytest.mark.parametrize("sid", [str(uuid.uuid4()), "nao-e-uuid"])
async def test_simulacao_desconhecida(sid):
    async with cliente(app_com(EngineFalso())) as c:
        r = await c.get(f"/api/simulations/{sid}")
    assert r.status_code == 404 and r.json() == {"error": "Simulação não encontrada"}


# --- limite de simulações em andamento por IP (2.4) -------------------------------------------

async def test_simulacoes_demais_em_andamento_429_sem_gravar_nem_publicar(outbox):
    eng = EngineFalso(em_andamento=3)
    async with cliente(app_com(eng)) as c:
        r = await c.post("/api/simulations", json=OK, headers={"X-Real-IP": "203.0.113.9"})
    assert r.status_code == 429 and r.json() == {"error": "Muitas simulações em andamento"}
    assert outbox == [] and not any("INSERT" in s for s, _ in eng.sqls)


async def test_vaga_liberada_aceita_com_202_e_guarda_so_o_hash(outbox):
    eng = EngineFalso(em_andamento=2)  # uma das 3 terminou ou venceu
    async with cliente(app_com(eng)) as c:
        r = await c.post("/api/simulations", json=OK, headers={"X-Real-IP": "203.0.113.9"})
    assert r.status_code == 202
    (_, p), = [x for x in eng.sqls if "INSERT INTO gateway.simulacao_pedido" in x[0]]
    assert p["h"] == simulacao.hash_ip("203.0.113.9") and "203.0.113.9" not in str(eng.sqls)
    assert len(p["h"]) == 64


async def test_limite_configuravel_e_sem_cabecalho_usa_o_cliente(outbox, monkeypatch):
    monkeypatch.setenv("SIMULATION_MAX_EM_ANDAMENTO_POR_IP", "1")
    eng = EngineFalso(em_andamento=1)
    async with cliente(app_com(eng)) as c:
        r = await c.post("/api/simulations", json=OK)  # sem X-Real-IP: request.client.host
    assert r.status_code == 429
    (_, p), = [x for x in eng.sqls if "count(*)" in x[0]]
    assert p["h"] != "None" and len(p["h"]) == 64


def test_hash_do_ip_e_estavel_no_processo_e_distinto_entre_ips():
    assert simulacao.hash_ip("1.1.1.1") == simulacao.hash_ip("1.1.1.1") != simulacao.hash_ip("1.1.1.2")
