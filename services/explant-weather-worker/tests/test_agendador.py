"""Execução de fonte, circuit breaker, credenciais e saúde (tarefa 2.4). Banco real (TESTE_WEATHER_PG_DSN);
origem HTTP e relógio falsos; `gravar_coleta` real só no cenário "Execução bem-sucedida"."""
import asyncio
import json
import pathlib
from datetime import datetime, timedelta, timezone

import httpx
import pytest
from sqlalchemy import text
from structlog.testing import capture_logs

from app.agendador import Agendador, Executor
from app.fontes.base import ErroFonte
from app.http import ClienteHttp
from app.persistencia import ResultadoGravacao
from app.registro import ConfigFonte, carregar_registro
from explant_shared.contratos import PayloadSaudeFonte, validar

pytestmark = pytest.mark.integracao

XML = (pathlib.Path(__file__).parent / "fixtures" / "alertario.xml").read_bytes()
T0 = datetime(2026, 12, 14, 16, 0, tzinfo=timezone.utc)   # a fixture tem leituras de 13:40 UTC, dentro da janela de 6 h
SEGREDO = "SEGREDO123"
URL = f"https://alertario.test/Chuvas.xml?token={SEGREDO}"


class Relogio:
    def __init__(self, t=T0):
        self.t = t

    def __call__(self):
        return self.t

    def avancar(self, **kw):
        self.t += timedelta(**kw)


class Origem:
    """Transporte HTTP falso: conta requisições e responde conforme `respostas` (lista) ou `padrao`."""

    def __init__(self, padrao=200, corpo=XML):
        self.padrao, self.corpo = padrao, corpo
        self.fila: list[int] = []
        self.requisicoes = 0

    def _responder(self, request: httpx.Request) -> httpx.Response:
        self.requisicoes += 1
        status = self.fila.pop(0) if self.fila else self.padrao
        return httpx.Response(status, content=self.corpo if status == 200 else b"erro")

    def cliente(self, tentativas=1) -> ClienteHttp:
        async def sem_espera(_):
            return None
        return ClienteHttp("alertario", 100.0, dormir=sem_espera, tentativas=tentativas,
                           transport=httpx.MockTransport(self._responder))


class GravarFalso:
    def __init__(self, gravadas=3):
        self.chamadas = 0
        self.gravadas = gravadas

    async def __call__(self, sm, fonte, estacoes, leituras, agora, correlation_id=None):
        self.chamadas += 1
        self.leituras = leituras
        return ResultadoGravacao(estacoes_novas=0, gravadas=self.gravadas, publicadas=self.gravadas)


def _cfg(**mudar) -> ConfigFonte:
    cfg = {c.id: c for c in carregar_registro({"ALERTARIO_URL": URL})}["alertario"]   # por id (P6)
    return ConfigFonte(**{**cfg.__dict__, **mudar})


def _executor(sm, relogio, gravar=None, **kw):
    return Executor(sm, gravar=gravar or GravarFalso(), agora=relogio, cb_limite=5, cb_pausa_min=15,
                    janela_horas=6, **kw)


async def _saude(sm):
    """Payloads `weather.source.health` da outbox, na ordem."""
    async with sm() as s:
        linhas = (await s.execute(text(
            "SELECT envelope FROM clima.outbox WHERE routing_key = 'weather.source.health' ORDER BY id"))).scalars().all()
    saida = []
    for env in linhas:
        _, payload = validar(json.dumps(env))
        assert isinstance(payload, PayloadSaudeFonte)
        saida.append(payload)
    return saida


async def _estado(sm):
    async with sm() as s:
        return (await s.execute(text(
            "SELECT falhas_consecutivas, pausa_ate, status, ultimo_sucesso FROM clima.fonte_estado WHERE fonte = 'alertario'"
        ))).one()


# ---- Fonte desabilitada / Saúde de fonte desabilitada -----------------------------------------------------

async def test_fonte_desabilitada_nao_faz_requisicao(sm):
    origem = Origem()
    cfg = _cfg(habilitada=False)
    executor = _executor(sm, Relogio())
    agendador = Agendador(executor, [cfg], cliente_fabrica=lambda c: origem.cliente())
    agendador.iniciar()
    try:
        await asyncio.sleep(0.3)
        assert agendador._sched.get_jobs() == []
        assert await executor.executar(cfg, origem.cliente()) is None
    finally:
        await agendador.parar()
    assert origem.requisicoes == 0


async def test_saude_de_fonte_desabilitada_na_partida(sm):
    origem = Origem()
    executor = _executor(sm, Relogio())
    assert await executor.partida(_cfg(habilitada=False)) == "desabilitada"
    [saude] = await _saude(sm)
    assert (saude.fonte, saude.habilitada, saude.status, saude.execucao) == ("alertario", False, "desabilitada", None)
    assert (await _estado(sm)).status == "desabilitada"
    assert origem.requisicoes == 0


# ---- Token vazio ------------------------------------------------------------------------------------------

async def test_token_vazio_fica_sem_credencial_e_nao_requisita(sm):
    origem = Origem()
    cfg = _cfg(requer_credencial=True, credencial_presente=False)
    executor = _executor(sm, Relogio())
    assert await executor.partida(cfg) == "sem_credencial"
    assert await executor.executar(cfg, origem.cliente()) == "sem_credencial"
    saudes = await _saude(sm)
    assert [s.status for s in saudes] == ["sem_credencial", "sem_credencial"]
    assert all(s.habilitada for s in saudes)
    assert origem.requisicoes == 0
    agendador = Agendador(executor, [cfg], cliente_fabrica=lambda c: origem.cliente())
    agendador.iniciar()
    try:
        assert agendador._sched.get_jobs() == []   # nem agendada
    finally:
        await agendador.parar()


# ---- Erro de autenticação ---------------------------------------------------------------------------------

async def test_erro_de_autenticacao_sem_retentativa_e_sem_vazar_credencial(sm):
    origem = Origem(padrao=401)
    executor = _executor(sm, Relogio())
    with capture_logs() as logs:
        status = await executor.executar(_cfg(), origem.cliente(tentativas=3))
    assert status == "falha"
    assert origem.requisicoes == 1                       # 401 não é retentado
    falha = [e for e in logs if e["event"] == "falha_autenticacao"]
    assert len(falha) == 1
    assert SEGREDO not in json.dumps(logs, default=str)
    async with sm() as s:
        linha = (await s.execute(text("SELECT status, erros, erro, requisicoes FROM clima.coleta_execucao"))).one()
        envelopes = (await s.execute(text("SELECT envelope::text FROM clima.outbox"))).scalars().all()
    assert (linha.status, linha.erros, linha.requisicoes) == ("erro", 1, 1)
    assert SEGREDO not in linha.erro and not any(SEGREDO in e for e in envelopes)
    assert (await _estado(sm)).falhas_consecutivas == 1


# ---- Origem fora do ar (circuit breaker) --------------------------------------------------------------------

async def test_circuit_breaker_pausa_e_retoma(sm):
    origem = Origem(padrao=503)
    relogio = Relogio()
    executor = _executor(sm, relogio)
    cfg, cliente = _cfg(), origem.cliente()
    status = []
    for _ in range(5):
        status.append(await executor.executar(cfg, cliente))
        relogio.avancar(minutes=15)
    # a 5ª falha pausa: a pausa começou no fim da 5ª execução, 15 min antes do relógio atual
    assert status == ["falha"] * 4 + ["degradada"]
    estado = await _estado(sm)
    assert (estado.falhas_consecutivas, estado.status) == (5, "degradada")
    assert estado.pausa_ate == T0 + timedelta(minutes=4 * 15 + 15)

    # dentro da pausa: nada é requisitado e nada é publicado
    relogio.t = estado.pausa_ate - timedelta(minutes=1)
    antes = origem.requisicoes
    assert await executor.executar(cfg, cliente) is None
    assert origem.requisicoes == antes and len(await _saude(sm)) == 5

    # depois da pausa a coleta retoma sozinha e zera a contagem
    origem.padrao = 200
    relogio.t = estado.pausa_ate + timedelta(seconds=1)
    assert await executor.executar(cfg, cliente) == "ok"
    estado = await _estado(sm)
    assert (estado.falhas_consecutivas, estado.pausa_ate, estado.status) == (0, None, "ok")
    assert [s.status for s in await _saude(sm)] == ["falha"] * 4 + ["degradada", "ok"]


async def test_falha_recuperada_por_retentativa_nao_conta(sm):
    origem = Origem()
    origem.fila = [503]                                   # a 1ª tentativa falha, a 2ª funciona
    executor = _executor(sm, Relogio())
    assert await executor.executar(_cfg(), origem.cliente(tentativas=2)) == "ok"
    assert (await _estado(sm)).falhas_consecutivas == 0


async def test_estado_sobrevive_a_reinicio(sm):
    origem = Origem(padrao=503)
    relogio = Relogio()
    cfg = _cfg()
    for _ in range(5):
        await _executor(sm, relogio).executar(cfg, origem.cliente())   # executor novo a cada vez
    antes = origem.requisicoes
    assert await _executor(sm, relogio).executar(cfg, origem.cliente()) is None
    assert origem.requisicoes == antes


# ---- Execução bem-sucedida --------------------------------------------------------------------------------

async def test_execucao_bem_sucedida_grava_e_publica_saude_ok(sm):
    from app.persistencia import gravar_coleta
    origem = Origem()
    relogio = Relogio()
    executor = Executor(sm, gravar=gravar_coleta, agora=relogio, cb_limite=5, cb_pausa_min=15, janela_horas=6)
    assert await executor.executar(_cfg(), origem.cliente()) == "ok"
    assert origem.requisicoes == 1                        # estações e leituras saem do mesmo snapshot
    [saude] = await _saude(sm)
    assert (saude.fonte, saude.habilitada, saude.status) == ("alertario", True, "ok")
    assert saude.ultimo_sucesso == T0
    assert (saude.execucao.requisicoes, saude.execucao.erros) == (1, 0) and saude.execucao.gravadas > 0
    async with sm() as s:
        obs = (await s.execute(text("SELECT count(*) FROM clima.observacao"))).scalar_one()
        linha = (await s.execute(text("SELECT status, gravadas, requisicoes, fim FROM clima.coleta_execucao"))).one()
        tipos = (await s.execute(text("SELECT routing_key FROM clima.outbox ORDER BY id"))).scalars().all()
    assert obs == saude.execucao.gravadas == linha.gravadas
    assert (linha.status, linha.requisicoes) == ("ok", 1) and linha.fim is not None
    assert tipos[-1] == "weather.source.health" and "weather.observation.collected" in tipos
    assert (await _estado(sm)).ultimo_sucesso == T0


async def test_xml_invalido_conta_como_erro(sm):
    origem = Origem(corpo=b"<html/>")
    assert await _executor(sm, Relogio()).executar(_cfg(), origem.cliente()) == "falha"
    async with sm() as s:
        assert "ContratoQuebrado" in (await s.execute(text("SELECT erro FROM clima.coleta_execucao"))).scalar_one()


async def test_primeira_execucao_imediata_e_um_job_por_fonte(sm):
    origem = Origem()
    gravar = GravarFalso()
    executor = _executor(sm, Relogio(), gravar=gravar)
    agendador = Agendador(executor, [_cfg()], cliente_fabrica=lambda c: origem.cliente())
    agendador.iniciar()
    try:
        [job] = agendador._sched.get_jobs()
        assert (job.id, job.max_instances, job.coalesce) == ("alertario", 1, True)
        for _ in range(50):
            if gravar.chamadas:
                break
            await asyncio.sleep(0.1)
    finally:
        await agendador.parar()
    assert gravar.chamadas == 1 and origem.requisicoes == 1


# ---- limites inválidos, reaper, trava de partida e janela ---------------------------------------------------

@pytest.mark.parametrize("campo", ["cb_limite", "cb_pausa_min", "janela_horas"])
def test_zero_nao_vira_padrao_silencioso(campo):
    base = dict(cb_limite=5, cb_pausa_min=15, janela_horas=6)
    with pytest.raises(ValueError, match="inteiro >= 1"):
        Executor(None, **{**base, campo: 0})


@pytest.mark.parametrize("nome,var", [("cb_limite", "WEATHER_CB_LIMITE"), ("cb_pausa_min", "WEATHER_CB_PAUSA_MIN"),
                                      ("janela_horas", "WEATHER_JANELA_HORAS")])
def test_zero_no_ambiente_falha_na_partida(monkeypatch, nome, var):
    monkeypatch.setenv(var, "0")
    with pytest.raises(ValueError, match=var):
        Executor(None)
    monkeypatch.setenv(var, "")        # vazio = não configurado: padrão
    Executor(None)


async def _presa(sm, minutos_atras: int, fonte="alertario"):
    async with sm.begin() as s:
        await s.execute(text("INSERT INTO clima.coleta_execucao (fonte, inicio) VALUES (:f, :i)"),
                        {"f": fonte, "i": T0 - timedelta(minutes=minutos_atras)})


async def test_reaper_fecha_execucao_presa_e_conta_no_breaker(sm):
    for _ in range(2):
        await _presa(sm, 60)
    executor = _executor(sm, Relogio())
    assert await executor.partida(_cfg()) is None
    async with sm() as s:
        linhas = (await s.execute(text("SELECT status, erros, erro, fim FROM clima.coleta_execucao"))).all()
    assert [(l.status, l.erros, l.fim) for l in linhas] == [("erro", 1, T0)] * 2
    assert "interrompida" in linhas[0].erro
    estado = await _estado(sm)
    assert (estado.falhas_consecutivas, estado.pausa_ate, estado.status) == (2, None, "falha")
    assert [s.status for s in await _saude(sm)] == ["falha"]


async def test_reaper_em_crash_loop_aciona_o_breaker(sm):
    for _ in range(5):
        await _presa(sm, 60)
    await _executor(sm, Relogio()).partida(_cfg())
    estado = await _estado(sm)
    assert (estado.falhas_consecutivas, estado.status) == (5, "degradada")
    assert estado.pausa_ate == T0 + timedelta(minutes=15)
    # com a pausa persistida, nem a coleta da partida requisita
    origem = Origem()
    assert await _executor(sm, Relogio()).executar(_cfg(), origem.cliente(), na_partida=True) is None
    assert origem.requisicoes == 0


async def test_sem_execucao_presa_o_reaper_nao_publica(sm):
    await _executor(sm, Relogio()).partida(_cfg())
    assert await _saude(sm) == []


async def test_nao_coleta_na_partida_se_a_ultima_execucao_e_recente(sm):
    await _presa(sm, 2)                                   # começou há 2 min (< 5)
    origem = Origem()
    executor = _executor(sm, Relogio())
    await executor.partida(_cfg())                        # o reaper fecha a presa, o início continua recente
    assert await executor.executar(_cfg(), origem.cliente(), na_partida=True) is None
    assert origem.requisicoes == 0
    # execução comum (cron) não tem a trava
    assert await executor.executar(_cfg(), origem.cliente()) == "ok"
    assert origem.requisicoes == 1


async def test_coleta_na_partida_com_ultima_execucao_antiga_ou_inexistente(sm):
    origem = Origem()
    assert await _executor(sm, Relogio()).executar(_cfg(), origem.cliente(), na_partida=True) == "ok"
    relogio = Relogio(T0 + timedelta(minutes=5))          # a anterior começou há exatamente 5 min
    assert await _executor(sm, relogio).executar(_cfg(), origem.cliente(), na_partida=True) == "ok"


async def test_agendador_aplica_a_trava_so_na_primeira_execucao(sm):
    await _presa(sm, 1)
    origem = Origem()
    gravar = GravarFalso()
    executor = _executor(sm, Relogio(), gravar=gravar)
    agendador = Agendador(executor, [_cfg()], cliente_fabrica=lambda c: origem.cliente())
    agendador.iniciar()
    try:
        await asyncio.sleep(0.5)
        assert origem.requisicoes == 0 and gravar.chamadas == 0
        await agendador._rodar(_cfg())                    # a próxima (cron) coleta normalmente
    finally:
        await agendador.parar()
    assert origem.requisicoes == 1 and gravar.chamadas == 1


async def test_leituras_fora_da_janela_sao_descartadas_antes_de_gravar(sm):
    from app.fontes.base import LeituraBruta

    class FonteFalsa:
        async def estacoes(self):
            return []

        async def coletar(self, janela):
            f = lambda dt: LeituraBruta("1", dt, {"chuva_mm": 1.0}, True)  # noqa: E731
            return [f(T0 - timedelta(hours=6, minutes=1)), f(T0 - timedelta(hours=6)), f(T0),
                    f(T0 + timedelta(minutes=10)), f(T0 + timedelta(minutes=11)),
                    f(datetime(2024, 3, 1, tzinfo=timezone.utc))]

    cfg = _cfg()
    cfg = ConfigFonte(**{**cfg.__dict__, "construir": lambda ctx: FonteFalsa()})
    gravar = GravarFalso()
    with capture_logs() as logs:
        assert await _executor(sm, Relogio(), gravar=gravar).executar(cfg, Origem().cliente()) == "ok"
    assert [l.instante for l in gravar.leituras] == [T0 - timedelta(hours=6), T0, T0 + timedelta(minutes=10)]
    [aviso] = [e for e in logs if e["event"] == "leituras_fora_da_janela"]
    assert (aviso["descartadas"], aviso["mantidas"]) == (3, 3)


async def test_dado_antigo_da_origem_nao_cria_particao(sm):
    from app.fontes.base import LeituraBruta
    from app.persistencia import gravar_coleta

    class FonteVelha:
        async def estacoes(self):
            return []

        async def coletar(self, janela):
            return [LeituraBruta("1", datetime(2020, 5, 1, 12, tzinfo=timezone.utc), {"chuva_mm": 1.0}, True)]

    cfg = ConfigFonte(**{**_cfg().__dict__, "construir": lambda ctx: FonteVelha()})
    executor = Executor(sm, gravar=gravar_coleta, agora=Relogio(), cb_limite=5, cb_pausa_min=15, janela_horas=6)
    assert await executor.executar(cfg, Origem().cliente()) == "ok"
    async with sm() as s:
        assert (await s.execute(text("SELECT to_regclass('clima.observacao_p202005') IS NULL"))).scalar_one()
        assert (await s.execute(text("SELECT count(*) FROM clima.leitura_bruta_aux"))).scalar_one() == 0


# ---- estado da fonte entre execuções (P2) --------------------------------------------------------------------

def _cfg_fonte(coletar) -> ConfigFonte:
    """Fonte falsa: `coletar(ctx)` (corrotina) devolve as leituras; `ctx` é o Contexto da execução."""
    class Falsa:
        id = "alertario"
        requer_credencial = False

        def __init__(self, ctx):
            self.ctx = ctx

        async def estacoes(self):
            return []

        async def coletar(self, janela):
            return await coletar(self.ctx)
    return _cfg(construir=Falsa)


async def _cursor(sm):
    async with sm() as s:
        bruto = (await s.execute(text("SELECT cursor::text FROM clima.fonte_estado WHERE fonte = 'alertario'"))).scalar_one()
    return json.loads(bruto)


async def test_cursor_preservado_apos_erro(sm):
    vistos = []

    async def coletar(ctx):
        vistos.append(dict(ctx.cursor))
        if not ctx.cursor:
            ctx.cursor["estacao"] = 100
        elif ctx.cursor["estacao"] == 100:
            ctx.cursor["estacao"] = 140
            raise ErroFonte("estação 141 fora do ar")
        return []

    cfg, executor = _cfg_fonte(coletar), _executor(sm, Relogio())
    assert await executor.executar(cfg, Origem().cliente()) == "ok"
    assert await executor.executar(cfg, Origem().cliente()) == "falha"
    assert await _cursor(sm) == {"estacao": 140}
    await executor.executar(cfg, Origem().cliente())
    assert vistos == [{}, {"estacao": 100}, {"estacao": 140}]


async def test_falha_ao_gravar_nao_avanca_o_cursor(sm):
    alvo = [100]

    async def coletar(ctx):
        ctx.cursor["estacao"] = alvo[0]
        return []

    class GravarQuebrado:
        async def __call__(self, *a, **kw):
            raise RuntimeError("banco indisponível")

    cfg, relogio = _cfg_fonte(coletar), Relogio()
    assert await _executor(sm, relogio).executar(cfg, Origem().cliente()) == "ok"
    alvo[0] = 140
    assert await _executor(sm, relogio, gravar=GravarQuebrado()).executar(cfg, Origem().cliente()) == "falha"
    assert await _cursor(sm) == {"estacao": 100}
    async with sm() as s:
        assert (await s.execute(text("SELECT status FROM clima.coleta_execucao ORDER BY id DESC LIMIT 1"))).scalar_one() == "erro"
    assert await _executor(sm, relogio).cursor("alertario") == {"estacao": 100}


async def test_memoria_fica_fora_do_banco_e_e_por_fonte(sm):
    TOKEN = "TOKEN-DA-MEMORIA-123"
    vistos = []

    async def coletar(ctx):
        vistos.append(dict(ctx.memoria))
        ctx.memoria.setdefault("token", TOKEN)
        ctx.cursor["n"] = ctx.cursor.get("n", 0) + 1
        return []

    cfg = _cfg_fonte(coletar)
    executor = _executor(sm, Relogio())
    agendador = Agendador(executor, [cfg], cliente_fabrica=lambda c: Origem().cliente())
    agendador.iniciar(executar_na_partida=False)
    try:
        await agendador._rodar(cfg)
        await agendador._rodar(cfg)                       # o mesmo dicionário vive entre as execuções
        assert agendador._memorias["alertario"] == {"token": TOKEN}
    finally:
        await agendador.parar()
    assert vistos == [{}, {"token": TOKEN}]
    async with sm() as s:
        dump = (await s.execute(text(
            "SELECT coalesce(string_agg(t::text, ' '), '') FROM ("
            " SELECT cursor::text FROM clima.fonte_estado UNION ALL SELECT envelope::text FROM clima.outbox"
            " UNION ALL SELECT concat_ws(' ', status, erro) FROM clima.coleta_execucao) x(t)"))).scalar_one()
    assert TOKEN not in dump
    # o worker reinicia: memória nova, sem o token
    await executor.executar(cfg, Origem().cliente(), memoria=None)
    assert vistos[-1] == {}


async def test_estado_grande_demais_e_erro_e_mantem_o_anterior(sm):
    grande = [False]

    async def coletar(ctx):
        ctx.cursor["estacao"] = 100
        if grande[0]:
            ctx.cursor["lixo"] = "x" * (2 * 1024 * 1024)
        return []

    cfg, relogio, gravar = _cfg_fonte(coletar), Relogio(), GravarFalso()
    executor = _executor(sm, relogio, gravar=gravar)
    assert await executor.executar(cfg, Origem().cliente()) == "ok"
    grande[0] = True
    assert await executor.executar(cfg, Origem().cliente()) == "falha"
    assert gravar.chamadas == 1                           # nada foi gravado na execução com estado grande
    assert await _cursor(sm) == {"estacao": 100}
    async with sm() as s:
        erro = (await s.execute(text("SELECT erro FROM clima.coleta_execucao ORDER BY id DESC LIMIT 1"))).scalar_one()
    assert "1 MB" in erro


@pytest.mark.parametrize("cursor", [{"a": "x\x00y"}, {"x\x00": 1}, {"a": ["\x00"]}])
def test_serializar_cursor_rejeita_nul(cursor):
    from app.agendador import serializar_cursor
    with pytest.raises(ErroFonte, match="NUL"):
        serializar_cursor(cursor)


def test_serializar_cursor_aceita_barra_invertida_literal():
    from app.agendador import serializar_cursor
    assert json.loads(serializar_cursor({"a": "\\u0000"})) == {"a": "\\u0000"}   # texto `\u0000`, não NUL


def test_serializar_cursor_excecoes_inesperadas_viram_erro_fonte():
    from app.agendador import serializar_cursor
    recursivo: dict = {}
    recursivo["eu"] = recursivo
    for cursor in ({"s": "\ud800"}, recursivo):     # surrogate solto (UnicodeEncodeError) e referência circular
        with pytest.raises(ErroFonte, match="serializável"):
            serializar_cursor(cursor)
    with pytest.raises(ErroFonte, match="objeto"):
        serializar_cursor([1])


@pytest.mark.parametrize("ruim", ["\x00", "\ud800", [1], None])
async def test_cursor_invalido_mantem_o_anterior_e_registra_erro(sm, ruim):
    ruim_ao_fim = [False]

    async def coletar(ctx):
        if ruim_ao_fim[0]:
            if isinstance(ruim, str):
                ctx.cursor["lixo"] = ruim
            else:
                ctx.cursor = ruim          # reatribuição para tipo não-objeto
        else:
            ctx.cursor["estacao"] = 100
        return []

    cfg, executor = _cfg_fonte(coletar), _executor(sm, Relogio())
    assert await executor.executar(cfg, Origem().cliente()) == "ok"
    ruim_ao_fim[0] = True
    assert await executor.executar(cfg, Origem().cliente()) == "falha"
    assert await _cursor(sm) == {"estacao": 100}
    async with sm() as s:
        linha = (await s.execute(text("SELECT status, erro FROM clima.coleta_execucao ORDER BY id DESC LIMIT 1"))).one()
    assert linha.status == "erro" and linha.erro


async def test_falha_ao_gravar_estado_nao_deixa_execucao_em_andamento(sm):
    """A 1ª transação final falha (NUL no motivo não é o caso: simulamos erro de banco no estado); a 2ª fecha como erro."""
    import app.agendador as ag

    async def coletar(ctx):
        ctx.cursor["estacao"] = 7
        return []

    chamadas = []
    original = ag.Executor._gravar_estado

    async def quebrado(sessao, fonte, agora, status, estado, cursor=None):
        chamadas.append(cursor)
        if len(chamadas) == 1:
            raise RuntimeError("falha simulada")
        await original(sessao, fonte, agora, status, estado, cursor)

    ag.Executor._gravar_estado = staticmethod(quebrado)
    try:
        with capture_logs() as logs:
            status = await _executor(sm, Relogio()).executar(_cfg_fonte(coletar), Origem().cliente())
    finally:
        ag.Executor._gravar_estado = staticmethod(original)
    assert status == "falha" and chamadas == ['{"estacao": 7}', None]    # 2ª tentativa sem cursor
    assert [e for e in logs if e["event"] == "estado_nao_gravado"]
    async with sm() as s:
        linha = (await s.execute(text("SELECT status, erros, erro FROM clima.coleta_execucao"))).one()
    assert (linha.status, linha.erros) == ("erro", 1) and "estado" in linha.erro


async def test_cursor_jsonb_null_ou_lista_vira_objeto_vazio(sm):
    executor = _executor(sm, Relogio())
    for bruto in ("null", "[1, 2]"):
        async with sm.begin() as s:
            await s.execute(text(
                "INSERT INTO clima.fonte_estado (fonte, falhas_consecutivas, status, atualizado_em, cursor) "
                "VALUES ('alertario', 0, 'ok', now(), CAST(:c AS jsonb)) "
                "ON CONFLICT (fonte) DO UPDATE SET cursor = CAST(:c AS jsonb)"), {"c": bruto})
        assert await executor.cursor("alertario") == {}


async def test_motivo_com_nul_e_surrogate_nao_quebra_a_gravacao(sm):
    async def coletar(ctx):
        raise ErroFonte("falha \x00 com \ud800 solto")

    assert await _executor(sm, Relogio()).executar(_cfg_fonte(coletar), Origem().cliente()) == "falha"
    async with sm() as s:
        linha = (await s.execute(text("SELECT status, erro FROM clima.coleta_execucao"))).one()
    assert linha.status == "erro" and "falha" in linha.erro


def test_serializar_cursor_limites():
    from app.agendador import serializar_cursor
    assert serializar_cursor({"a": 1}) == '{"a": 1}'
    with pytest.raises(ErroFonte, match="1 MB"):
        serializar_cursor({"x": "y" * (1024 * 1024)})
    with pytest.raises(ErroFonte, match="serializável"):
        serializar_cursor({"x": object()})
    with pytest.raises(ErroFonte, match="serializável"):
        serializar_cursor({"x": float("nan")})


# ---- degradação e motivo de falha (P2) --------------------------------------------------------------------

async def test_execucao_degradada_pela_fonte(sm):
    relogio = Relogio()

    async def falha(ctx):
        raise ErroFonte("origem fora do ar")

    async def reserva(ctx):
        ctx.degradado = "catálogo de reserva usado"
        return []

    executor = _executor(sm, relogio)
    for _ in range(2):
        assert await executor.executar(_cfg_fonte(falha), Origem().cliente()) == "falha"
    assert (await _estado(sm)).falhas_consecutivas == 2
    relogio.avancar(minutes=15)
    with capture_logs() as logs:
        assert await executor.executar(_cfg_fonte(reserva), Origem().cliente()) == "degradada"
    estado = await _estado(sm)
    assert (estado.falhas_consecutivas, estado.pausa_ate, estado.status, estado.ultimo_sucesso) == (
        0, None, "degradada", relogio.t)
    saude = (await _saude(sm))[-1]
    assert (saude.status, saude.ultimo_sucesso) == ("degradada", relogio.t)
    async with sm() as s:
        linha = (await s.execute(text("SELECT status, erros, erro FROM clima.coleta_execucao ORDER BY id DESC LIMIT 1"))).one()
    assert (linha.status, linha.erros, linha.erro) == ("ok", 0, "catálogo de reserva usado")
    [aviso] = [e for e in logs if e["event"] == "coleta_degradada"]
    assert (aviso["fonte"], aviso["motivo"]) == ("alertario", "catálogo de reserva usado")
    assert not [e for e in logs if e["event"] == "coleta_ok"]


async def test_motivo_de_falha_de_autenticacao_registrado(sm):
    origem = Origem(padrao=401)
    assert await _executor(sm, Relogio()).executar(_cfg(), origem.cliente()) == "falha"
    async with sm() as s:
        erro = (await s.execute(text("SELECT erro FROM clima.coleta_execucao"))).scalar_one()
    assert "ErroAutenticacao" in erro and "alertario.test" in erro and SEGREDO not in erro
    assert (await _saude(sm))[-1].status == "falha"
