"""Fonte SIBH (change add-weather-source-sibh): catálogo, donos ignorados, lotes, nível e contrato estrito.
Fixtures reais (2026-12-16) reduzidas em tests/fixtures/sibh_*.json; o cenário do contrato quebrado com banco
pula sem TESTE_WEATHER_PG_DSN."""
import json
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

import httpx
import pytest
from sqlalchemy import text

from app.fontes.base import Contexto, ContratoQuebrado, ErroFonte, Fonte, Janela
from app.fontes.sibh import DEFINICAO, FonteSibh, donos_ignorados
from app.http import ClienteHttp
from app.normalizacao import normalizar
from app.registro import ConfigFonte
from tests.test_agendador import GravarFalso, Relogio, T0, _executor

FIX = Path(__file__).parent / "fixtures"
JANELA = Janela(datetime(2026, 12, 16, 8, 0, tzinfo=timezone.utc), datetime(2026, 12, 16, 14, 0, tzinfo=timezone.utc))
BASE = "https://sibh.test/api/v2"


def arq(nome: str) -> dict:
    return json.loads((FIX / nome).read_text())


class Origem:
    """SIBH falso: catálogo por station_type_id e medições filtradas pelos ids pedidos."""

    def __init__(self, env=None, medicoes=None, catalogos=None):
        self.catalogos = catalogos or {"2": arq("sibh_catalogo_pluvio.json"), "1": arq("sibh_catalogo_fluvio.json")}
        self.medicoes = medicoes if medicoes is not None else (
            arq("sibh_medicoes_pluvio.json")["measurements"] + arq("sibh_medicoes_fluvio.json")["measurements"])
        self.urls: list[str] = []
        self.ctx = Contexto(obter=self.obter, env=env or {}, fonte="sibh")

    def fonte(self) -> FonteSibh:
        return FonteSibh(self.ctx, BASE)

    async def obter(self, url, **kw) -> bytes:
        self.urls.append(url)
        partes = urlsplit(url)
        q = parse_qs(partes.query)
        if partes.path.endswith("/measurements/now"):
            return json.dumps(self.catalogos[q["station_type_id"][0]]).encode()
        ids = set(q["station_prefix_ids[]"])
        # medição sem o id (contrato quebrado) sempre volta, para a validação ver o defeito
        return json.dumps({"measurements": [m for m in self.medicoes if m.get("station_prefix_id", "") in ids
                                            or "station_prefix_id" not in m]}).encode()

    def lotes(self) -> list[list[str]]:
        return [parse_qs(urlsplit(u).query)["station_prefix_ids[]"] for u in self.urls if "/measurements?" in u]


def test_implementa_fonte_e_definicao():
    f = Origem().fonte()
    assert isinstance(f, Fonte) and f.id == "sibh" and f.requer_credencial is False
    assert (DEFINICAO.id, DEFINICAO.prefixo, DEFINICAO.cron_padrao) == ("sibh", "SIBH", "10 * * * *")


async def test_posto_de_dono_ignorado_nao_e_registrado_nem_coletado():
    o = Origem()
    f = o.fonte()
    codigos = {e.codigo for e in await f.estacoes()}
    assert codigos == {"71", "599", "602", "3", "70", "478", "821"}   # sem CEMADEN (183,184), INMET (82), ANA (228)
    leituras = await f.coletar(JANELA)
    assert {l.codigo_estacao for l in leituras} <= codigos
    assert {"183", "184", "228"}.isdisjoint({c for lote in o.lotes() for c in lote})


async def test_donos_ignorados_configuravel_sem_caixa_nem_acento():
    assert donos_ignorados(" sp águas ,Cemaden") == {"SP AGUAS", "CEMADEN"}
    assert donos_ignorados("") == frozenset()
    assert donos_ignorados(None) == {"CEMADEN", "ANA", "INMET"}
    o = Origem(env={"SIBH_SKIP_OWNERS": "sp aguas"})
    codigos = {e.codigo for e in await o.fonte().estacoes()}
    assert {"71", "599", "602", "70", "478", "821"}.isdisjoint(codigos)
    assert {"183", "184", "228", "3"} <= codigos


async def test_estacoes_do_catalogo_real():
    est = {e.codigo: e for e in await Origem().fonte().estacoes()}
    assert est["71"].tipo == "pluviometrica" and est["71"].uf == "SP" and est["71"].municipio == "Juquitiba"
    assert est["71"].metadados["dono"] == "SP ÁGUAS" and est["71"].metadados["passo_min"] == 10
    assert est["821"].tipo == "hidrologica" and est["821"].lat is not None and est["821"].lon is not None


async def test_catalogo_pede_os_dois_tipos_e_a_serie_usa_a_janela():
    o = Origem()
    await o.fonte().coletar(JANELA)
    now = [parse_qs(urlsplit(u).query) for u in o.urls if "/measurements/now" in u]
    assert sorted(q["station_type_id"][0] for q in now) == ["1", "2"]
    assert all(q["hours"] == ["24"] and q["show_all"] == ["true"] and q["public"] == ["true"] for q in now)
    serie = parse_qs(urlsplit(next(u for u in o.urls if "/measurements?" in u)).query)
    assert (serie["start_date"], serie["end_date"]) == (["2026-12-16T08:00"], ["2026-12-16T14:00"])


async def test_chuva_de_10_min_em_utc_e_nivel_em_cm_da_fixture_real():
    leituras = await Origem().fonte().coletar(JANELA)
    assert all(l.instante.tzinfo is not None and l.instante.utcoffset() == timedelta(0) for l in leituras)
    chuva = [l for l in leituras if l.codigo_estacao == "71"]
    assert chuva and all(set(l.valores) == {"chuva_mm"} and not l.acumulado_60min for l in chuva)
    assert max(l.instante for l in chuva) == datetime(2026, 12, 16, 13, 40, tzinfo=timezone.utc)   # "13:40" da origem
    nivel = [l for l in leituras if l.codigo_estacao == "821"]
    assert nivel and all(set(l.valores) == {"nivel_cm"} for l in nivel)
    assert 100 < nivel[0].valores["nivel_cm"] < 1000   # cm (~2,4 m em Lorena), sem conversão


def _posto(i: int, dono="DAEE", tipo="2") -> dict:
    return {"station_prefix_id": str(i), "station_name": f"Posto {i}", "station_type_id": tipo, "station_owner": dono,
            "latitude": "-23.5", "longitude": "-46.6", "city": "São Paulo", "measurement_gap": 10}


def _med(i: int, fim: datetime, valor, gap=10, tipo="2") -> dict:
    return {"station_prefix_id": str(i), "station_type_id": tipo, "measurement_gap": gap,
            "date": fim.strftime("%Y/%m/%d %H:%M"), "value": valor}


async def test_posto_proprio_seis_leituras_de_10_min_viram_6_mm_na_hora():
    fins = [datetime(2026, 12, 16, 12, 10, tzinfo=timezone.utc) + timedelta(minutes=10 * k) for k in range(6)]
    o = Origem(catalogos={"2": {"measurements": [_posto(900)]}, "1": {"measurements": [_posto(901, tipo="1")]}},
               medicoes=[_med(900, f, 1) for f in fins])
    leituras = await o.fonte().coletar(JANELA)
    [obs] = normalizar(leituras, datetime(2026, 12, 16, 14, 0, tzinfo=timezone.utc))
    assert (obs.codigo_estacao, obs.hora_utc, obs.valores["chuva_mm"]) == ("900", fins[0].replace(minute=0), 6.0)


async def test_valor_nulo_e_chuva_de_passo_maior_que_1h_sao_ignorados():
    fim = datetime(2026, 12, 16, 13, 0, tzinfo=timezone.utc)
    o = Origem(catalogos={"2": {"measurements": [_posto(900), _posto(902)]}, "1": {"measurements": [_posto(901, tipo="1")]}},
               medicoes=[_med(900, fim, None), _med(902, fim, 30, gap=1440), _med(901, fim, 150.5, gap=1440, tipo="1")])
    leituras = await o.fonte().coletar(JANELA)
    assert [(l.codigo_estacao, l.valores) for l in leituras] == [("901", {"nivel_cm": 150.5})]


async def test_lote_com_erro_nao_impede_os_demais_e_degrada():
    fim = datetime(2026, 12, 16, 13, 0, tzinfo=timezone.utc)
    postos = [_posto(i) for i in range(1, 121)]   # 120 postos = 12 lotes de 10
    o = Origem(catalogos={"2": {"measurements": postos}, "1": {"measurements": [_posto(999, tipo="1")]}},
               medicoes=[_med(i, fim, 1) for i in range(1, 121)] + [_med(999, fim, 100, tipo="1")])
    original = o.obter
    chamadas = {"n": 0}

    async def obter(url, **kw):
        if "/measurements?" in url:
            chamadas["n"] += 1
            if chamadas["n"] == 3:
                raise ErroFonte("sibh.test respondeu HTTP 500")
        return await original(url, **kw)

    o.ctx.obter = obter
    leituras = await o.fonte().coletar(JANELA)
    assert chamadas["n"] == 13                 # 121 postos: 12 lotes de 10 e 1 de 1
    assert len(leituras) == 121 - 10
    assert o.ctx.degradado.startswith("1 de 13 itens com falha")


@pytest.mark.parametrize("cat", [b"", b"nao e json", b"[]", b"{}", b'{"measurements": {}}', b'{"measurements": []}',
                                 b'{"measurements": [{"station_prefix_id": "1"}]}'])
async def test_catalogo_fora_do_contrato(cat):
    async def obter(url, **kw):
        return cat
    with pytest.raises(ContratoQuebrado):
        await FonteSibh(Contexto(obter=obter), BASE).estacoes()
    with pytest.raises(ContratoQuebrado):
        await FonteSibh(Contexto(obter=obter), BASE).coletar(JANELA)


def _sem_campo(medicoes: list[dict], campo: str) -> list[dict]:
    return [{k: v for k, v in m.items() if k != campo} for m in medicoes]


@pytest.mark.parametrize("mutar", [
    lambda ms: _sem_campo(ms, "value"),                              # campo renomeado pela origem
    lambda ms: [{**m, "value": "1.5"} for m in ms],                  # tipo errado
    lambda ms: [{**m, "date": "2026-12-16T13:40:00Z"} for m in ms],  # formato de data diferente
    lambda ms: _sem_campo(ms, "station_prefix_id"),
])
async def test_serie_fora_do_contrato_falha_a_coleta_inteira(mutar):
    base = arq("sibh_medicoes_pluvio.json")["measurements"]
    o = Origem(medicoes=mutar(base))
    with pytest.raises(ContratoQuebrado) as e:
        await o.fonte().coletar(JANELA)
    assert "SIBH" in str(e.value) and "2026/12/16" not in str(e.value)   # sem eco do conteúdo da resposta


async def test_campos_extras_da_origem_sao_aceitos():
    o = Origem(medicoes=[{**m, "campo_novo": 1} for m in arq("sibh_medicoes_pluvio.json")["measurements"]])
    assert await o.fonte().coletar(JANELA)


@pytest.mark.integracao
async def test_campo_renomeado_pela_origem_nada_gravado_e_execucao_com_erro(sm):
    medicoes = _sem_campo(arq("sibh_medicoes_pluvio.json")["measurements"], "value")

    async def handler(req: httpx.Request) -> httpx.Response:
        if req.url.path.endswith("/measurements/now"):
            corpo = arq("sibh_catalogo_fluvio.json" if req.url.params["station_type_id"] == "1" else "sibh_catalogo_pluvio.json")
        else:
            corpo = {"measurements": medicoes}
        return httpx.Response(200, json=corpo)

    async def sem_espera(_):
        return None

    cfg = ConfigFonte(id="sibh", nome="SIBH", habilitada=True, cron="10 * * * *", rate_por_s=100.0,
                      requer_credencial=False, credencial_presente=True,
                      construir=lambda ctx: FonteSibh(ctx, BASE))
    cliente = ClienteHttp("sibh", 100.0, dormir=sem_espera, tentativas=1, transport=httpx.MockTransport(handler))
    async with cliente:
        status = await _executor(sm, Relogio()).executar(cfg, cliente)
    assert status == "falha"
    async with sm() as s:
        linha = (await s.execute(text("SELECT status, erro FROM clima.coleta_execucao"))).one()
        obs = (await s.execute(text("SELECT count(*) FROM clima.observacao"))).scalar_one()
        est = (await s.execute(text("SELECT count(*) FROM clima.estacao"))).scalar_one()
        saude = (await s.execute(text("SELECT status FROM clima.fonte_estado WHERE fonte = 'sibh'"))).scalar_one()
    assert linha.status == "erro" and "ContratoQuebrado" in linha.erro
    assert (obs, est) == (0, 0) and saude == "falha"


async def test_cota_absoluta_descartada_com_um_unico_log():
    from structlog.testing import capture_logs
    fim = datetime(2026, 12, 16, 13, 0, tzinfo=timezone.utc)
    o = Origem(catalogos={"2": {"measurements": [_posto(900)]},
                          "1": {"measurements": [_posto(901, tipo="1"), _posto(902, tipo="1")]}},
               medicoes=[_med(901, fim, 83883.6, tipo="1"), _med(901, fim - timedelta(minutes=10), 83880.0, tipo="1"),
                         _med(902, fim, -29.9, tipo="1"), _med(902, fim - timedelta(minutes=10), 5001, tipo="1"),
                         _med(902, fim - timedelta(minutes=20), 5000, tipo="1")])
    with capture_logs() as logs:
        leituras = await o.fonte().coletar(JANELA)
    assert [(l.codigo_estacao, l.valores["nivel_cm"]) for l in leituras] == [("902", -29.9), ("902", 5000)]
    [aviso] = [e for e in logs if e["event"] == "sibh_nivel_fora_da_faixa"]
    assert (aviso["leituras"], aviso["postos"], aviso["amostra"]) == (3, 2, {"901": 83883.6, "902": 5001})
    assert "http" not in json.dumps(aviso, default=str)
