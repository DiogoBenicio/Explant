"""Fonte ANA (change add-weather-source-ana, tarefas 1.1 e 1.2): XML real da telemetria (fixtures de 2026-12-16),
hora de Brasília -> UTC, varredura rotativa com cursor, orçamento, estação parada e catálogo de reserva.
Sem banco; o teste de ponta a ponta com o executor fica em `test_ana_executor.py`."""
import asyncio
import copy
import json
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

import pytest
from structlog.testing import capture_logs

from app.agendador import CURSOR_MAX_BYTES, serializar_cursor
from app.fontes import ana
from app.fontes.ana import DEFINICAO, FonteAna, ler_catalogo, ler_dados
from app.fontes.base import (Contexto, ContratoQuebrado, CorpoGrande, ErroAutenticacao, ErroFonte, Fonte, Janela, LeituraBruta)
from app.normalizacao import filtrar_janela, normalizar
from app.registro import carregar_registro

FIX = Path(__file__).parent / "fixtures"
NOW = datetime(2026, 12, 16, 13, 52, tzinfo=timezone.utc)      # 10:52 em Brasília, a hora em que as fixtures foram baixadas
JANELA = Janela(NOW - timedelta(hours=24), NOW)
CODIGOS = ["00047008", "00057001", "54195000", "64362001", "65155500", "81335000"]   # ordem do catálogo da fixture
LISTA = "ListaEstacoesTelemetricas"
DADOS = "DadosHidrometeorologicos"


def arq(nome: str) -> bytes:
    return (FIX / nome).read_bytes()


class Servidor:
    """`obter` falso da ANA: catálogo da fixture, dados por código (padrão: sem dados) e falhas programadas."""

    def __init__(self, catalogo: bytes | Exception | None = None, dados: dict | None = None, atraso: float = 0.0,
                 falhas: dict | None = None):
        self.catalogo = arq("ana_catalogo.xml") if catalogo is None else catalogo
        self.dados = {"81335000": arq("ana_dados_81335000.xml"), "54195000": arq("ana_dados_54195000.xml"),
                      "64362001": arq("ana_dados_64362001.xml"), **(dados or {})}
        self.atraso = atraso
        self.falhas = falhas or {}
        self.urls: list[str] = []

    async def __call__(self, url: str, *, headers=None) -> bytes:
        self.urls.append(url)
        partes = urlsplit(url)
        if partes.path.endswith(LISTA):
            if isinstance(self.catalogo, Exception):
                raise self.catalogo
            return self.catalogo
        assert partes.path.endswith(DADOS), url
        codigo = parse_qs(partes.query)["codEstacao"][0]
        if self.atraso:
            await asyncio.sleep(self.atraso)
        if codigo in self.falhas:
            raise self.falhas[codigo]
        return self.dados.get(codigo, arq("ana_dados_vazio.xml"))

    @property
    def consultadas(self) -> list[str]:
        return [parse_qs(urlsplit(u).query)["codEstacao"][0] for u in self.urls if urlsplit(u).path.endswith(DADOS)]


def montar(servidor: Servidor, cursor: dict | None = None, prazo: float | None = None,
           agora: datetime = NOW) -> tuple[FonteAna, Contexto]:
    ctx = Contexto(obter=servidor, cursor={} if cursor is None else cursor, prazo=prazo, fonte="ana")
    return FonteAna(ctx, agora=lambda: agora), ctx


# ---- definição e registro -------------------------------------------------------------------------------------

def test_definicao_sem_credencial_e_cron_de_hora_em_hora():
    assert (DEFINICAO.id, DEFINICAO.prefixo, DEFINICAO.credenciais) == ("ana", "ANA", ())
    assert DEFINICAO.cron_padrao == "5 * * * *"
    f, _ = montar(Servidor())
    assert isinstance(f, Fonte) and f.id == "ana" and f.requer_credencial is False


def test_registro_le_as_variaveis_da_ana():
    cfg = {c.id: c for c in carregar_registro({"ANA_ORCAMENTO_S": "540", "ANA_JANELA_HORAS": "24",
                                               "ANA_RATE_POR_S": "1"})}["ana"]
    assert (cfg.habilitada, cfg.cron, cfg.orcamento_s, cfg.janela_horas, cfg.rate_por_s) == (True, "5 * * * *", 540, 24, 1.0)
    assert cfg.requer_credencial is False


def test_catalogo_cabe_no_teto_padrao_de_5_mb():
    """Medido em 2026-12-16: 4.054.183 bytes (5.528 linhas, 5.231 estações). Sem `max_bytes` próprio."""
    from app.fontes.base import MAX_BYTES_PADRAO
    assert DEFINICAO.max_bytes == MAX_BYTES_PADRAO


# ---- catálogo -------------------------------------------------------------------------------------------------

def test_catalogo_une_as_linhas_repetidas_por_origem():
    estacoes, ativos = ler_catalogo(arq("ana_catalogo.xml"))
    assert [e.codigo for e in estacoes] == CODIGOS == ativos          # 8 linhas, 6 estações, ordenadas por código
    por = {e.codigo: e for e in estacoes}
    e = por["81335000"]
    assert (e.nome, e.municipio, e.uf, e.tipo) == ("CÓRREGO COMPRIDO", "BARRA DO TURVO", "SP", "hidrologica")
    assert (e.lat, e.lon) == (-24.7586, -48.5086)
    assert e.metadados["origem"] == "Açudes Semiárido, RHN"           # as duas linhas, em ordem fixa
    assert e.metadados["rio"] == "RIO PARDO" and e.metadados["altitude_m"] == 160.0
    assert por["54195000"].metadados["origem"] == "Açudes Semiárido, CotaOnline"   # linhas iguais não repetem a origem
    assert por["00047008"].municipio == "CURUÇA" and por["00047008"].uf == "PA"   # "-" do município: só o último separa


def test_catalogo_ordem_das_linhas_nao_muda_o_resultado():
    xml = arq("ana_catalogo.xml").decode()
    cabeca, resto = xml.split("      <Table ", 1)
    corpo, rodape = resto.rsplit("    </Estacoes>", 1)
    tabelas = ["      <Table " + t for t in ("<Table " + corpo).replace("<Table ", "\0").split("\0") if t.strip()]
    invertido = (cabeca + "".join(t if t.endswith("\n") else t + "\n" for t in tabelas[::-1])
                 + "    </Estacoes>" + rodape)
    assert invertido != xml
    assert ler_catalogo(invertido.encode())[0] == ler_catalogo(xml.encode())[0]


def test_catalogo_descarta_codigo_invalido_e_coordenada_sem_posicao():
    xml = arq("ana_catalogo.xml").decode()
    xml = xml.replace("<CodEstacao>00057001</CodEstacao>", "<CodEstacao>../x?y=1</CodEstacao>")
    xml = xml.replace("<Latitude>-0.72310</Latitude>", "<Latitude>0.00000</Latitude>").replace(
        "<Longitude>-47.85470</Longitude>", "<Longitude>0.00000</Longitude>")
    with capture_logs() as logs:
        estacoes, _ = ler_catalogo(xml.encode())
    assert "00057001" not in [e.codigo for e in estacoes] and len(estacoes) == 5
    assert [e["descartadas"] for e in logs if e["event"] == "ana_codigo_invalido"] == [1]
    primeira = next(e for e in estacoes if e.codigo == "00047008")
    assert primeira.lat is None and primeira.lon is None


def test_catalogo_em_latin1_com_declaracao_utf8():
    xml = arq("ana_catalogo.xml").decode().replace("CURUÇÁ", "CURUÇÁ")
    estacoes, _ = ler_catalogo(xml.encode("latin-1"))             # declara utf-8 mas vem em Latin-1
    assert next(e for e in estacoes if e.codigo == "00047008").nome == "CURUÇÁ"


@pytest.mark.parametrize("corpo", [
    b"", b"<html><body>erro</body></html>", b"<DataSet xmlns='http://MRCS/'><x/></DataSet>",
    b'<?xml version="1.0"?><!DOCTYPE a [<!ENTITY e SYSTEM "file:///etc/passwd">]><a>&e;</a>',
    b'<!DOCTYPE a [<!ENTITY b "x">]><DataSet>&b;</DataSet>',
])
def test_catalogo_invalido_ou_proibido_e_contrato_quebrado(corpo):
    with pytest.raises(ContratoQuebrado) as exc:
        ler_catalogo(corpo)
    assert "passwd" not in str(exc.value)


# ---- dados da estação (cenários "Estação com chuva e nível" e "Resposta sem dados") ---------------------------------

def test_leituras_em_utc_com_as_tres_variaveis():
    lei = ler_dados(arq("ana_dados_81335000.xml"), "81335000")
    assert len(lei) == 9
    topo = next(l for l in lei if l.instante == datetime(2026, 12, 16, 13, 0, tzinfo=timezone.utc))   # 10:00 em Brasília
    assert topo.valores == {"chuva_mm": 0.4, "nivel_cm": 214.0, "vazao_m3s": None} and topo.acumulado_60min is False
    assert {l.codigo_estacao for l in lei} == {"81335000"}


def test_estacao_com_chuva_e_nivel_soma_a_chuva_e_guarda_o_ultimo_nivel():
    lei = ler_dados(arq("ana_dados_81335000.xml"), "81335000")
    obs = {o.hora_utc: o for o in normalizar(lei, NOW)}
    h11 = obs[datetime(2026, 12, 16, 11, 0, tzinfo=timezone.utc)]      # 08:15 a 09:00 em Brasília
    assert h11.valores["chuva_mm"] == pytest.approx(1.2 + 0.8 + 0.6 + 0.8) and h11.valores["nivel_cm"] == 211.0
    assert h11.completa and h11.qualidade == "ok" and h11.valores["vazao_m3s"] is None
    h12 = obs[datetime(2026, 12, 16, 12, 0, tzinfo=timezone.utc)]      # 09:15 a 10:00
    assert h12.valores["chuva_mm"] == pytest.approx(1.4 + 0.4 + 0.0 + 0.4) and h12.valores["nivel_cm"] == 214.0
    assert obs[datetime(2026, 12, 16, 10, 0, tzinfo=timezone.utc)].valores["chuva_mm"] == 1.0   # leitura das 08:00


def test_vazao_e_nivel_sem_chuva_e_leitura_horaria():
    lei = ler_dados(arq("ana_dados_54195000.xml"), "54195000")
    assert [l.valores for l in lei][0] == {"chuva_mm": None, "nivel_cm": 270.0, "vazao_m3s": 198.1}
    horaria = ler_dados(arq("ana_dados_64362001.xml"), "64362001")
    assert horaria[0].valores["chuva_mm"] == 12.3 and horaria[0].instante == datetime(2026, 12, 16, 13, 0, tzinfo=timezone.utc)
    obs = normalizar(horaria, NOW)
    assert next(o for o in obs if o.hora_utc.hour == 12).valores["chuva_mm"] == 12.3   # a leitura das 10:00 fecha a hora 09-10


def test_chave_da_leitura_nao_depende_de_qual_variavel_veio():
    """Sempre as três chaves: o nível que chega depois não cria outra leitura bruta (a chuva seria somada duas vezes)."""
    from app.normalizacao import chave_leitura
    antes = ler_dados(arq("ana_dados_81335000.xml"), "81335000")
    xml = arq("ana_dados_81335000.xml").decode().replace("<Nivel>214.00</Nivel>", "<Nivel />")
    depois = ler_dados(xml.encode(), "81335000")
    assert len(antes) == len(depois) and {chave_leitura(l) for l in antes + depois} == {"inst:chuva_mm,nivel_cm,vazao_m3s"}


def test_resposta_sem_dados_e_lista_vazia():
    assert ler_dados(arq("ana_dados_vazio.xml"), "00047008") == []        # ErrorTable, HTTP 200


def test_linha_sem_nenhum_valor_nao_conta_como_dado():
    xml = arq("ana_dados_81335000.xml").decode()
    xml = xml.replace("<Chuva>0.40</Chuva>", "<Chuva />").replace("<Nivel>214.00</Nivel>", "<Nivel />")
    assert len(ler_dados(xml.encode(), "81335000")) == 8


def test_linha_de_outra_estacao_e_hora_invalida_sao_descartadas():
    xml = arq("ana_dados_81335000.xml").decode()
    xml = xml.replace("<CodEstacao>81335000</CodEstacao>", "<CodEstacao>99999999</CodEstacao>", 1)
    xml = xml.replace("2026-12-16 09:45:00 ", "ontem de manhã")
    with capture_logs() as logs:
        lei = ler_dados(xml.encode(), "81335000")
    assert len(lei) == 7
    assert [e["linhas"] for e in logs if e["event"] == "ana_hora_invalida"] == [1]


@pytest.mark.parametrize("corpo", [b"", b"<html>", b'<!DOCTYPE a [<!ENTITY b "x">]><a>&b;</a>',
                                   b"System.Data.SqlClient.SqlException: Execution Timeout Expired."])
def test_xml_invalido_de_uma_estacao_e_erro_fonte_e_nao_contrato_quebrado(corpo):
    """Uma estação com corpo ruim degrada a execução; só `ContratoQuebrado` derrubaria tudo."""
    with pytest.raises(ErroFonte) as exc:
        ler_dados(corpo, "81335000")
    assert not isinstance(exc.value, ContratoQuebrado) and "SqlException" not in str(exc.value)


# ---- cenário "Leitura de 20 h atrás" --------------------------------------------------------------------------------

async def test_leitura_de_20h_atras_e_gravada_com_a_janela_de_24h():
    agora = datetime(2026, 12, 16, 16, 0, tzinfo=timezone.utc)
    servidor = Servidor()
    f, _ = montar(servidor, agora=agora)
    lei = await f.coletar(Janela(agora - timedelta(hours=24), agora))
    vinte_h = datetime(2026, 12, 15, 20, 0, tzinfo=timezone.utc)       # 17:00 em Brasília de 15/12
    assert any(l.codigo_estacao == "54195000" and l.instante == vinte_h for l in lei)
    mantidas, _ = filtrar_janela(lei, agora, timedelta(hours=24))
    assert any(l.instante == vinte_h for l in mantidas)
    seis, _ = filtrar_janela(lei, agora, timedelta(hours=6))
    assert not any(l.instante == vinte_h for l in seis)                # sem `ANA_JANELA_HORAS` a leitura seria perdida


async def test_datas_da_consulta_seguem_a_janela_em_horario_de_brasilia():
    servidor = Servidor()
    f, _ = montar(servidor)
    await f.coletar(Janela(datetime(2026, 12, 15, 21, 0, tzinfo=timezone.utc),       # 18:00 de 15/12 em Brasília
                           datetime(2026, 12, 17, 2, 30, tzinfo=timezone.utc)))      # 23:30 de 16/12 em Brasília
    q = parse_qs(urlsplit(servidor.urls[1]).query)
    assert (q["dataInicio"], q["dataFim"]) == (["15/12/2026"], ["16/12/2026"])
    assert servidor.urls[0].endswith(f"{LISTA}?statusEstacoes=0&origem=0")


# ---- varredura: ordem, cursor e uma volta por execução ------------------------------------------------------------

async def test_varre_o_catalogo_ordenado_e_reune_as_leituras():
    servidor = Servidor()
    f, ctx = montar(servidor)
    assert [e.codigo for e in await f.estacoes()] == CODIGOS
    lei = await f.coletar(JANELA)
    assert servidor.consultadas == CODIGOS and servidor.urls.count(servidor.urls[0]) == 1   # um catálogo só
    assert {l.codigo_estacao for l in lei} == {"54195000", "64362001", "81335000"} and len(lei) == 18
    assert ctx.cursor["indice"] == 0 and ctx.degradado is None            # volta completa
    assert ctx.cursor["catalogo"] == {"em": NOW.isoformat(), "estacoes": CODIGOS}


@pytest.mark.parametrize("ruim", ["3", 2.7, True, None, [1], {"a": 1}])
async def test_indice_invalido_no_cursor_recomeca_do_inicio(ruim):
    servidor = Servidor()
    f, ctx = montar(servidor, cursor={"indice": ruim})
    await f.coletar(JANELA)
    assert servidor.consultadas == CODIGOS


@pytest.mark.parametrize("indice, inicio", [(6 * 100 + 4, 4), (-1, 5)])
async def test_indice_fora_do_catalogo_e_reduzido_pelo_modulo(indice, inicio):
    servidor = Servidor()
    f, _ = montar(servidor, cursor={"indice": indice})
    await f.coletar(JANELA)
    assert servidor.consultadas == CODIGOS[inicio:] + CODIGOS[:inicio]


# ---- cenário "Orçamento esgotado" ----------------------------------------------------------------------------------

async def test_orcamento_esgotado_grava_o_que_leu_e_a_proxima_comeca_na_seguinte():
    loop = asyncio.get_running_loop()
    cursor: dict = {}
    servidor = Servidor(atraso=0.25)
    f, ctx = montar(servidor, cursor, prazo=loop.time() + 0.9)
    t0 = loop.time()
    lei = await f.coletar(JANELA)
    assert loop.time() - t0 < 1.5                                          # não passa do prazo
    assert servidor.consultadas == CODIGOS[:4]                             # a 4ª foi cortada no prazo
    assert cursor["indice"] == 3 and ctx.degradado is None                 # a cortada não conta como tentada nem como falha
    assert {l.codigo_estacao for l in lei} == {"54195000"}                 # o que foi lido segue para a gravação

    servidor2 = Servidor()
    f2, _ = montar(servidor2, cursor)                                      # próxima execução, mesmo cursor
    await f2.coletar(JANELA)
    assert servidor2.consultadas == CODIGOS[3:] + CODIGOS[:3]


async def test_prazo_vencido_antes_de_comecar_nao_consulta_nenhuma_estacao():
    loop = asyncio.get_running_loop()
    servidor = Servidor()
    f, ctx = montar(servidor, {"indice": 3}, prazo=loop.time() - 1)
    assert await f.coletar(JANELA) == [] and servidor.consultadas == [] and ctx.cursor["indice"] == 3


# ---- cenário "Estação com erro na varredura" ---------------------------------------------------------------------------

async def test_estacao_com_erro_e_pulada_degrada_e_o_cursor_avanca():
    loop = asyncio.get_running_loop()
    erro = ErroFonte("ana: telemetriaws1.ana.gov.br falhou após 3 tentativas (HTTP 500)")
    cursor: dict = {}
    servidor = Servidor(atraso=0.2, falhas={"00057001": erro})
    f, ctx = montar(servidor, cursor, prazo=loop.time() + 0.5)
    with capture_logs() as logs:
        await f.coletar(JANELA)
    assert servidor.consultadas == CODIGOS[:3] and cursor["indice"] == 2   # 0 e 1 (com erro) concluídas
    assert ctx.degradado == "1 de 2 itens com falha (último: ana: telemetriaws1.ana.gov.br falhou após 3 tentativas (HTTP 500))"
    assert [e["motivo"] for e in logs if e["event"] == "item_falhou"] == [str(erro)]

    servidor2 = Servidor()
    f2, ctx2 = montar(servidor2, cursor)
    await f2.coletar(JANELA)
    assert servidor2.consultadas[0] == "54195000" and ctx2.degradado is None   # não volta à que falhou antes de fechar a volta


async def test_todas_as_estacoes_com_erro_e_erro_da_execucao():
    erro = ErroFonte("ana: host falhou (HTTP 500)")
    f, ctx = montar(Servidor(falhas=dict.fromkeys(CODIGOS, erro)))
    with pytest.raises(ErroFonte, match=r"6 de 6 itens com falha"):
        await f.coletar(JANELA)
    assert ctx.cursor["indice"] == 0                                      # avançou uma volta inteira, sem travar


async def test_xml_ruim_de_uma_estacao_so_degrada():
    f, ctx = montar(Servidor(dados={"00057001": b"<html>502</html>"}))
    lei = await f.coletar(JANELA)
    assert len(lei) == 18 and ctx.degradado.startswith("1 de 6 itens com falha")


# ---- cenário "Estação desativada de fato" ------------------------------------------------------------------------------

async def test_estacao_sem_dados_ha_20_dias_e_pulada_por_24h():
    cursor = {"vazio_desde": {"00047008": (NOW - timedelta(days=20)).isoformat()}}
    servidor = Servidor()
    f, _ = montar(servidor, cursor)
    await f.coletar(JANELA)
    assert "00047008" in servidor.consultadas                              # a tentativa que confirma o vazio
    assert cursor["pular_ate"]["00047008"] == (NOW + timedelta(hours=24)).isoformat(timespec="seconds")

    for horas, consultada in ((1, False), (23, False), (24, True), (30, True)):
        s = Servidor()
        f2, _ = montar(s, copy.deepcopy(cursor), agora=NOW + timedelta(hours=horas))
        await f2.coletar(Janela(NOW - timedelta(hours=24), NOW))
        assert ("00047008" in s.consultadas) is consultada, horas


async def test_estacao_vazia_ha_menos_de_15_dias_nao_e_pulada_e_a_nova_marca_o_inicio():
    cursor = {"vazio_desde": {"00047008": (NOW - timedelta(days=14)).isoformat()}}
    f, _ = montar(Servidor(), cursor)
    await f.coletar(JANELA)
    assert "pular_ate" in cursor and "00047008" not in cursor["pular_ate"]
    assert cursor["vazio_desde"]["00047008"] == (NOW - timedelta(days=14)).isoformat()   # preserva o 1º vazio
    assert cursor["vazio_desde"]["00057001"] == NOW.isoformat(timespec="seconds")        # nova: marca agora


async def test_estacao_que_volta_a_ter_dados_sai_das_listas():
    cursor = {"vazio_desde": {"81335000": (NOW - timedelta(days=30)).isoformat()},
              "pular_ate": {"81335000": (NOW - timedelta(hours=1)).isoformat()}}
    f, _ = montar(Servidor(), cursor)
    await f.coletar(JANELA)
    assert "81335000" not in cursor["vazio_desde"] and "81335000" not in cursor["pular_ate"]


async def test_cursor_com_lixo_e_entradas_de_estacao_fora_do_catalogo_sao_limpos():
    cursor = {"vazio_desde": {"12345678": NOW.isoformat(), "00047008": "ontem", "00057001": 5},
              "pular_ate": "x", "indice": 0}
    f, _ = montar(Servidor(), cursor)
    await f.coletar(JANELA)
    assert "12345678" not in cursor["vazio_desde"] and cursor["vazio_desde"]["00047008"] == NOW.isoformat(timespec="seconds")
    assert isinstance(cursor["pular_ate"], dict)


def test_pior_caso_do_cursor_cabe_no_teto_de_1_mb():
    """5.231 estações todas paradas, pulo gravado e a reserva com 10.000 códigos de 8 dígitos."""
    codigos = [f"{i:08d}" for i in range(10_000)]
    instante = NOW.isoformat()
    cursor = {"indice": 9999, "vazio_desde": dict.fromkeys(codigos[:5231], instante),
              "pular_ate": dict.fromkeys(codigos[:5231], instante),
              "catalogo": {"em": instante, "estacoes": codigos}}
    assert len(serializar_cursor(cursor).encode()) < CURSOR_MAX_BYTES


# ---- cenários "Catálogo indisponível" e "Sem catálogo de reserva" -------------------------------------------------

def _reserva(dias: float) -> dict:
    return {"catalogo": {"em": (NOW - timedelta(days=dias)).isoformat(), "estacoes": CODIGOS[:3]}}


async def test_catalogo_indisponivel_usa_a_reserva_de_2_dias_e_degrada():
    erro = ErroFonte("ana: telemetriaws1.ana.gov.br falhou após 3 tentativas (HTTP 500)")
    cursor = _reserva(2)
    servidor = Servidor(catalogo=erro)
    f, ctx = montar(servidor, cursor)
    with capture_logs() as logs:
        assert await f.estacoes() == []                                    # só códigos: não sobrescreve nome nem posição
        await f.coletar(JANELA)
    assert servidor.consultadas == CODIGOS[:3]
    assert ctx.degradado == "catálogo de reserva de 2026-12-14"
    assert cursor["catalogo"] == _reserva(2)["catalogo"]                   # a reserva não é renovada
    assert [e["estacoes"] for e in logs if e["event"] == "ana_catalogo_reserva"] == [3]
    assert len(servidor.urls) == 4                                         # catálogo (1 vez) + 3 estações


async def test_reserva_e_erros_de_estacao_aparecem_juntos_no_motivo():
    f, ctx = montar(Servidor(catalogo=ErroFonte("x"), falhas={"00047008": ErroFonte("y")}), _reserva(2))
    await f.coletar(JANELA)
    assert ctx.degradado.startswith("catálogo de reserva de 2026-12-14; 1 de 3 itens com falha")


async def test_catalogo_com_xml_quebrado_tambem_cai_na_reserva():
    servidor = Servidor(catalogo=b"<html>manutencao</html>")
    f, ctx = montar(servidor, _reserva(1))
    await f.coletar(JANELA)
    assert ctx.degradado == "catálogo de reserva de 2026-12-15" and servidor.consultadas == CODIGOS[:3]


@pytest.mark.parametrize("erro", [CorpoGrande("ana: resposta acima de 5 MB"), ErroAutenticacao("ana: HTTP 403")])
async def test_corpo_grande_e_autenticacao_no_catalogo_nao_caem_na_reserva(erro):
    servidor = Servidor(catalogo=erro)
    f, ctx = montar(servidor, _reserva(1))
    with pytest.raises(type(erro)):
        await f.estacoes()
    with pytest.raises(type(erro)):
        await f.coletar(JANELA)
    assert servidor.consultadas == [] and ctx.degradado is None


@pytest.mark.parametrize("cursor", [_reserva(8), _reserva(7.01), {}, {"catalogo": "x"}, {"catalogo": {"em": "ontem", "estacoes": ["1"]}},
                                    {"catalogo": {"em": NOW.isoformat(), "estacoes": []}},
                                    {"catalogo": {"em": (NOW + timedelta(days=3)).isoformat(), "estacoes": ["00047008"]}}])
async def test_sem_catalogo_de_reserva_valido_a_execucao_termina_com_erro(cursor):
    servidor = Servidor(catalogo=ErroFonte("ana: host respondeu HTTP 500"))
    f, _ = montar(servidor, cursor)
    with pytest.raises(ErroFonte, match="sem reserva de até 7 dias"):
        await f.estacoes()
    with pytest.raises(ErroFonte):
        await f.coletar(JANELA)
    assert servidor.consultadas == []                                      # nenhuma estação consultada


async def test_reserva_de_exatamente_7_dias_ainda_vale():
    f, ctx = montar(Servidor(catalogo=ErroFonte("x")), _reserva(7))
    await f.coletar(JANELA)
    assert ctx.degradado.startswith("catálogo de reserva de 2026-12-09")


async def test_catalogo_acima_de_10_mil_guarda_so_as_ativas(monkeypatch):
    monkeypatch.setattr(ana, "MAX_CODIGOS_RESERVA", 3)
    xml = arq("ana_catalogo.xml").decode().replace("<StatusEstacao>Ativo</StatusEstacao>", "<StatusEstacao>Desativada</StatusEstacao>", 1)
    f, ctx = montar(Servidor(catalogo=xml.encode()))
    await f.estacoes()
    assert ctx.cursor["catalogo"]["estacoes"] == CODIGOS[1:]               # a 1ª ficou fora da reserva
    assert json.dumps(ctx.cursor)
