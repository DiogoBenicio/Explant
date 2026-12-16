"""Fonte CEMADEN (change add-weather-source-cemaden, tarefas 1.1 e 1.2). Fixtures derivadas dos formatos
da PED/SGAA; sem credencial real. Os testes `sm` pulam sem `TESTE_WEATHER_PG_DSN`."""
import json
from datetime import datetime, timezone
from pathlib import Path

import httpx
import pytest
from sqlalchemy import text
from structlog.testing import capture_logs

from app.agendador import Executor, _ObterExecucao
from app.fontes import cemaden
from app.fontes.base import (Contexto, ContratoQuebrado, ErroAutenticacao, ErroFonte, Fonte, Janela)
from app.fontes.cemaden import DEFINICAO, FonteCemaden
from app.http import ClienteHttp
from app.normalizacao import normalizar
from app.registro import carregar_registro
from tests.test_agendador import GravarFalso, Relogio, T0

FIX = Path(__file__).parent / "fixtures"
EMAIL, SENHA, TOKEN = "fulano@exemplo.test", "SENHA-SECRETA", "TOKEN-SECRETO"
ENV = {"CEMADEN_EMAIL": EMAIL, "CEMADEN_PASSWORD": SENHA}
JANELA = Janela(datetime(2026, 10, 21, tzinfo=timezone.utc), datetime(2026, 10, 22, tzinfo=timezone.utc))
SEGREDOS = (EMAIL, SENHA, TOKEN, "TOKEN-NOVO")


def _json(nome):
    return json.loads((FIX / nome).read_bytes())


class Origem:
    """SGAA + PED falsos. `dados[uf]` = lista ou status HTTP; `recusar` = tokens que a PED responde 401."""

    def __init__(self, dados=None, tempo_token=7200, post_status=200):
        self.dados = dados if dados is not None else {"RJ": _json("cemaden_rj.json"), "SP": _json("cemaden_sp.json")}
        self.tempo_token, self.post_status = tempo_token, post_status
        self.posts = 0
        self.gets: list[tuple[str, str]] = []
        self.recusar: set[str] = set()
        self.recusar_uf: set[str] = set()
        self.tokens = [TOKEN, "TOKEN-NOVO", "TOKEN-NOVO-2"]

    def handler(self, req: httpx.Request) -> httpx.Response:
        if req.method == "POST":
            assert req.url.host == "sgaa.cemaden.gov.br"
            assert json.loads(req.content) == {"email": EMAIL, "password": SENHA}
            self.posts += 1
            if self.post_status != 200:
                return httpx.Response(self.post_status, content=b"negado")
            return httpx.Response(200, json={"token": self.tokens[self.posts - 1], "timeToExp": self.tempo_token})
        token = req.headers.get("token", "")
        uf = req.url.params["uf"]
        assert req.url.host == "sws.cemaden.gov.br" and req.url.params["rede"] == "11"
        self.gets.append((uf, token))
        if token in self.recusar or uf in self.recusar_uf:
            return httpx.Response(401, content=b"expirado")
        d = self.dados.get(uf, [])
        return httpx.Response(d, content=b"erro") if isinstance(d, int) else httpx.Response(200, json=d)

    def cliente(self) -> ClienteHttp:
        async def sem_espera(_):
            return None
        return ClienteHttp("cemaden", 1000.0, dormir=sem_espera, tentativas=1,
                           transport=httpx.MockTransport(self.handler))


def _ctx(origem: Origem, memoria=None, **env) -> Contexto:
    obter = _ObterExecucao(origem.cliente())
    return Contexto(obter=obter, enviar=obter.enviar, env={**ENV, **env},
                    memoria={} if memoria is None else memoria, fonte="cemaden")


@pytest.fixture
def relogio(monkeypatch):
    t = [1000.0]
    monkeypatch.setattr(cemaden, "_relogio", lambda: t[0])
    return t


async def _rodar(f: FonteCemaden):
    return await f.estacoes(), await f.coletar(JANELA)


# ---- 1.1 token -------------------------------------------------------------------------------------------------

def test_definicao_e_protocolo():
    assert DEFINICAO.id == "cemaden" and DEFINICAO.prefixo == "CEMADEN" and DEFINICAO.cron_padrao == "*/20 * * * *"
    assert DEFINICAO.credenciais == ("CEMADEN_EMAIL", "CEMADEN_PASSWORD")
    f = DEFINICAO.construir(_ctx(Origem()))
    assert isinstance(f, Fonte) and f.id == "cemaden" and f.requer_credencial
    cfg = {c.id: c for c in carregar_registro({})}["cemaden"]
    assert cfg.requer_credencial and not cfg.credencial_presente


async def test_token_reutilizado_entre_execucoes(relogio):
    origem, memoria = Origem(), {}
    await _rodar(FonteCemaden(_ctx(origem, memoria, CEMADEN_UFS="RJ,SP")))
    relogio[0] += 3000
    await _rodar(FonteCemaden(_ctx(origem, memoria, CEMADEN_UFS="RJ,SP")))   # execução nova, mesma memória
    assert origem.posts == 1
    assert {t for _, t in origem.gets} == {TOKEN}
    assert len(origem.gets) == 4   # 2 UFs por execução


async def test_token_vencido_pede_outro(relogio):
    origem, memoria = Origem(), {}
    await _rodar(FonteCemaden(_ctx(origem, memoria, CEMADEN_UFS="RJ")))
    relogio[0] += 7200 - 120   # chegou na margem
    await _rodar(FonteCemaden(_ctx(origem, memoria, CEMADEN_UFS="RJ")))
    assert origem.posts == 2


@pytest.mark.parametrize("tempo", [120, 60, 0])
async def test_token_curto_nao_e_guardado(relogio, tempo):
    origem, memoria = Origem(tempo_token=tempo), {}
    with pytest.raises(ErroFonte, match="inválido ou prestes a vencer") as e:
        await _rodar(FonteCemaden(_ctx(origem, memoria, CEMADEN_UFS="RJ")))
    assert "token" not in memoria and TOKEN not in str(e.value)


async def test_token_recusado_renova_uma_vez(relogio):
    origem, memoria = Origem(), {}
    await _rodar(FonteCemaden(_ctx(origem, memoria, CEMADEN_UFS="RJ")))     # token 1 na memória
    origem.recusar = {TOKEN}
    f = FonteCemaden(_ctx(origem, memoria, CEMADEN_UFS="RJ,SP"))
    est, lei = await _rodar(f)
    assert origem.posts == 2 and memoria["token"]["valor"] == "TOKEN-NOVO"
    assert [t for _, t in origem.gets[-3:]] == [TOKEN, "TOKEN-NOVO", "TOKEN-NOVO"]   # RJ repetida, SP já com o novo
    assert {e.codigo for e in est} == {"330045", "330455", "355030"} and lei


async def test_token_recusado_duas_vezes_falha(relogio):
    origem, memoria = Origem(), {}
    origem.recusar = {TOKEN, "TOKEN-NOVO"}
    with pytest.raises(ErroAutenticacao) as e:
        await _rodar(FonteCemaden(_ctx(origem, memoria, CEMADEN_UFS="RJ")))
    assert origem.posts == 2 and len(origem.gets) == 2   # uma renovação, uma repetição
    assert not any(s in str(e.value) for s in SEGREDOS)


async def test_renovacao_e_unica_por_execucao(relogio):
    origem = Origem()
    origem.recusar_uf = {"SP"}   # SP recusa qualquer token; RJ vem antes e consome a única renovação
    origem.recusar = {TOKEN}
    with pytest.raises(ErroAutenticacao):
        await _rodar(FonteCemaden(_ctx(origem, {}, CEMADEN_UFS="RJ,SP")))
    assert origem.posts == 2   # inicial + a renovação de RJ; SP não renova de novo


async def test_senha_errada_sem_segredos(relogio, caplog):
    origem = Origem(post_status=401)
    with capture_logs() as logs, caplog.at_level("DEBUG"):
        with pytest.raises(ErroAutenticacao) as e:
            await _rodar(FonteCemaden(_ctx(origem, {})))
    assert origem.gets == [] and "sgaa.cemaden.gov.br" in str(e.value)
    for t in (repr(logs), caplog.text, str(e.value)):
        assert not any(s in t for s in SEGREDOS)


async def test_credencial_ausente_nao_faz_requisicao():
    origem = Origem()
    ctx = _ctx(origem, {})
    ctx.env = {}
    with pytest.raises(ErroAutenticacao):
        await _rodar(FonteCemaden(ctx))
    assert origem.posts == 0 and origem.gets == []


async def test_sgaa_resposta_invalida(relogio):
    def handler(req):
        return httpx.Response(200, content=b"<html>" + SENHA.encode())
    o = Origem()
    o.handler = handler
    with pytest.raises(ContratoQuebrado) as e:
        await _rodar(FonteCemaden(_ctx(o, {}, CEMADEN_UFS="RJ")))
    assert SENHA not in str(e.value)


# ---- 1.2 dados -------------------------------------------------------------------------------------------------

async def test_seis_leituras_na_hora(relogio):
    est, lei = await _rodar(FonteCemaden(_ctx(Origem(), {}, CEMADEN_UFS="RJ")))
    agora = datetime(2026, 10, 21, 13, 0, tzinfo=timezone.utc)
    obs = {(o.codigo_estacao, o.hora_utc.hour): o for o in normalizar(lei, agora)}
    o = obs[("330045", 11)]
    assert o.valores["chuva_mm"] == 2.4 and o.qualidade == "ok" and o.completa
    # 12:00 cai na hora 11; as duas de 12:00 repetidas contam uma vez
    assert [l for l in lei if l.codigo_estacao == "330045" and "chuva_mm" in l.valores].__len__() == 6
    assert obs[("330045", 11)].valores["temperatura_c"] == 27.5 and obs[("330045", 11)].valores["umidade_pct"] == 80.0
    assert not any(l.acumulado_60min for l in lei)


async def test_estacoes_e_descartes(relogio):
    est, lei = await _rodar(FonteCemaden(_ctx(Origem(), {}, CEMADEN_UFS="RJ")))
    por = {e.codigo: e for e in est}
    assert set(por) == {"330045", "330455"}   # valor ruim, data ruim e sensor 240 não criam estação
    assert por["330045"].lat == -22.98 and por["330045"].lon == -43.41 and por["330045"].tipo == "pluviometrica"
    assert por["330045"].uf == "RJ" and por["330045"].municipio == "Rio de Janeiro"
    assert por["330455"].lat is None and por["330455"].lon is None   # (0,0)
    assert all(l.instante.tzinfo is not None for l in lei)
    assert not any(l.valores.get("chuva_mm") == 1.2 for l in lei)   # intensidade (240) ignorada


async def test_uma_requisicao_por_uf_por_execucao(relogio):
    origem = Origem()
    f = FonteCemaden(_ctx(origem, {}, CEMADEN_UFS="RJ,SP"))
    await _rodar(f)
    assert sorted(u for u, _ in origem.gets) == ["RJ", "SP"] and origem.posts == 1


async def test_uf_fora_da_configuracao(relogio):
    origem = Origem()
    est, _ = await _rodar(FonteCemaden(_ctx(origem, {}, CEMADEN_UFS=" rj , SP,rj")))
    assert sorted(u for u, _ in origem.gets) == ["RJ", "SP"]
    assert {e.uf for e in est} == {"RJ", "SP"}


async def test_vazio_consulta_todas_as_ufs(relogio):
    origem = Origem()
    await _rodar(FonteCemaden(_ctx(origem, {})))
    assert [u for u, _ in origem.gets] == list(cemaden.UFS) and len(cemaden.UFS) == 27


def test_uf_desconhecida_e_erro_de_configuracao():
    with pytest.raises(ErroFonte, match="UF desconhecida"):
        FonteCemaden(_ctx(Origem(), {}, CEMADEN_UFS="RJ,XX"))


async def test_uf_com_erro_degrada(relogio):
    ctx = _ctx(Origem(dados={"RJ": _json("cemaden_rj.json"), "SP": 500}), {}, CEMADEN_UFS="RJ,SP")
    est, lei = await _rodar(FonteCemaden(ctx))
    assert {e.codigo for e in est} == {"330045", "330455"} and lei
    assert ctx.degradado and "1 de 2" in ctx.degradado


async def test_todas_as_ufs_com_erro_falha(relogio):
    ctx = _ctx(Origem(dados={"RJ": 500, "SP": 500}), {}, CEMADEN_UFS="RJ,SP")
    with pytest.raises(ErroFonte, match="2 de 2"):
        await _rodar(FonteCemaden(ctx))


@pytest.mark.parametrize("corpo", [{"aviso": "x"}, "texto", None])
async def test_resposta_que_nao_e_lista_quebra_contrato(relogio, corpo):
    with pytest.raises(ContratoQuebrado):
        await _rodar(FonteCemaden(_ctx(Origem(dados={"RJ": corpo}), {}, CEMADEN_UFS="RJ")))


async def test_resposta_vazia_e_valida_sem_registros(relogio):
    est, lei = await _rodar(FonteCemaden(_ctx(Origem(dados={"RJ": [], "SP": []}), {}, CEMADEN_UFS="RJ,SP")))
    assert est == [] and lei == []


def _reg(**kw):
    return {"codestacao": "1", "nome": "E", "latitude": -22.9, "longitude": -43.2, "uf": "RJ", "cidade": "C",
            "datahora": "2026-10-21 12:00:00", "id_sensor": 10, "valor": 1.0, **kw}


@pytest.mark.parametrize("sensor,esperado", [(10, True), ("10", True), (" 10 ", True), ("1_0", False), ("١٠", False),
                                              ("²", False), (10.0, False), (True, False), (None, False), ([10], False),
                                              ("-10", False), ("", False)])
async def test_id_sensor_valida_tipo_e_ascii(relogio, sensor, esperado):
    dados = {"RJ": [_reg(), _reg(id_sensor=sensor, datahora="2026-10-21 12:10:00")]}
    _, lei = await _rodar(FonteCemaden(_ctx(Origem(dados=dados), {}, CEMADEN_UFS="RJ")))
    assert len(lei) == (2 if esperado else 1)


async def test_descartes_geram_um_unico_log_por_execucao(relogio):
    dados = {"RJ": [_reg(), 1, _reg(id_sensor=[1]), _reg(datahora="x"), _reg(codestacao=""), _reg(valor="abc"),
                    _reg(id_sensor=240)],
             "SP": [_reg(), _reg(id_sensor=None), _reg(id_sensor=None)]}
    with capture_logs() as logs:
        await _rodar(FonteCemaden(_ctx(Origem(dados=dados), {}, CEMADEN_UFS="RJ,SP")))
    [l] = [e for e in logs if e["event"] == "cemaden_registros_descartados"]
    assert (l["registro"], l["id_sensor"], l["datahora"], l["codestacao"], l["valor"], l["sensor_ignorado"]) == (1, 3, 1, 1, 1, 1)


async def test_sem_descartes_nao_loga(relogio):
    with capture_logs() as logs:
        await _rodar(FonteCemaden(_ctx(Origem(dados={"RJ": [_reg()]}), {}, CEMADEN_UFS="RJ")))
    assert not [e for e in logs if e["event"] == "cemaden_registros_descartados"]


@pytest.mark.parametrize("registros", [[1, "x", None], [{"id_sensor": 10}], [_reg(id_sensor="x", datahora=None, codestacao=None)]])
async def test_uf_sem_nenhum_registro_valido_quebra_o_contrato(relogio, registros):
    with pytest.raises(ContratoQuebrado, match="nenhum registro"):
        await _rodar(FonteCemaden(_ctx(Origem(dados={"RJ": [_reg()], "SP": registros}), {}, CEMADEN_UFS="RJ,SP")))


async def test_uf_so_com_sensor_ignorado_ou_valor_ruim_nao_quebra_o_contrato(relogio):
    dados = {"RJ": [_reg(id_sensor=240), _reg(valor="abc")]}
    est, lei = await _rodar(FonteCemaden(_ctx(Origem(dados=dados), {}, CEMADEN_UFS="RJ")))
    assert est == [] and lei == []


# ---- rodízio de UFs pelo cursor ----------------------------------------------------------------------------------

async def test_rodizio_comeca_na_uf_seguinte_a_ultima_concluida(relogio):
    origem = Origem(dados={})
    ctx = _ctx(origem, {}, CEMADEN_UFS="AC,RJ,SP,TO")
    ctx.cursor["ultima"] = "RJ"
    await _rodar(FonteCemaden(ctx))
    assert [u for u, _ in origem.gets] == ["SP", "TO", "AC", "RJ"] and ctx.cursor == {"ultima": "RJ"}


@pytest.mark.parametrize("ultima", [None, "XX", 3, "TO"])
async def test_cursor_ausente_ou_invalido_recomeca_do_inicio(relogio, ultima):
    origem = Origem(dados={})
    ctx = _ctx(origem, {}, CEMADEN_UFS="AC,RJ,SP")
    if ultima is not None:
        ctx.cursor["ultima"] = ultima
    await _rodar(FonteCemaden(ctx))
    assert [u for u, _ in origem.gets] == ["AC", "RJ", "SP"]


async def test_uf_com_erro_tambem_avanca_o_cursor(relogio):
    ctx = _ctx(Origem(dados={"RJ": _json("cemaden_rj.json"), "SP": 500}), {}, CEMADEN_UFS="RJ,SP")
    await _rodar(FonteCemaden(ctx))
    assert ctx.cursor == {"ultima": "SP"}


async def test_prazo_esgotado_guarda_onde_parou(relogio):
    import asyncio
    origem = Origem(dados={})
    ctx = _ctx(origem, {}, CEMADEN_UFS="AC,RJ,SP")
    ctx.prazo = asyncio.get_running_loop().time() + 0.0
    await _rodar(FonteCemaden(ctx))
    assert origem.gets == [] and ctx.cursor == {}                       # nada tentado: o cursor não anda
    ctx = _ctx(origem, {}, CEMADEN_UFS="AC,RJ,SP")
    ctx.cursor["ultima"] = "AC"
    await _rodar(FonteCemaden(ctx))
    assert [u for u, _ in origem.gets] == ["RJ", "SP", "AC"]


async def test_autenticacao_recusada_nao_avanca_o_cursor(relogio):
    origem = Origem(dados={})
    origem.recusar_uf = {"RJ"}
    ctx = _ctx(origem, {}, CEMADEN_UFS="AC,RJ,SP")
    with pytest.raises(ErroAutenticacao):
        await _rodar(FonteCemaden(ctx))
    assert ctx.cursor == {"ultima": "AC"}


# ---- 1.1 pelo Executor (banco): senha errada sem segredos em lugar nenhum --------------------------------------

async def test_senha_errada_pelo_executor(sm, relogio, caplog):
    cfg = {c.id: c for c in carregar_registro({**ENV, "CEMADEN_UFS": "RJ"})}["cemaden"]
    origem = Origem(post_status=401)
    ex = Executor(sm, gravar=GravarFalso(), agora=Relogio(T0), cb_limite=5, cb_pausa_min=15, janela_horas=6)
    with capture_logs() as logs, caplog.at_level("DEBUG"):
        assert await ex.executar(cfg, origem.cliente(), memoria={}) == "falha"
    async with sm() as s:
        erro = (await s.execute(text("SELECT erro FROM clima.coleta_execucao WHERE fonte = 'cemaden'"))).scalar_one()
        outbox = (await s.execute(text("SELECT envelope::text FROM clima.outbox"))).scalars().all()
        estado = (await s.execute(text("SELECT status FROM clima.fonte_estado WHERE fonte = 'cemaden'"))).scalar_one()
    assert estado == "falha" and "ErroAutenticacao" in erro and "sgaa.cemaden.gov.br" in erro
    assert any(e.get("event") == "falha_autenticacao" for e in logs)
    for t in (erro, " ".join(outbox), repr(logs), caplog.text):
        assert not any(s in t for s in SEGREDOS)
