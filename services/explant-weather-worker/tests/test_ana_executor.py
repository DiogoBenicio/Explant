"""Fonte ANA ponta a ponta pelo executor (change add-weather-source-ana, 1.1/1.2): cliente HTTP real sobre transporte
falso, cursor gravado em `clima.fonte_estado`, janela e orçamento da fonte. Banco real (TESTE_WEATHER_PG_DSN)."""
import asyncio
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import parse_qs

import httpx
import pytest
from sqlalchemy import text

from app.agendador import Executor
from app.fontes.ana import DEFINICAO
from app.http import ClienteHttp
from app.registro import ConfigFonte, carregar_registro
from tests.test_agendador import GravarFalso, Relogio

pytestmark = pytest.mark.integracao

FIX = Path(__file__).parent / "fixtures"
AGORA = datetime(2026, 12, 16, 16, 0, tzinfo=timezone.utc)
CODIGOS = ["00047008", "00057001", "54195000", "64362001", "65155500", "81335000"]
DADOS = {"81335000": "ana_dados_81335000.xml", "54195000": "ana_dados_54195000.xml",
         "64362001": "ana_dados_64362001.xml"}


class Ana:
    """Transporte HTTP falso da ANA: catálogo e dados das fixtures, falhas e atraso por estação."""

    def __init__(self, atraso: float = 0.0, erros: dict[str, int] | None = None, catalogo_status: int = 200):
        self.atraso, self.erros, self.catalogo_status = atraso, erros or {}, catalogo_status
        self.consultadas: list[str] = []
        self.catalogos = 0

    async def __call__(self, req: httpx.Request) -> httpx.Response:
        if req.url.path.endswith("ListaEstacoesTelemetricas"):
            self.catalogos += 1
            if self.catalogo_status != 200:
                return httpx.Response(self.catalogo_status, content=b"erro")
            return httpx.Response(200, content=(FIX / "ana_catalogo.xml").read_bytes())
        codigo = parse_qs(req.url.query.decode())["codEstacao"][0]
        self.consultadas.append(codigo)
        if self.atraso:
            await asyncio.sleep(self.atraso)
        if codigo in self.erros:
            return httpx.Response(self.erros[codigo], content=b"System.Data.SqlClient.SqlException: timeout")
        return httpx.Response(200, content=(FIX / DADOS.get(codigo, "ana_dados_vazio.xml")).read_bytes())

    def cliente(self) -> ClienteHttp:
        async def sem_espera(_):
            return None
        return ClienteHttp("ana", 1000.0, dormir=sem_espera, tentativas=1, transport=httpx.MockTransport(self))


def _cfg(**mudar) -> ConfigFonte:
    cfg = {c.id: c for c in carregar_registro({"ANA_JANELA_HORAS": "24"})}["ana"]
    return ConfigFonte(**{**cfg.__dict__, **mudar})


def _executor(sm, gravar=None) -> Executor:
    return Executor(sm, gravar=gravar or GravarFalso(), agora=Relogio(AGORA), cb_limite=5, cb_pausa_min=15, janela_horas=6)


async def _estado(sm) -> tuple[str, dict]:
    async with sm() as s:
        linha = (await s.execute(text("SELECT status, cursor FROM clima.fonte_estado WHERE fonte = 'ana'"))).one()
    return linha.status, linha.cursor


async def _erro(sm) -> str | None:
    async with sm() as s:
        return (await s.execute(text("SELECT erro FROM clima.coleta_execucao WHERE fonte = 'ana' ORDER BY id DESC LIMIT 1"))).scalar_one()


async def test_leitura_de_20h_atras_chega_a_gravacao_com_a_janela_de_24h(sm):
    ana, gravar = Ana(), GravarFalso()
    async with ana.cliente() as cliente:
        assert await _executor(sm, gravar).executar(_cfg(), cliente) == "ok"
    vinte_h = datetime(2026, 12, 15, 20, 0, tzinfo=timezone.utc)
    assert any(l.codigo_estacao == "54195000" and l.instante == vinte_h for l in gravar.leituras)
    assert ana.consultadas == CODIGOS and ana.catalogos == 1
    status, cursor = await _estado(sm)
    assert status == "ok" and cursor["indice"] == 0 and cursor["catalogo"]["estacoes"] == CODIGOS
    assert set(cursor["vazio_desde"]) == {"00047008", "00057001", "65155500"}

    # sem a janela própria (WEATHER_JANELA_HORAS=6) a mesma leitura seria descartada
    gravar6 = GravarFalso()
    async with Ana().cliente() as cliente:
        await _executor(sm, gravar6).executar(_cfg(janela_horas=None), cliente)
    assert not any(l.instante == vinte_h for l in gravar6.leituras)


async def test_orcamento_esgotado_grava_o_parcial_e_a_execucao_seguinte_continua(sm):
    """Tempo real: orçamento de 61 s = prazo de 1 s; cada estação demora 0,4 s."""
    ana, gravar = Ana(atraso=0.4), GravarFalso()
    t0 = time.monotonic()
    async with ana.cliente() as cliente:
        assert await _executor(sm, gravar).executar(_cfg(orcamento_s=61), cliente) == "ok"
    assert time.monotonic() - t0 < 10
    lidas = len(ana.consultadas) - 1                       # a última foi cortada no prazo e não conta
    assert ana.consultadas == CODIGOS[:lidas + 1] and 1 <= lidas <= 2
    _, cursor = await _estado(sm)
    assert cursor["indice"] == lidas and gravar.chamadas == 1   # leituras gravadas, cursor na estação não lida

    ana2 = Ana()
    async with ana2.cliente() as cliente:
        await _executor(sm).executar(_cfg(), cliente)
    assert ana2.consultadas == CODIGOS[lidas:] + CODIGOS[:lidas]
    assert (await _estado(sm))[1]["indice"] == lidas


async def test_estacao_com_http_500_degrada_e_o_cursor_segue(sm):
    ana = Ana(erros={"00057001": 500})
    async with ana.cliente() as cliente:
        assert await _executor(sm).executar(_cfg(), cliente) == "degradada"
    status, cursor = await _estado(sm)
    assert status == "degradada" and cursor["indice"] == 0
    assert (await _erro(sm)).startswith("1 de 6 itens com falha")
    assert "SqlException" not in (await _erro(sm))          # o corpo do erro da ANA (stack trace) nunca é guardado


async def test_catalogo_indisponivel_usa_a_reserva_gravada_pela_execucao_anterior(sm):
    async with Ana().cliente() as cliente:
        await _executor(sm).executar(_cfg(), cliente)
    ana = Ana(catalogo_status=500)
    async with ana.cliente() as cliente:
        assert await _executor(sm).executar(_cfg(), cliente) == "degradada"
    assert ana.consultadas == CODIGOS
    assert (await _erro(sm)).startswith("catálogo de reserva de ")
    assert (await _estado(sm))[1]["catalogo"]["estacoes"] == CODIGOS   # a reserva não foi tocada


async def test_sem_reserva_o_catalogo_indisponivel_falha_a_execucao_sem_consultar_estacoes(sm):
    ana = Ana(catalogo_status=500)
    async with ana.cliente() as cliente:
        assert await _executor(sm).executar(_cfg(), cliente) == "falha"
    assert ana.consultadas == []
    assert "sem reserva" in await _erro(sm)


def test_definicao_exporta_a_fonte_do_registro():
    assert DEFINICAO.id == "ana" and _cfg().id == "ana"
