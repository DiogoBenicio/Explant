"""Fonte INMET (change add-weather-source-inmet, 2.1): conversão de unidades, hora, valores ausentes, erro por
estação, rodízio por orçamento e token fora dos registros. Formato da API: ver "Suposições" em tasks.md (1.1)."""
import asyncio
import json
from datetime import datetime, timezone
from pathlib import Path

import httpx
import pytest
from sqlalchemy import text
from structlog.testing import capture_logs

from app.agendador import Executor, _ObterExecucao
from app.fontes.base import Contexto, ContratoQuebrado, ErroAutenticacao, ErroFonte, Fonte, Janela
from app.fontes.inmet import DEFINICAO, URL_CATALOGO, FonteInmet
from app.http import ClienteHttp
from app.normalizacao import normalizar
from app.persistencia import gravar_coleta
from app.registro import carregar_registro

FIX = Path(__file__).parent / "fixtures"
TOKEN = "SEGREDO-INMET-9f8e7d"
JANELA = Janela(datetime(2026, 12, 14, 10, tzinfo=timezone.utc), datetime(2026, 12, 14, 16, tzinfo=timezone.utc))
CATALOGO = (FIX / "inmet_catalogo.json").read_bytes()
DADOS_A001 = (FIX / "inmet_dados_A001.json").read_bytes()
T0 = datetime(2026, 12, 14, 16, 0, tzinfo=timezone.utc)


def _servidor(dados: dict[str, tuple[int, bytes]], vistos: list | None = None):
    """Transporte falso: catálogo em /estacoes/T e dados em /token/estacao/<ini>/<fim>/<código>/<token>."""
    def handler(req: httpx.Request) -> httpx.Response:
        if vistos is not None:
            vistos.append(str(req.url))
        if req.url.path == "/estacoes/T":
            return httpx.Response(200, content=CATALOGO)
        partes = req.url.path.split("/")
        assert partes[1:3] == ["token", "estacao"], req.url.path
        status, corpo = dados.get(partes[5], (200, b"[]"))
        return httpx.Response(status, content=corpo)
    return httpx.MockTransport(handler)


def _cliente(transporte) -> ClienteHttp:
    async def sem_espera(_):
        return None
    return ClienteHttp("inmet", 1000.0, dormir=sem_espera, tentativas=1, transport=transporte)


def _ctx(transporte, **kw) -> Contexto:
    return Contexto(obter=_ObterExecucao(_cliente(transporte)), env={"INMET_TOKEN": TOKEN}, fonte="inmet", **kw)


def test_implementa_fonte_e_definicao():
    f = FonteInmet(_ctx(_servidor({})))
    assert isinstance(f, Fonte) and (f.id, f.requer_credencial) == ("inmet", True)
    assert (DEFINICAO.id, DEFINICAO.prefixo, DEFINICAO.credenciais) == ("inmet", "INMET", ("INMET_TOKEN",))
    cfg = {c.id: c for c in carregar_registro({})}["inmet"]
    assert cfg.requer_credencial and not cfg.credencial_presente and cfg.cron == "15 * * * *"
    assert {c.id: c for c in carregar_registro({"INMET_TOKEN": "x", "INMET_ORCAMENTO_S": "540"})}["inmet"].orcamento_s == 540


def test_sem_token_nao_constroi():
    with pytest.raises(ValueError, match="INMET_TOKEN"):
        FonteInmet(Contexto(obter=None, env={}))


async def test_catalogo():
    est = {e.codigo: e for e in await FonteInmet(_ctx(_servidor({}))).estacoes()}
    assert sorted(est) == ["A001", "A002", "A003"]            # duplicada e sem código descartadas
    a = est["A001"]
    assert (a.nome, a.uf, a.tipo, a.lat, a.lon) == ("BRASILIA", "DF", "meteorologica", -15.78944444, -47.92583332)
    assert a.metadados == {"altitude_m": 1160.96}
    assert (est["A003"].lat, est["A003"].lon, est["A003"].metadados) == (None, None, {})


async def test_hora_completa_do_inmet():
    ctx = _ctx(_servidor({"A001": (200, DADOS_A001)}))
    leituras = [l for l in await FonteInmet(ctx).coletar(JANELA) if l.codigo_estacao == "A001"]
    meio_dia = next(l for l in leituras if l.instante.hour == 12)
    assert meio_dia.instante == datetime(2026, 12, 14, 12, tzinfo=timezone.utc)   # bruto: o núcleo aplica floor(t - 1 s)
    obs = {o.hora_utc: o for o in normalizar(leituras, T0)}
    o = obs[datetime(2026, 12, 14, 11, tzinfo=timezone.utc)]                   # 12:00 UTC fecha a hora 11:00
    assert o.valores["radiacao_mj_m2"] == 1.8
    assert (o.valores["chuva_mm"], o.valores["temperatura_c"], o.valores["umidade_pct"], o.valores["pressao_hpa"],
            o.valores["vento_ms"], o.valores["vento_dir_graus"]) == (0.4, 22.6, 75.0, 887.2, 1.8, 312.0)
    assert o.qualidade == "ok" and o.completa


async def test_valor_ausente_do_inmet():
    ctx = _ctx(_servidor({"A001": (200, DADOS_A001)}))
    leituras = [l for l in await FonteInmet(ctx).coletar(JANELA) if l.codigo_estacao == "A001"]
    noite = next(l for l in leituras if l.instante.hour == 3)
    assert noite.valores["temperatura_c"] is None and noite.valores["vento_ms"] is None
    assert noite.valores["umidade_pct"] is None                  # 9999 não chega nem ao núcleo
    assert noite.valores["radiacao_mj_m2"] == 0.0                # negativa vira 0
    assert set(noite.valores) == set(leituras[0].valores) == {                # chaves sempre iguais (chave de dedupe)
        "chuva_mm", "temperatura_c", "umidade_pct", "pressao_hpa", "vento_ms", "vento_dir_graus", "radiacao_mj_m2"}
    o = next(o for o in normalizar([noite], T0) if o.hora_utc.hour == 2)
    assert o.valores["umidade_pct"] is None and o.valores["pressao_hpa"] == 885.6 and o.qualidade == "ok"


async def test_medicao_invalida_e_descartada_e_logada():
    ctx = _ctx(_servidor({"A001": (200, DADOS_A001)}))
    with capture_logs() as logs:
        leituras = [l for l in await FonteInmet(ctx).coletar(JANELA) if l.codigo_estacao == "A001"]
    assert len(leituras) == 2                                     # a de HR_MEDICAO "xx" saiu
    [aviso] = [e for e in logs if e["event"] == "inmet_medicao_invalida"]
    assert (aviso["estacao"], aviso["descartadas"]) == ("A001", 1)


async def test_requisicoes_urls_e_sem_cache_dos_dados():
    vistos: list[str] = []
    ctx = _ctx(_servidor({}, vistos))
    await FonteInmet(ctx).coletar(JANELA)
    assert vistos[0].endswith("/estacoes/T") and URL_CATALOGO.endswith("/estacoes/T")
    assert vistos[1:] == [f"https://apitempo.inmet.gov.br/token/estacao/2026-12-14/2026-12-14/{c}/{TOKEN}"
                          for c in ("A001", "A002", "A003")]
    assert ctx.obter.requisicoes == 4                              # catálogo 1x (estacoes + coletar) + 3 estações


async def test_estacao_do_inmet_com_erro():
    ctx = _ctx(_servidor({"A001": (200, DADOS_A001), "A002": (404, b"nao existe"), "A003": (200, b"[]")}))
    with capture_logs() as logs:
        leituras = await FonteInmet(ctx).coletar(JANELA)
    assert {l.codigo_estacao for l in leituras} == {"A001"}
    assert ctx.degradado is not None and ctx.degradado.startswith("1 de 3 itens com falha")
    assert "apitempo.inmet.gov.br" in ctx.degradado and "404" in ctx.degradado
    assert TOKEN not in ctx.degradado and TOKEN not in json.dumps(logs, default=str)
    assert ctx.cursor == {"ultima": "A003"}                       # a com erro também foi tentada


async def test_autenticacao_recusada_propaga_sem_o_token():
    ctx = _ctx(_servidor({"A001": (401, b"")}))
    with capture_logs() as logs, pytest.raises(ErroAutenticacao) as e:
        await FonteInmet(ctx).coletar(JANELA)
    assert TOKEN not in str(e.value) and "apitempo.inmet.gov.br" in str(e.value)
    assert TOKEN not in json.dumps(logs, default=str)
    assert ctx.cursor == {}                                        # a recusada não conta como tentada


@pytest.mark.parametrize("corpo", [b"<html>erro</html>", b'{"message": "token invalido"}', b""])
async def test_corpo_ruim_de_uma_estacao_pula_e_degrada_sem_repetir_o_corpo(corpo):
    ctx = _ctx(_servidor({"A001": (200, DADOS_A001), "A002": (200, corpo), "A003": (200, b"[]")}))
    with capture_logs() as logs:
        leituras = await FonteInmet(ctx).coletar(JANELA)
    assert {l.codigo_estacao for l in leituras} == {"A001"}
    assert ctx.degradado is not None and ctx.degradado.startswith("1 de 3 itens com falha")
    assert "token invalido" not in ctx.degradado and TOKEN not in ctx.degradado
    assert "token invalido" not in json.dumps(logs, default=str) and TOKEN not in json.dumps(logs, default=str)
    assert ctx.cursor == {"ultima": "A003"}


async def test_corpo_ruim_em_todas_as_estacoes_e_erro_da_execucao_e_avanca_o_cursor():
    ctx = _ctx(_servidor({"A001": (200, b'{"message": "x"}'), "A002": (200, b""), "A003": (200, b"<html>")}))
    with pytest.raises(ErroFonte) as e:
        await FonteInmet(ctx).coletar(JANELA)
    assert not isinstance(e.value, ContratoQuebrado)
    assert ctx.cursor == {"ultima": "A003"}


async def test_catalogo_inesperado_e_contrato_quebrado():
    def handler(req):
        return httpx.Response(200, content=b"[]")
    with pytest.raises(ContratoQuebrado, match="sem estações"):
        await FonteInmet(_ctx(httpx.MockTransport(handler))).estacoes()


async def test_rodizio_recomeca_depois_da_ultima_concluida():
    vistos: list[str] = []
    ctx = _ctx(_servidor({}, vistos), cursor={"ultima": "A002"})
    await FonteInmet(ctx).coletar(JANELA)
    assert [u.split("/")[-2] for u in vistos[1:]] == ["A003", "A001", "A002"]
    assert ctx.cursor == {"ultima": "A002"}


async def test_cursor_desconhecido_recomeca_do_inicio():
    vistos: list[str] = []
    await FonteInmet(_ctx(_servidor({}, vistos), cursor={"ultima": "ZZZ"})).coletar(JANELA)
    assert [u.split("/")[-2] for u in vistos[1:]] == ["A001", "A002", "A003"]


async def test_orcamento_esgotado_guarda_onde_parou_e_nao_degrada():
    def handler(req: httpx.Request) -> httpx.Response:
        return httpx.Response(200, content=CATALOGO if req.url.path == "/estacoes/T" else b"[]")

    class Lento:
        """obter que gasta 0,1 s por estação: com prazo de 0,15 s a segunda é cortada."""
        def __init__(self, base):
            self.base = base

        async def __call__(self, url, **kw):
            if "/token/" in url:
                await asyncio.sleep(0.1)
            return await self.base(url, **kw)

    loop = asyncio.get_running_loop()
    ctx = Contexto(obter=Lento(_ObterExecucao(_cliente(httpx.MockTransport(handler)))), env={"INMET_TOKEN": TOKEN},
                   fonte="inmet", prazo=loop.time() + 0.15)
    assert await FonteInmet(ctx).coletar(JANELA) == []
    assert ctx.cursor == {"ultima": "A001"} and ctx.degradado is None


# ---- Execução completa (banco): token fora dos registros ------------------------------------------------------

def _cfg_inmet():
    return {c.id: c for c in carregar_registro({"INMET_TOKEN": TOKEN, "INMET_ORCAMENTO_S": "540"})}["inmet"]


async def _tudo_do_banco(sm) -> tuple[str, list[str]]:
    async with sm() as s:
        erro = (await s.execute(text("SELECT coalesce(string_agg(erro, ' '), '') FROM clima.coleta_execucao"))).scalar_one()
        envelopes = (await s.execute(text("SELECT envelope::text FROM clima.outbox"))).scalars().all()
    return erro, list(envelopes)


@pytest.mark.integracao
async def test_token_recusado_nao_aparece_em_log_evento_nem_execucao(sm, caplog):
    executor = Executor(sm, gravar=gravar_coleta, agora=lambda: T0, cb_limite=5, cb_pausa_min=15, janela_horas=6)
    with capture_logs() as logs, caplog.at_level("DEBUG"):
        status = await executor.executar(_cfg_inmet(), _cliente(httpx.MockTransport(lambda r: httpx.Response(401))))
    assert status == "falha"
    erro, envelopes = await _tudo_do_banco(sm)
    assert "ErroAutenticacao" in erro and "apitempo.inmet.gov.br" in erro
    assert TOKEN not in erro and not any(TOKEN in e for e in envelopes)
    assert TOKEN not in json.dumps(logs, default=str) and TOKEN not in caplog.text
    async with sm() as s:
        saude = (await s.execute(text("SELECT envelope->'payload'->>'status' FROM clima.outbox "
                                      "WHERE routing_key = 'weather.source.health'"))).scalar_one()
    assert saude == "falha"


@pytest.mark.integracao
async def test_coleta_completa_degradada_grava_e_nao_vaza_o_token(sm, caplog):
    transporte = _servidor({"A001": (200, DADOS_A001), "A002": (404, b"x")})
    executor = Executor(sm, gravar=gravar_coleta, agora=lambda: T0, cb_limite=5, cb_pausa_min=15, janela_horas=6)
    with capture_logs() as logs, caplog.at_level("DEBUG"):
        status = await executor.executar(_cfg_inmet(), _cliente(transporte))
    assert status == "degradada"
    erro, envelopes = await _tudo_do_banco(sm)
    assert erro.startswith("1 de 3 itens com falha")
    assert TOKEN not in erro and not any(TOKEN in e for e in envelopes)
    assert TOKEN not in json.dumps(logs, default=str) and TOKEN not in caplog.text
    async with sm() as s:
        linhas = (await s.execute(text(
            "SELECT hora_utc, radiacao_mj_m2 FROM clima.observacao WHERE fonte = 'inmet' AND codigo = 'A001' "
            "ORDER BY hora_utc"))).all()
        estacoes = (await s.execute(text("SELECT count(*) FROM clima.estacao WHERE fonte = 'inmet'"))).scalar_one()
        cursor = (await s.execute(text("SELECT cursor FROM clima.fonte_estado WHERE fonte = 'inmet'"))).scalar_one()
    assert [(h.hour, r) for h, r in linhas] == [(11, 1.8)]     # a das 03:00 UTC fica fora da janela de 6 h
    assert estacoes == 3 and cursor == {"ultima": "A003"}
