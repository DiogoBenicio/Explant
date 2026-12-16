"""Fonte FUNCEME (sem banco): descoberta, instituições ignoradas, série, contrato, varredura com orçamento e
catálogo de reserva. Fixtures reais reduzidas em `fixtures/funceme_descoberta.json` ("<instituição>:<sensor>" ->
resposta de `v3/dado-sensor`) e `fixtures/funceme_series.json` (código -> resposta de `v1/dado-sensor-grafico`),
baixadas em 2026-12-16 (rótulos em UTC)."""
import asyncio
import copy
import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

import httpx
import pytest

from app.agendador import _ObterExecucao
from app.fontes.base import (Contexto, ContratoQuebrado, ErroAutenticacao, ErroFonte, Fonte, Janela,
                             LeituraBruta)
from app.fontes.funceme import DEFINICAO, FonteFunceme, leituras_da_serie
from app.http import ClienteHttp
from app.normalizacao import normalizar
from app.registro import carregar_registro

FIX = Path(__file__).parent / "fixtures"
DESCOBERTA = json.loads((FIX / "funceme_descoberta.json").read_text())
SERIES = json.loads((FIX / "funceme_series.json").read_text())
CODIGOS = sorted(SERIES, key=int)       # as 9 estações da fixture, na ordem da varredura
JANELA = Janela(datetime(2026, 12, 16, 8, tzinfo=timezone.utc), datetime(2026, 12, 16, 14, tzinfo=timezone.utc))
AGORA = datetime(2026, 12, 16, 14, 0, tzinfo=timezone.utc)
INSTITUICAO_DE = {"12": "FUNCEME", "46": "FUNCEME", "38024": "FUNCEME", "801": "INMET", "493": "INMET",
                  "35619": "CIIAGRO", "35607": "CIIAGRO", "26563": "INEMA-BA", "26545": "INEMA-BA"}


def corpo(obj) -> bytes:
    return json.dumps(obj).encode()


def serie_json(sensores: dict) -> dict:
    """{sensor: [(rótulo, valor)]} no formato de `v1/dado-sensor-grafico`."""
    return {"data": {"total": len(sensores), "list": [
        {"name": s, "series": [{"name": r, "value": v} for r, v in pts]} for s, pts in sensores.items()]}}


class Servidor:
    """Transporte HTTP falso da FUNCEME: serve as fixtures, conta e registra requisições, injeta falhas."""

    def __init__(self, atraso_serie: float = 0.0):
        self.descoberta_status: dict[str, int] = {}     # "<inst>:<sensor>" -> status
        self.descoberta_corpo: dict[str, bytes] = {}
        self.serie_status: dict[str, int] = {}          # código -> status
        self.serie_corpo: dict[str, bytes] = {}
        self.atraso_serie = atraso_serie
        self.urls: list[httpx.URL] = []

    @property
    def descobertas(self):
        return [u for u in self.urls if u.path.endswith("/v3/dado-sensor")]

    @property
    def series(self) -> list[str]:
        return [u.params["estacao"] for u in self.urls if u.path.endswith("/v1/dado-sensor-grafico")]

    async def __call__(self, req: httpx.Request) -> httpx.Response:
        self.urls.append(req.url)
        p = req.url.params
        if req.url.path.endswith("/v3/dado-sensor"):
            chave = f"{p['instituicao']}:{p['sensor']}"
            if chave in self.descoberta_status:
                return httpx.Response(self.descoberta_status[chave], content=b"erro")
            return httpx.Response(200, content=self.descoberta_corpo.get(chave) or corpo(DESCOBERTA[chave]))
        assert req.url.path.endswith("/v1/dado-sensor-grafico"), req.url.path
        codigo = p["estacao"]
        if self.atraso_serie:
            await asyncio.sleep(self.atraso_serie)
        if codigo in self.serie_status:
            return httpx.Response(self.serie_status[codigo], content=b"erro")
        return httpx.Response(200, content=self.serie_corpo.get(codigo) or corpo(SERIES[codigo]))

    def cliente(self) -> ClienteHttp:
        async def sem_espera(_):
            return None
        return ClienteHttp("funceme", 1000.0, dormir=sem_espera, tentativas=1, transport=httpx.MockTransport(self))


def contexto(servidor: Servidor, env=None, cursor=None, prazo=None) -> Contexto:
    return Contexto(obter=_ObterExecucao(servidor.cliente()), env=env or {}, cursor=cursor if cursor is not None else {},
                    prazo=prazo, fonte="funceme")


def fonte(servidor: Servidor, agora=AGORA, **kw) -> tuple[FonteFunceme, Contexto]:
    ctx = contexto(servidor, **kw)
    return FonteFunceme(ctx, agora=lambda: agora), ctx


def reserva(agora=AGORA, idade=timedelta(days=3), instituicoes=None):
    """Catálogo de reserva gravado `idade` antes de `agora` (formato do cursor)."""
    estacoes = [{"codigo": c, "instituicao": INSTITUICAO_DE[c]}
                for c in CODIGOS if instituicoes is None or INSTITUICAO_DE[c] in instituicoes]
    return {"catalogo": {"em": (agora - idade).isoformat(), "estacoes": estacoes}}


# ---- Definição e descoberta -------------------------------------------------------------------------------

def test_definicao_registrada_e_implementa_fonte():
    cfg = {c.id: c for c in carregar_registro({})}["funceme"]
    assert (cfg.nome, cfg.habilitada, cfg.cron, cfg.rate_por_s, cfg.requer_credencial) == ("FUNCEME", True, "20 * * * *", 1.0, False)
    assert (DEFINICAO.id, DEFINICAO.prefixo) == ("funceme", "FUNCEME")
    f, _ = fonte(Servidor())
    assert isinstance(f, Fonte) and f.id == "funceme" and f.requer_credencial is False


async def test_descoberta_16_chamadas_uma_vez_por_execucao():
    srv = Servidor()
    f, ctx = fonte(srv)
    est = {e.codigo: e for e in await f.estacoes()}
    await f.coletar(JANELA)          # estacoes() e coletar() partilham a descoberta
    assert len(srv.descobertas) == 16
    pares = {(u.params["instituicao"], u.params["sensor"]) for u in srv.descobertas}
    assert pares == {(i, s) for i in ("1", "41", "190", "116") for s in ("2", "6", "14", "22")}
    assert {u.params["operador"] for u in srv.descobertas if u.params["sensor"] == "22"} == {"SUM"}
    assert {u.params["operador"] for u in srv.descobertas if u.params["sensor"] != "22"} == {"AVG"}
    assert {(u.params["intervalo"], u.params["periodo"]) for u in srv.descobertas} == {("1h", "24h")}
    assert sorted(est, key=int) == CODIGOS          # união dos 4 sensores (35619 não tem pressão, 801 não tem chuva)
    assert {c: e.metadados["instituicao"] for c, e in est.items()} == INSTITUICAO_DE
    assert est["12"].nome == "Fortaleza - Itaperi" and (est["12"].municipio, est["12"].uf) == ("Fortaleza", "CE")
    assert (est["12"].lat, est["12"].lon) == (-3.795127, -38.557368)    # GeoJSON [lon, lat, alt]
    assert est["12"].tipo == "meteorologica" and est["12"].metadados["codigo_origem"] == "32321"
    assert ctx.cursor["catalogo"]["em"] == AGORA.isoformat() and len(ctx.cursor["catalogo"]["estacoes"]) == 9


async def test_estacao_de_instituicao_ignorada():
    srv = Servidor()
    f, ctx = fonte(srv, env={"FUNCEME_SKIP_INSTITUICOES": "INMET"})
    est = await f.estacoes()
    assert not any(e.metadados["instituicao"] == "INMET" for e in est)
    assert {e.codigo for e in est} == set(CODIGOS) - {"801", "493"}
    assert len(srv.descobertas) == 12 and "41" not in {u.params["instituicao"] for u in srv.descobertas}
    leituras = await f.coletar(JANELA)
    assert not {"801", "493"} & {l.codigo_estacao for l in leituras} and "801" not in srv.series
    assert not any(e["instituicao"] == "INMET" for e in ctx.cursor["catalogo"]["estacoes"])


async def test_nomes_sem_caixa_com_espacos_e_lista_vazia():
    f, _ = fonte(Servidor(), env={"FUNCEME_SKIP_INSTITUICOES": " inema-ba , Ciiagro,, "})
    assert {e.metadados["instituicao"] for e in await f.estacoes()} == {"FUNCEME", "INMET"}
    f, _ = fonte(Servidor(), env={"FUNCEME_SKIP_INSTITUICOES": ""})
    assert len(await f.estacoes()) == 9


@pytest.mark.parametrize("valor,trecho", [("INMET,XYZ", "'XYZ'"), ("INMET,FUNCEME,CIIAGRO,INEMA-BA", "todas")])
def test_skip_invalido_falha_na_construcao(valor, trecho):
    with pytest.raises(ErroFonte, match=trecho):
        fonte(Servidor(), env={"FUNCEME_SKIP_INSTITUICOES": valor})


async def test_coordenada_invalida_vira_sem_posicao():
    srv = Servidor()
    d = copy.deepcopy(DESCOBERTA)
    d["1:2"]["data"]["list"][0]["geom"]["coordinates"] = [0, 0, 0]
    d["1:2"]["data"]["list"][1]["geom"] = None
    srv.descoberta_corpo["1:2"] = corpo(d["1:2"])
    est = {e.codigo: e for e in await fonte(srv)[0].estacoes()}
    assert (est["12"].lat, est["12"].lon) == (None, None) and (est["46"].lat, est["46"].lon) == (None, None)


# ---- Série e hora -----------------------------------------------------------------------------------------

async def test_estacao_propria_hora_utc_e_instituicao():
    """Leitura que termina 13:00 UTC (real, 30,86 °C) -> hora 12:00 UTC; instituição FUNCEME nos metadados."""
    f, _ = fonte(Servidor())
    est = {e.codigo: e for e in await f.estacoes()}
    assert est["12"].metadados["instituicao"] == "FUNCEME"
    obs = {(o.codigo_estacao, o.hora_utc): o for o in normalizar(await f.coletar(JANELA), AGORA)}
    o = obs[("12", datetime(2026, 12, 16, 12, tzinfo=timezone.utc))]
    assert o.valores["temperatura_c"] == 30.86 and o.valores["umidade_pct"] == 61.64
    assert o.valores["pressao_hpa"] == 1011.626 and o.valores["chuva_mm"] == 0.0


def test_leitura_que_termina_as_16h_vai_para_a_hora_15h():
    corpo_ = corpo(serie_json({2: [("2026-12-16 16:00:00", "31.200")]}))
    [l] = leituras_da_serie("12", corpo_)
    assert l == LeituraBruta("12", datetime(2026, 12, 16, 16, tzinfo=timezone.utc), {"temperatura_c": 31.2}, False)
    [o] = normalizar([l], datetime(2026, 12, 16, 17, tzinfo=timezone.utc))
    assert (o.hora_utc, o.valores["temperatura_c"]) == (datetime(2026, 12, 16, 15, tzinfo=timezone.utc), 31.2)


async def test_estacao_sub_horaria_media_e_soma_por_hora():
    """26545 (INEMA-BA) publica a cada 10 min: a hora 11 recebe os 6 pontos de 11:10 a 12:00."""
    leituras = leituras_da_serie("26545", corpo(SERIES["26545"]))
    assert len({l.instante for l in leituras}) == 31 and all(len(l.valores) == 1 for l in leituras)
    obs = {o.hora_utc.hour: o for o in normalizar(leituras, AGORA)}
    assert obs[11].valores["temperatura_c"] == pytest.approx((26.0 + 26.2 + 26.6 + 27.0 + 27.1 + 27.5) / 6, abs=1e-4)
    chuva = serie_json({22: [("2026-12-16 10:20:00", "0.2"), ("2026-12-16 10:40:00", "0.4"), ("2026-12-16 11:00:00", "0.1"),
                            ("2026-12-16 11:20:00", "1.0")]})
    por_hora = {o.hora_utc.hour: o.valores["chuva_mm"] for o in normalizar(leituras_da_serie("1", corpo(chuva)), AGORA)}
    assert por_hora == {10: pytest.approx(0.7), 11: pytest.approx(1.0)}   # 10:20+10:40+11:00 e 11:20


def test_valores_ausentes_sensores_desconhecidos_e_repetidos():
    c = serie_json({
        "2": [("2026-12-16 10:00:00", "25.0"), ("2026-12-16 11:00:00", None), ("2026-12-16 12:00:00", ""),
              ("2026-12-16 13:00:00", "lixo"), ("2026-12-16 09:00:00", "nan"), ("2026-12-16 08:00:00", "1_0")],
        18: [("2026-12-16 10:00:00", "9.9")],                         # vento: não pedimos, ignora
        22: [("2026-12-16 10:00:00", "1.0"), ("2026-12-16 10:00:00", "2.0")],   # ponto repetido: vale o último
        14: [("2026-12-16 10:00:00", -9999)],                         # sentinela segue ao núcleo
    })
    leituras = leituras_da_serie("7", corpo(c))
    assert [(l.instante.hour, l.valores) for l in leituras] == [
        (10, {"chuva_mm": 2.0}), (10, {"pressao_hpa": -9999.0}), (10, {"temperatura_c": 25.0})]
    assert leituras_da_serie("7", corpo({"data": {"list": []}})) == []
    assert leituras_da_serie("7", corpo(serie_json({2: []}))) == []


# ---- Contrato -----------------------------------------------------------------------------------------------

SEGREDO = "SEGREDO-NO-CORPO"


@pytest.mark.parametrize("c", [
    b"<html>" + SEGREDO.encode() + b"</html>",
    b"[]",
    corpo({"data": {"list": [{"name": 2, "series": [{"name": "2026-12-16 10:00:00", "val": SEGREDO}]}]}}),   # sem `value`
    corpo({"data": {"list": [{"name": 2, "series": [{"value": "1.0"}]}]}}),                                  # sem rótulo
    corpo({"data": {"list": [{"name": 2}]}}),                                                                # sem `series`
    corpo({"data": {"list": [{"name": 2, "series": [{"name": "2026-12-16 10:00:00", "value": [SEGREDO]}]}]}}),
    corpo({"data": {"list": [{"name": 2, "series": [{"name": SEGREDO, "value": "1"}]}]}}),                   # tempo ilegível
    corpo({"data": SEGREDO}),
    corpo({"dados": {"list": []}}),
])
def test_serie_fora_do_formato_e_contrato_quebrado(c):
    with pytest.raises(ContratoQuebrado) as e:
        leituras_da_serie("12", c)
    assert SEGREDO not in str(e.value) and "12" in str(e.value)


@pytest.mark.parametrize("d", [
    {"data": {"list": [{"nome": "sem código", "geom": None}]}},
    {"data": {"list": [{"codigo": "12", "nome": "código texto"}]}},
    {"data": {"list": [{"codigo": 12, "nome": "x", "geom": {"coordinates": "-38,-3"}}]}},
    {"data": {"total": 0}},
    "texto",
])
async def test_descoberta_fora_do_formato_encerra_com_erro_de_contrato(d):
    srv = Servidor()
    srv.descoberta_corpo["1:2"] = corpo(d)
    with pytest.raises(ContratoQuebrado, match="instituição FUNCEME"):
        await fonte(srv, cursor=reserva())[0].estacoes()       # contrato quebrado não usa a reserva


async def test_serie_fora_do_formato_propaga_sem_virar_degradacao_e_nao_avanca_o_cursor():
    srv = Servidor()
    srv.serie_corpo["38024"] = corpo({"data": {"list": [{"name": 2, "series": [{"name": "2026-12-16 10:00:00"}]}]}})   # sem `value`
    f, ctx = fonte(srv)
    with pytest.raises(ContratoQuebrado, match="estação 38024"):
        await f.coletar(JANELA)
    assert srv.series == [c for c in CODIGOS if int(c) <= 38024]          # 38024 é a última: nada de pular adiante
    assert ctx.cursor["indice"] == 8 and ctx.degradado is None            # só as 8 anteriores contaram


async def test_autenticacao_recusada_na_descoberta_propaga():
    srv = Servidor()
    srv.descoberta_status["1:2"] = 401
    with pytest.raises(ErroAutenticacao):
        await fonte(srv, cursor=reserva())[0].estacoes()


# ---- Varredura, cursor e orçamento ----------------------------------------------------------------------------

async def test_varredura_completa_ordenada_e_cursor_volta_ao_inicio():
    srv = Servidor()
    f, ctx = fonte(srv)
    await f.coletar(JANELA)
    assert srv.series == CODIGOS and ctx.cursor["indice"] == 0 and ctx.degradado is None
    assert {u.params["sensor"] for u in srv.urls if "grafico" in u.path} == {"2,6,14,22"}
    assert {u.params["periodo"] for u in srv.urls if "grafico" in u.path} == {"6h"}


@pytest.mark.parametrize("minutos,periodo", [(360, "6h"), (361, "7h"), (1440, "24h"), (60, "1h"), (30, "1h"), (8760 * 60, "8760h")])
async def test_periodo_da_serie_acompanha_a_janela_arredondada_para_cima(minutos, periodo):
    srv = Servidor()
    f, _ = fonte(srv)
    await f.coletar(Janela(AGORA - timedelta(minutes=minutos), AGORA))
    assert {u.params["periodo"] for u in srv.urls if "grafico" in u.path} == {periodo}
    assert {u.params["periodo"] for u in srv.descobertas} == {"24h"}      # a descoberta não muda


@pytest.mark.parametrize("indice,primeira", [(3, "801"), (-1, "38024"), (11, "493"), ("abc", "12"), (2.5, "12"), (True, "12"), (None, "12")])
async def test_cursor_corrompido_ou_fora_do_catalogo_recomeca_com_seguranca(indice, primeira):
    srv = Servidor()
    f, ctx = fonte(srv, cursor={"indice": indice})
    await f.coletar(JANELA)
    assert srv.series[0] == primeira and sorted(srv.series, key=int) == CODIGOS     # cada estação uma vez


async def test_orcamento_esgotado_grava_o_lido_e_a_seguinte_continua():
    """Tempo real: séries de 0,1 s e prazo de ~0,35 s; a estação cortada no meio não conta como lida."""
    srv = Servidor(atraso_serie=0.1)
    loop = asyncio.get_running_loop()
    f, ctx = fonte(srv, prazo=loop.time() + 0.35)
    leituras = await f.coletar(JANELA)
    lidas = ctx.cursor["indice"]
    assert 0 < lidas < 9 and ctx.degradado is None            # o prazo, sozinho, não degrada
    assert {l.codigo_estacao for l in leituras} <= set(CODIGOS[:lidas])
    assert len(srv.series) in (lidas, lidas + 1)               # a cortada foi pedida, mas não concluída
    srv2 = Servidor()
    f2, ctx2 = fonte(srv2, cursor=ctx.cursor)
    await f2.coletar(JANELA)
    assert srv2.series[0] == CODIGOS[lidas] and sorted(srv2.series, key=int) == CODIGOS and ctx2.cursor["indice"] == lidas


async def test_estacao_com_http_500_e_pulada_e_degrada():
    srv = Servidor()
    srv.serie_status["46"] = 500
    f, ctx = fonte(srv)
    leituras = await f.coletar(JANELA)
    assert "46" not in {l.codigo_estacao for l in leituras} and len({l.codigo_estacao for l in leituras}) == 8
    assert srv.series == CODIGOS and ctx.cursor["indice"] == 0           # seguiu para as demais; o cursor avançou
    assert ctx.degradado.startswith("1 de 9 itens com falha")


async def test_todas_as_series_com_erro_encerra_com_erro_e_guarda_o_avanco():
    srv = Servidor()
    for c in CODIGOS:
        srv.serie_status[c] = 502
    f, ctx = fonte(srv, cursor={"indice": 4})
    with pytest.raises(ErroFonte, match="9 de 9 itens com falha"):
        await f.coletar(JANELA)
    assert ctx.cursor["indice"] == 4          # 9 estações concluídas com erro: deu a volta


# ---- Catálogo de reserva ------------------------------------------------------------------------------------------

async def test_catalogo_guardado_tem_so_codigo_e_instituicao():
    f, ctx = fonte(Servidor())
    await f.estacoes()
    assert ctx.cursor["catalogo"]["estacoes"] == [{"codigo": c, "instituicao": INSTITUICAO_DE[c]} for c in CODIGOS]


async def test_reserva_antiga_com_todos_os_campos_continua_valida():
    antiga = reserva()
    for e in antiga["catalogo"]["estacoes"]:
        e.update(nome="X", lat=-3.7, lon=-38.5, municipio="M", uf="CE", codigo_origem=None)
    srv = Servidor()
    srv.descoberta_status["41:6"] = 503
    f, _ = fonte(srv, cursor=antiga)
    await f.coletar(JANELA)
    assert srv.series == CODIGOS


@pytest.mark.parametrize("codigo", ["abc", "12a", "²", "٣", "", "1" * 19, "-5", "1 "])
async def test_reserva_com_codigo_nao_numerico_ascii_e_invalida(codigo):
    cursor = reserva()
    cursor["catalogo"]["estacoes"][0]["codigo"] = codigo
    srv = Servidor()
    srv.descoberta_status["41:6"] = 503
    f, _ = fonte(srv, cursor=cursor)
    with pytest.raises(ErroFonte, match="sem catálogo de reserva válido"):
        await f.estacoes()


async def test_reserva_no_pior_caso_cabe_no_cursor_de_1_mb(monkeypatch):
    """Mais estações que o limite: guarda só `MAX_CODIGOS_RESERVA`, com códigos longos e a instituição de nome maior."""
    import app.fontes.funceme as modulo
    muitas = [modulo._Estacao(str(10**17 + i), "n" * 200, -3.7, -38.5, "M" * 100, "CE", "INEMA-BA", "o" * 50)
              for i in range(modulo.MAX_CODIGOS_RESERVA + 500)]

    async def descobrir(self):
        return muitas
    monkeypatch.setattr(modulo.FonteFunceme, "_descobrir", descobrir)
    f, ctx = fonte(Servidor())
    await f.estacoes()
    guardadas = ctx.cursor["catalogo"]["estacoes"]
    assert len(guardadas) == modulo.MAX_CODIGOS_RESERVA
    assert len(json.dumps(ctx.cursor).encode()) < 1024 * 1024


async def test_descoberta_indisponivel_usa_reserva_de_3_dias_e_degrada():
    srv = Servidor()
    srv.descoberta_status["41:6"] = 503
    cursor = reserva(idade=timedelta(days=3))
    antigo = copy.deepcopy(cursor["catalogo"])
    f, ctx = fonte(srv, cursor=cursor)
    assert await f.estacoes() == []                                      # só códigos: não sobrescreve nome nem posição
    assert "reserva de 3 dia(s)" in ctx.degradado and "descoberta indisponível" in ctx.degradado
    assert ctx.cursor["catalogo"] == antigo                              # a reserva não é regravada
    assert len(srv.descobertas) < 16                                     # para na primeira falha
    leituras = await f.coletar(JANELA)
    assert srv.series == CODIGOS and len({l.codigo_estacao for l in leituras}) == 9
    assert ctx.degradado.startswith("descoberta indisponível")


async def test_reserva_e_erro_de_serie_somam_os_motivos():
    srv = Servidor()
    srv.descoberta_status["1:2"] = 500
    srv.serie_status["801"] = 500
    f, ctx = fonte(srv, cursor=reserva())
    await f.coletar(JANELA)
    assert "reserva de 3 dia(s)" in ctx.degradado and "1 de 9 itens com falha" in ctx.degradado


async def test_sem_reserva_valida_encerra_com_erro_e_nao_consulta_series():
    for cursor in (reserva(idade=timedelta(days=8)), {}, {"catalogo": "lixo"}, {"catalogo": {"em": "ontem", "estacoes": []}},
                   reserva(idade=timedelta(days=-1)), {"catalogo": {"em": AGORA.isoformat(), "estacoes": []}}):
        srv = Servidor()
        srv.descoberta_status["1:2"] = 500
        f, _ = fonte(srv, cursor=cursor)
        with pytest.raises(ErroFonte, match="sem catálogo de reserva válido"):
            await f.estacoes()
        with pytest.raises(ErroFonte):
            await f.coletar(JANELA)
        assert srv.series == []


async def test_reserva_de_exatos_7_dias_vale_e_respeita_instituicoes_ignoradas():
    srv = Servidor()
    srv.descoberta_status["190:2"] = 500
    f, ctx = fonte(srv, cursor=reserva(idade=timedelta(days=7)), env={"FUNCEME_SKIP_INSTITUICOES": "INMET"})
    assert await f.estacoes() == []
    await f.coletar(JANELA)
    assert sorted(srv.series, key=int) == [c for c in CODIGOS if INSTITUICAO_DE[c] != "INMET"]
    assert "reserva de 7 dia(s)" in ctx.degradado


async def test_descoberta_sem_nenhuma_estacao_usa_a_reserva():
    srv = Servidor()
    for chave in DESCOBERTA:
        srv.descoberta_corpo[chave] = corpo({"data": {"total": 0, "list": []}})
    f, ctx = fonte(srv, cursor=reserva())
    assert await f.estacoes() == [] and "descoberta sem estações" in ctx.degradado
    await f.coletar(JANELA)
    assert srv.series == CODIGOS


async def test_orcamento_vencido_na_descoberta_cai_na_reserva_ou_falha():
    loop = asyncio.get_running_loop()
    f, ctx = fonte(Servidor(), cursor=reserva(), prazo=loop.time() - 1)
    assert await f.estacoes() == [] and "orçamento esgotado" in ctx.degradado
    with pytest.raises(ErroFonte, match="sem catálogo de reserva"):
        await fonte(Servidor(), prazo=loop.time() - 1)[0].estacoes()


async def test_nenhum_valor_da_resposta_nem_url_vai_para_o_motivo_da_degradacao():
    srv = Servidor()
    srv.serie_status["12"] = 500
    f, ctx = fonte(srv)
    await f.coletar(JANELA)
    assert "estacao=" not in ctx.degradado and "?" not in ctx.degradado


def test_sensor_com_digito_nao_ascii_e_ignorado_sem_quebrar():
    corpo_ = corpo(serie_json({"²": [("2026-12-16 07:00:00", "1")], "٢": [("2026-12-16 07:00:00", "1")],
                               "2": [("2026-12-16 07:00:00", "27")]}))
    assert [(l.valores) for l in leituras_da_serie("12", corpo_)] == [{"temperatura_c": 27.0}]
