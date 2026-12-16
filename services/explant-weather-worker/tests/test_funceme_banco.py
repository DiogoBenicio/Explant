"""FUNCEME de ponta a ponta no núcleo (Executor + gravar_coleta reais). Pulam sem `TESTE_WEATHER_PG_DSN`.
Tempo real só onde o orçamento depende do relógio do loop (prazo de 1 s = orçamento de 61 s)."""
import json
import time
from dataclasses import replace
from datetime import datetime, timezone

from sqlalchemy import text

from app.agendador import Executor
from app.fontes.funceme import FonteFunceme
from app.registro import carregar_registro
from tests.test_agendador import Relogio, _saude
from tests.test_funceme import CODIGOS, Servidor, corpo

T = datetime(2026, 12, 16, 14, 0, tzinfo=timezone.utc)   # as leituras da fixture são de 07:00 a 13:00 UTC


def cfg(relogio=None, **env):
    """Configuração do registro; com `relogio`, a fonte carimba o catálogo de reserva com ele (não com o relógio real)."""
    c = {c.id: c for c in carregar_registro(env)}["funceme"]
    if relogio is None:
        return c

    def construir(ctx):
        ctx.env = env
        return FonteFunceme(ctx, agora=relogio)
    return replace(c, construir=construir)


def executor(sm, relogio):
    return Executor(sm, agora=relogio, cb_limite=5, cb_pausa_min=15, janela_horas=6)


async def um(sm, sql, **p):
    async with sm() as s:
        return (await s.execute(text(sql), p)).all()


async def test_estacao_propria_gravada_na_hora_utc_com_instituicao(sm):
    srv = Servidor()
    async with srv.cliente() as cliente:
        status = await executor(sm, Relogio(T)).executar(cfg(FUNCEME_ORCAMENTO_S="540"), cliente)
    assert status == "ok"
    [(temp, umid, chuva)] = await um(sm, "SELECT temperatura_c, umidade_pct, chuva_mm FROM clima.observacao "
                                         "WHERE fonte = 'funceme' AND codigo = '12' AND hora_utc = '2026-12-16 12:00+00'")
    assert (temp, umid, chuva) == (30.86, 61.64, 0.0)
    [(meta,)] = await um(sm, "SELECT metadados::text FROM clima.estacao WHERE fonte = 'funceme' AND codigo = '12'")
    assert json.loads(meta)["instituicao"] == "FUNCEME"
    assert (await um(sm, "SELECT count(*) FROM clima.estacao WHERE fonte = 'funceme'"))[0][0] == 9
    [(execs, req, erros)] = await um(sm, "SELECT count(*), max(requisicoes), max(erros) FROM clima.coleta_execucao")
    assert (execs, req, erros) == (1, 16 + 9, 0)


async def test_instituicao_ignorada_nao_e_registrada(sm):
    async with Servidor().cliente() as cliente:
        await executor(sm, Relogio(T)).executar(cfg(FUNCEME_SKIP_INSTITUICOES="INMET"), cliente)
    assert (await um(sm, "SELECT count(*) FROM clima.estacao WHERE fonte = 'funceme'"))[0][0] == 7
    assert (await um(sm, "SELECT count(*) FROM clima.estacao WHERE metadados->>'instituicao' = 'INMET'"))[0][0] == 0


async def test_resposta_fora_do_formato_nao_grava_nada_e_a_saude_e_falha(sm):
    srv = Servidor()
    srv.serie_corpo["493"] = corpo({"data": {"list": [{"name": 2, "series": [{"name": "2026-12-16 10:00:00"}]}]}})
    async with srv.cliente() as cliente:
        status = await executor(sm, Relogio(T)).executar(cfg(), cliente)
    assert status == "falha"
    assert (await um(sm, "SELECT count(*) FROM clima.observacao"))[0][0] == 0
    assert (await um(sm, "SELECT count(*) FROM clima.estacao"))[0][0] == 0
    [(st, erro)] = await um(sm, "SELECT status, erro FROM clima.coleta_execucao")
    assert st == "erro" and "ContratoQuebrado" in erro and "estação 493" in erro
    assert [s.status for s in await _saude(sm)] == ["falha"]


async def test_estacao_com_erro_da_origem_e_pulada_e_a_saude_e_degradada(sm):
    srv = Servidor()
    srv.serie_status["46"] = 500
    async with srv.cliente() as cliente:
        status = await executor(sm, Relogio(T)).executar(cfg(), cliente)
    assert status == "degradada"
    assert (await um(sm, "SELECT count(DISTINCT codigo) FROM clima.observacao"))[0][0] == 8
    [(st, erro)] = await um(sm, "SELECT status, erro FROM clima.coleta_execucao")
    assert st == "ok" and erro.startswith("1 de 9 itens com falha")
    assert [s.status for s in await _saude(sm)] == ["degradada"]


async def test_orcamento_esgotado_a_seguinte_continua_da_proxima_estacao(sm):
    """Orçamento de 61 s = prazo de 1 s: com 0,3 s por estação cabem 3 ou 4; a cortada não conta."""
    relogio = Relogio(T)
    ex = executor(sm, relogio)
    c = cfg(FUNCEME_ORCAMENTO_S="61")
    srv = Servidor(atraso_serie=0.3)
    t0 = time.monotonic()
    async with srv.cliente() as cliente:
        assert await ex.executar(c, cliente) == "ok"
    assert time.monotonic() - t0 < 5
    lidas = (await ex.cursor("funceme"))["indice"]
    assert 0 < lidas < 9 and len(srv.series) in (lidas, lidas + 1)
    assert (await um(sm, "SELECT count(DISTINCT codigo) FROM clima.observacao"))[0][0] == lidas
    relogio.avancar(minutes=60)
    srv2 = Servidor()
    async with srv2.cliente() as cliente:
        assert await ex.executar(c, cliente) == "ok"
    assert srv2.series[0] == CODIGOS[lidas] and sorted(srv2.series, key=int) == CODIGOS
    assert (await ex.cursor("funceme"))["indice"] == lidas


async def test_descoberta_indisponivel_usa_a_reserva_e_depois_de_8_dias_falha(sm):
    relogio = Relogio(T)
    ex = executor(sm, relogio)
    c = cfg(relogio)
    async with Servidor().cliente() as cliente:                        # 1ª execução: grava o catálogo de reserva
        assert await ex.executar(c, cliente) == "ok"
    assert len((await ex.cursor("funceme"))["catalogo"]["estacoes"]) == 9

    relogio.avancar(days=3)
    srv = Servidor()
    srv.descoberta_status["41:2"] = 500
    async with srv.cliente() as cliente:
        assert await ex.executar(c, cliente) == "degradada"
    assert srv.series == CODIGOS                                       # séries consultadas com o catálogo de reserva
    [(erro,)] = await um(sm, "SELECT erro FROM clima.coleta_execucao ORDER BY id DESC LIMIT 1")
    assert "reserva de 3 dia(s)" in erro

    relogio.avancar(days=5)                                            # catálogo agora com 8 dias
    srv = Servidor()
    srv.descoberta_status["41:2"] = 500
    async with srv.cliente() as cliente:
        assert await ex.executar(c, cliente) == "falha"
    assert srv.series == []
    [(erro,)] = await um(sm, "SELECT erro FROM clima.coleta_execucao ORDER BY id DESC LIMIT 1")
    assert "sem catálogo de reserva válido" in erro
