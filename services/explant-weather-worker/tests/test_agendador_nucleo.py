"""Fiação do núcleo para as fontes (change extend-weather-core-sources, P3/P4/P5): `ctx.obter` com cabeçalho,
`ctx.enviar` (POST), janela e orçamento por fonte, teto por fonte. Sem marcador: o que não usa a fixture `sm`
roda sem banco; os testes com `sm` pulam sem `TESTE_WEATHER_PG_DSN`."""
import asyncio
import dataclasses
import json
import time
from datetime import datetime, timedelta, timezone

import httpx
import pytest
from structlog.testing import capture_logs

from app.agendador import Agendador, Executor, _ObterExecucao
from app.fontes.base import MAX_BYTES_PADRAO, CorpoGrande, ErroAutenticacao, ErroFonte, LeituraBruta
from app.http import MAX_BYTES_LIMITE, ClienteHttp
from app.registro import ConfigFonte, Definicao, carregar_registro
from tests.test_agendador import GravarFalso, Origem, Relogio, T0, _cfg, _executor

LOGIN = "https://origem.test/login"
DADOS = "https://origem.test/dados?chave=SEGREDO-QUERY"
SENHA = "SEGREDO-CORPO"
TOKEN = "SEGREDO-TOKEN"


def _cliente(handler, **kw) -> ClienteHttp:
    async def sem_espera(_):
        return None
    return ClienteHttp("teste", 1000.0, dormir=sem_espera, tentativas=kw.pop("tentativas", 1),
                       transport=httpx.MockTransport(handler), **kw)


# ---- Requisições com cabeçalho e POST (1.3) --------------------------------------------------------------------

async def test_token_por_post_duas_vezes_na_mesma_execucao():
    vistos = []

    def handler(req: httpx.Request) -> httpx.Response:
        vistos.append((req.method, req.url.path, req.headers.get("Authorization")))
        if req.method == "POST":
            return httpx.Response(200, json={"token": TOKEN})
        return httpx.Response(200, content=b"dados")

    obter = _ObterExecucao(_cliente(handler))
    with capture_logs() as logs:
        for _ in range(2):
            resp = json.loads(await obter.enviar(LOGIN, json={"senha": SENHA}, headers={"X-Chave": SENHA}))
            assert await obter(DADOS, headers={"Authorization": f"Bearer {resp['token']}"}) == b"dados"
    assert [v[0] for v in vistos] == ["POST", "GET", "POST", "GET"]    # nada reaproveitado
    assert obter.requisicoes == 4
    assert len(logs) == 4 and all({"host", "status", "duracao_ms"} <= set(e) for e in logs)
    texto = repr(logs)
    assert not any(s in texto for s in (SENHA, TOKEN, "SEGREDO-QUERY", "Authorization", "login"))


async def test_get_sem_cabecalho_usa_cache_e_com_cabecalho_nao():
    chamadas = []

    def handler(req: httpx.Request) -> httpx.Response:
        chamadas.append(req.headers.get("Authorization"))
        return httpx.Response(200, content=b"x")

    obter = _ObterExecucao(_cliente(handler))
    await obter("https://origem.test/a")
    await obter("https://origem.test/a")                                  # mesma URL, sem cabeçalho: cache
    assert obter.requisicoes == 1
    await obter("https://origem.test/a", headers={"Authorization": "t1"})
    await obter("https://origem.test/a", headers={"Authorization": "t2"})  # token renovado: nova requisição
    await obter("https://origem.test/a", headers={})                       # sem cabeçalho de fato: cache
    assert chamadas == [None, "t1", "t2"] and obter.requisicoes == 3


async def test_post_recusado_nao_retenta_e_nao_vaza_corpo_nem_cabecalho(caplog):
    chamadas = []

    def handler(req: httpx.Request) -> httpx.Response:
        chamadas.append(req.method)
        return httpx.Response(401, content=b"negado")

    obter = _ObterExecucao(_cliente(handler, tentativas=3))
    with capture_logs() as logs, caplog.at_level("DEBUG"):
        with pytest.raises(ErroAutenticacao) as e:
            await obter.enviar(LOGIN, json={"senha": SENHA}, headers={"Authorization": TOKEN})
    assert chamadas == ["POST"]
    for texto in (repr(logs), caplog.text, str(e.value)):
        assert SENHA not in texto and TOKEN not in texto
    assert logs[0]["status"] == 401 and logs[0]["host"] == "origem.test"


# ---- Janela e orçamento por fonte: configuração (1.4) ----------------------------------------------------------

def _alertario(env):
    return {c.id: c for c in carregar_registro(env)}["alertario"]


def test_padroes_sem_janela_nem_orcamento_proprios():
    cfg = _alertario({})
    assert (cfg.janela_horas, cfg.orcamento_s, cfg.max_bytes) == (None, None, MAX_BYTES_PADRAO)
    cfg = _alertario({"ALERTARIO_JANELA_HORAS": "", "ALERTARIO_ORCAMENTO_S": " "})   # vazio = não configurado
    assert (cfg.janela_horas, cfg.orcamento_s) == (None, None)


def test_janela_e_orcamento_nos_tetos_sao_validos():
    cfg = _alertario({"ALERTARIO_JANELA_HORAS": "8760", "ALERTARIO_ORCAMENTO_S": "86400"})
    assert (cfg.janela_horas, cfg.orcamento_s) == (8760, 86400)


def test_janela_e_orcamento_validos():
    cfg = _alertario({"ALERTARIO_JANELA_HORAS": "24", "ALERTARIO_ORCAMENTO_S": "540"})
    assert (cfg.janela_horas, cfg.orcamento_s) == (24, 540)
    assert _alertario({"ALERTARIO_ORCAMENTO_S": "61"}).orcamento_s == 61


@pytest.mark.parametrize("valor", ["0", "-3", "abc", "1.5", "8761"])
def test_janela_invalida_falha_nomeando_a_variavel(valor):
    with pytest.raises(ValueError, match="ALERTARIO_JANELA_HORAS"):
        carregar_registro({"ALERTARIO_JANELA_HORAS": valor})


@pytest.mark.parametrize("valor", ["0", "-1", "abc", "60", "45", "86401"])
def test_orcamento_invalido_ou_menor_que_a_reserva_falha(valor):
    with pytest.raises(ValueError, match="ALERTARIO_ORCAMENTO_S"):
        carregar_registro({"ALERTARIO_ORCAMENTO_S": valor})


def _fonte(env, id):
    return {c.id: c for c in carregar_registro(env)}[id]


def test_padrao_da_definicao_vale_sem_variavel_de_ambiente():
    ana = _fonte({}, "ana")
    assert (ana.orcamento_s, ana.janela_horas) == (540, 24)
    assert _fonte({}, "inmet").orcamento_s == 540 and _fonte({}, "inmet").janela_horas is None
    assert _fonte({}, "funceme").orcamento_s == 540
    assert _fonte({"ANA_ORCAMENTO_S": " ", "ANA_JANELA_HORAS": ""}, "ana").orcamento_s == 540   # vazio = padrão


def test_variavel_de_ambiente_sobrescreve_o_padrao_da_definicao():
    ana = _fonte({"ANA_ORCAMENTO_S": "300", "ANA_JANELA_HORAS": "12"}, "ana")
    assert (ana.orcamento_s, ana.janela_horas) == (300, 12)


@pytest.mark.parametrize("campo,valor", [("orcamento_padrao_s", 45), ("orcamento_padrao_s", 86401), ("orcamento_padrao_s", True),
                                         ("janela_horas_padrao", 0), ("janela_horas_padrao", 8761)])
def test_padrao_invalido_da_definicao_falha_na_partida(campo, valor, monkeypatch):
    import app.registro as registro
    real = registro.descobrir_definicoes
    def definicoes(pacote=registro.app.fontes):
        return [dataclasses.replace(d, **{campo: valor}) if d.id == "ana" else d for d in real(pacote)]
    monkeypatch.setattr(registro, "descobrir_definicoes", definicoes)
    with pytest.raises(ValueError, match="ana") as e:
        carregar_registro({})
    assert campo in str(e.value)


# ---- Teto por fonte (1.5) ---------------------------------------------------------------------------------------



def test_cliente_da_fonte_recebe_o_teto_da_definicao():
    cfg = _alertario({})
    assert Agendador(Executor(None), [cfg])._fabrica(cfg).max_bytes == MAX_BYTES_PADRAO
    grande = ConfigFonte(**{**cfg.__dict__, "max_bytes": 20 * 1024 * 1024})
    assert Agendador(Executor(None), [grande])._fabrica(grande).max_bytes == 20 * 1024 * 1024


async def _baixar(cfg: ConfigFonte, tamanho: int) -> bytes:
    cliente = Agendador(Executor(None), [cfg])._fabrica(cfg)
    cliente._transport = httpx.MockTransport(lambda req: httpx.Response(200, content=b"x" * tamanho))
    async with cliente:
        return await _ObterExecucao(cliente)("https://origem.test/grande")


async def test_resposta_acima_do_padrao_e_erro_sem_retentativa():
    cfg = _alertario({})
    chamadas = []

    cliente = Agendador(Executor(None), [cfg])._fabrica(cfg)
    cliente._transport = httpx.MockTransport(lambda req: chamadas.append(1) or httpx.Response(200, content=b"x" * (6 * 1024 * 1024)))
    cliente._tentativas = 3
    async with cliente:
        with pytest.raises(CorpoGrande, match="bytes"):
            await _ObterExecucao(cliente)("https://origem.test/grande")
    assert len(chamadas) == 1


async def test_teto_proprio_da_fonte_aceita_resposta_de_8mb():
    cfg = ConfigFonte(**{**_alertario({}).__dict__, "max_bytes": 20 * 1024 * 1024})
    assert len(await _baixar(cfg, 8 * 1024 * 1024)) == 8 * 1024 * 1024


@pytest.mark.parametrize("teto", [0, -1, MAX_BYTES_LIMITE + 1])
def test_teto_fora_de_1_a_50mb_falha_na_partida(teto, tmp_path, monkeypatch):
    import importlib
    import sys
    import uuid
    nome = f"fontes_tmp_{uuid.uuid4().hex[:8]}"
    (tmp_path / nome).mkdir()
    (tmp_path / nome / "__init__.py").write_text("")
    (tmp_path / nome / "x.py").write_text(
        "from app.fontes.base import Definicao\n"
        f"DEFINICAO = Definicao(id='x', nome='X', prefixo='X', cron_padrao='* * * * *', construir=lambda ctx: None, max_bytes={teto})\n")
    monkeypatch.syspath_prepend(str(tmp_path))
    try:
        with pytest.raises(ValueError, match="max_bytes"):
            carregar_registro({}, pacote=importlib.import_module(nome))
    finally:
        for k in [k for k in sys.modules if k == nome or k.startswith(nome + ".")]:
            del sys.modules[k]


# ---- Cancelamento pelo prazo sem conexão vazada (1.4) -----------------------------------------------------------

class _CorpoLento(httpx.AsyncByteStream):
    def __init__(self):
        self.fechado = False

    async def __aiter__(self):
        yield b"inicio"
        await asyncio.sleep(30)
        yield b"fim"

    async def aclose(self):
        self.fechado = True


async def test_cancelar_pelo_prazo_fecha_a_resposta_em_andamento():
    corpo = _CorpoLento()
    cliente = ClienteHttp("teste", 1000.0, tentativas=3,
                          transport=httpx.MockTransport(lambda req: httpx.Response(200, stream=corpo)))
    obter = _ObterExecucao(cliente)
    loop = asyncio.get_running_loop()
    t0 = time.monotonic()
    async with cliente:
        with pytest.raises(TimeoutError):
            async with asyncio.timeout_at(loop.time() + 0.3):
                await obter("https://origem.test/lento")
    assert time.monotonic() - t0 < 5
    assert corpo.fechado and obter.requisicoes == 1       # sem retentativa e sem conexão aberta


# ---- Com banco (pulam sem TESTE_WEATHER_PG_DSN) ------------------------------------------------------------------

class _Capturador:
    """Fonte falsa: guarda o `Contexto` e devolve as leituras de `fazer(ctx)`."""

    def __init__(self, fazer=None):
        self.fazer, self.ctx = fazer, None

    def cfg(self, **mudar) -> ConfigFonte:
        outer = self

        class Falsa:
            id = "alertario"
            requer_credencial = False

            def __init__(self, ctx):
                outer.ctx = ctx

            async def estacoes(self):
                return []

            async def coletar(self, janela):
                outer.janela = janela
                return await outer.fazer(outer.ctx) if outer.fazer else []
        return ConfigFonte(**{**_cfg().__dict__, "construir": Falsa, **mudar})


async def test_contexto_recebe_enviar_e_sem_prazo_por_padrao(sm):
    capt = _Capturador()
    origem = Origem()
    assert await _executor(sm, Relogio()).executar(capt.cfg(), origem.cliente()) == "ok"
    assert capt.ctx.prazo is None and capt.ctx.enviar is not None
    await capt.ctx.enviar("https://alertario.test/login", json={"a": 1})
    assert origem.requisicoes == 1


async def test_prazo_e_inicio_mais_orcamento_menos_reserva(sm):
    capt = _Capturador()
    loop = asyncio.get_running_loop()
    antes = loop.time()
    await _executor(sm, Relogio()).executar(capt.cfg(orcamento_s=100), Origem().cliente())
    assert antes + 40 <= capt.ctx.prazo <= loop.time() + 40


async def test_janela_propria_da_fonte(sm):
    leitura = LeituraBruta("1", T0 - timedelta(hours=20), {"chuva_mm": 1.0}, True)

    async def fazer(ctx):
        return [leitura]

    capt = _Capturador(fazer)
    gravar = GravarFalso()
    await _executor(sm, Relogio(), gravar=gravar).executar(capt.cfg(janela_horas=24), Origem().cliente())
    assert gravar.leituras == [leitura]
    assert capt.janela.inicio == T0 - timedelta(hours=24)
    async with sm() as s:
        from sqlalchemy import text
        ji = (await s.execute(text("SELECT janela_inicio FROM clima.coleta_execucao"))).scalar_one()
    assert ji == T0 - timedelta(hours=24)
    # sem janela própria (WEATHER_JANELA_HORAS=6) a mesma leitura é descartada
    gravar = GravarFalso()
    await _executor(sm, Relogio(), gravar=gravar).executar(capt.cfg(), Origem().cliente())
    assert gravar.leituras == []


async def test_orcamento_esgotado_com_dados_parciais(sm):
    """Tempo real: orçamento de 61 s = prazo de 1 s (o relógio do loop não é injetável)."""
    leitura = LeituraBruta("1", T0 - timedelta(hours=1), {"chuva_mm": 2.0}, True)

    async def handler(req: httpx.Request) -> httpx.Response:
        if req.url.path == "/lento":
            await asyncio.sleep(30)
        return httpx.Response(200, content=b"ok")

    async def fazer(ctx):
        lidas = []
        for caminho in ("/a", "/lento", "/b"):
            try:
                async with asyncio.timeout_at(ctx.prazo):
                    await ctx.obter(f"https://alertario.test{caminho}")
            except TimeoutError:
                break
            lidas.append(leitura)
        return lidas

    gravar = GravarFalso()
    cliente = ClienteHttp("alertario", 100.0, transport=httpx.MockTransport(handler), tentativas=1)
    t0 = time.monotonic()
    async with cliente:
        status = await _executor(sm, Relogio(), gravar=gravar).executar(
            _Capturador(fazer).cfg(orcamento_s=61), cliente)
    assert status == "ok" and len(gravar.leituras) == 1      # só /a foi lido; /lento foi cancelado no prazo
    assert 0.9 <= time.monotonic() - t0 < 10
