"""Registro de fontes: descoberta por módulo e variáveis de ambiente -> configuração (sem banco)."""
import sys
import textwrap
import uuid

import pytest

from app.agendador import Agendador, Executor
from app.fontes.alertario import FonteAlertaRio
from app.fontes.base import MAX_BYTES_PADRAO, Contexto
from app.fontes.base import Definicao as DefinicaoBase
from app.registro import URL_ALERTARIO, Definicao, carregar_registro


def _alertario(env):
    """Seleciona por id: fonte nova não pode quebrar estes testes (P6)."""
    return {c.id: c for c in carregar_registro(env)}["alertario"]


def test_padroes_do_alertario():
    cfg = _alertario({})
    assert (cfg.id, cfg.habilitada, cfg.cron, cfg.rate_por_s) == ("alertario", True, "*/15 * * * *", 1.0)
    assert (cfg.requer_credencial, cfg.credencial_presente) == (False, True)


@pytest.mark.parametrize("valor,esperado", [("false", False), ("FALSE", False), ("0", False), ("true", True), ("", True)])
def test_enabled(valor, esperado):
    cfg = _alertario({"ALERTARIO_ENABLED": valor})
    assert cfg.habilitada is esperado


def test_cron_e_taxa_do_ambiente_e_url():
    async def obter(url):
        return b""
    cfg = _alertario({"ALERTARIO_CRON": "*/5 * * * *", "ALERTARIO_RATE_POR_S": "2.5",
                      "ALERTARIO_URL": "https://exemplo.test/x.xml"})
    assert (cfg.cron, cfg.rate_por_s) == ("*/5 * * * *", 2.5)
    fonte = cfg.construir(Contexto(obter=obter))
    assert isinstance(fonte, FonteAlertaRio) and fonte._url == "https://exemplo.test/x.xml"
    assert _alertario({}).construir(Contexto(obter=obter))._url == URL_ALERTARIO   # padrão sem ALERTARIO_URL
    assert URL_ALERTARIO.startswith("https://alertario.rio.rj.gov.br/")


@pytest.mark.parametrize("env", [{"ALERTARIO_CRON": "isto não é cron"}, {"ALERTARIO_RATE_POR_S": "abc"},
                                 {"ALERTARIO_RATE_POR_S": "0"}])
def test_configuracao_invalida_falha_na_partida(env):
    with pytest.raises(ValueError):
        carregar_registro(env)


def test_definicao_reexportada_com_teto_padrao():
    assert Definicao is DefinicaoBase
    d = Definicao(id="x", nome="X", prefixo="X", cron_padrao="* * * * *", construir=lambda ctx: None)
    assert d.max_bytes == MAX_BYTES_PADRAO == 5 * 1024 * 1024


# ---- descoberta por módulo (P1) ----------------------------------------------------------------------------

_MODULO = """
from app.fontes.base import Definicao
DEFINICAO = Definicao(id={id!r}, nome="Fonte {id}", prefixo={prefixo!r}, cron_padrao={cron!r},
                      construir=lambda ctx: None)
"""


@pytest.fixture
def pacote(tmp_path, monkeypatch):
    """Cria um pacote temporário de fontes (sem escrever em `app/fontes/`) e devolve (criar_modulo, importar)."""
    nome = f"fontes_tmp_{uuid.uuid4().hex[:8]}"
    raiz = tmp_path / nome
    raiz.mkdir()
    (raiz / "__init__.py").write_text("")
    monkeypatch.syspath_prepend(str(tmp_path))

    def criar(modulo: str, codigo: str) -> None:
        (raiz / f"{modulo}.py").write_text(textwrap.dedent(codigo))

    def importar():
        import importlib
        return importlib.import_module(nome)

    yield criar, importar
    for chave in [k for k in sys.modules if k == nome or k.startswith(nome + ".")]:
        del sys.modules[chave]


def test_fonte_nova_sem_tocar_o_nucleo(pacote):
    criar, importar = pacote
    criar("alertario", "from app.fontes.alertario import DEFINICAO\n")
    criar("teste", _MODULO.format(id="teste", prefixo="TESTE", cron="7 * * * *"))
    configs = {c.id: c for c in carregar_registro({}, pacote=importar())}
    assert list(configs) == ["alertario", "teste"]
    assert (configs["teste"].cron, configs["teste"].habilitada, configs["teste"].nome) == ("7 * * * *", True, "Fonte teste")
    assert carregar_registro({"TESTE_CRON": "9 * * * *"}, pacote=importar())[-1].cron == "9 * * * *"


async def test_fonte_nova_e_agendada_junto_com_o_alertario(pacote):
    criar, importar = pacote
    criar("alertario", "from app.fontes.alertario import DEFINICAO\n")
    criar("teste", _MODULO.format(id="teste", prefixo="TESTE", cron="7 * * * *"))
    configs = carregar_registro({}, pacote=importar())
    agendador = Agendador(Executor(None), configs)
    agendador.iniciar(executar_na_partida=False)       # sem banco: nenhum job roda agora
    try:
        assert sorted(j.id for j in agendador._sched.get_jobs()) == ["alertario", "teste"]
    finally:
        await agendador.parar()


def test_id_repetido_impede_a_partida(pacote):
    criar, importar = pacote
    criar("a", _MODULO.format(id="alertario", prefixo="A", cron="* * * * *"))
    criar("b", _MODULO.format(id="alertario", prefixo="B", cron="* * * * *"))
    with pytest.raises(ValueError, match="alertario"):
        carregar_registro({}, pacote=importar())


def test_modulo_com_erro_de_import_impede_a_partida(pacote):
    criar, importar = pacote
    criar("quebrado", "import modulo_que_nao_existe\n")
    with pytest.raises(RuntimeError, match="quebrado"):
        carregar_registro({}, pacote=importar())


def test_modulo_sem_definicao_e_ignorado(pacote):
    criar, importar = pacote
    criar("auxiliar", "X = 1\n")
    criar("teste", _MODULO.format(id="teste", prefixo="TESTE", cron="7 * * * *"))
    assert [c.id for c in carregar_registro({}, pacote=importar())] == ["teste"]


def test_pacote_real_traz_o_alertario_e_ignora_a_base():
    assert "alertario" in {c.id for c in carregar_registro({})}


def test_modulo_sem_definicao_e_logado(pacote):
    from structlog.testing import capture_logs
    criar, importar = pacote
    criar("auxiliar", "X = 1\n")
    with capture_logs() as logs:
        assert carregar_registro({}, pacote=importar()) == []
    [aviso] = [e for e in logs if e["event"] == "modulo_sem_definicao_ignorado"]
    assert aviso["modulo"].endswith(".auxiliar")


def test_definicao_de_outro_tipo_impede_a_partida(pacote):
    criar, importar = pacote
    criar("torta", "DEFINICAO = {'id': 'torta'}\n")
    with pytest.raises(TypeError, match="torta.*Definicao"):
        carregar_registro({}, pacote=importar())


def test_prefixo_repetido_entre_ids_distintos_impede_a_partida(pacote):
    criar, importar = pacote
    criar("a", _MODULO.format(id="a", prefixo="MESMO", cron="* * * * *"))
    criar("b", _MODULO.format(id="b", prefixo="MESMO", cron="* * * * *"))
    with pytest.raises(ValueError, match="MESMO"):
        carregar_registro({}, pacote=importar())


_FONTE_POR_ITEM = """
from app.fontes.base import Definicao, ErroFonte, coletar_por_item


class Fonte:
    id = "teste"
    requer_credencial = False

    def __init__(self, ctx):
        self.ctx = ctx

    async def estacoes(self):
        return []

    async def coletar(self, janela):
        async def um(item):
            if item == "b":
                raise ErroFonte("origem.test respondeu HTTP 404")
            return []
        resultado = await coletar_por_item(["a", "b", "c"], um, self.ctx)
        self.ctx.cursor = {"visto": 3, "env": self.ctx.env.get("TESTE_X")}   # reatribuição: precisa chegar ao executor
        return resultado


DEFINICAO = Definicao(id="teste", nome="Teste", prefixo="TESTE", cron_padrao="7 * * * *", construir=Fonte)
"""


async def test_registro_entrega_o_mesmo_contexto_e_a_degradacao_chega_ao_executor(pacote, sm):
    """Ponta a ponta: carregar_registro -> executar. `degradado` e a reatribuição de `cursor` voltam por ctx."""
    from sqlalchemy import text

    from tests.test_agendador import Origem, Relogio, _executor
    criar, importar = pacote
    criar("teste", _FONTE_POR_ITEM)
    [cfg] = carregar_registro({"TESTE_X": "valor"}, pacote=importar())
    assert await _executor(sm, Relogio()).executar(cfg, Origem().cliente()) == "degradada"
    async with sm() as s:
        linha = (await s.execute(text("SELECT status, erros, erro FROM clima.coleta_execucao"))).one()
        cursor = (await s.execute(text("SELECT cursor::text FROM clima.fonte_estado WHERE fonte = 'teste'"))).scalar_one()
    assert (linha.status, linha.erros) == ("ok", 0)
    assert linha.erro == "1 de 3 itens com falha (último: origem.test respondeu HTTP 404)"
    assert '"visto": 3' in cursor and '"env": "valor"' in cursor
