"""Rotina diária do clima (design D4): partições futuras, retenção e tabelas auxiliares."""
from __future__ import annotations

import asyncio
import os
import re
from datetime import date

import structlog
from sqlalchemy import text

from explant_shared.comum import motivo_falha

log = structlog.get_logger("explant.retencao")

INTERVALO_DIARIO_S = 24 * 3600
RETENCAO_PADRAO_DIAS = 730
AUX_HORAS = 48
_PARTICAO = re.compile(r"^observacao_p(\d{4})(\d{2})$")


def aux_horas() -> int:
    """48 h, ou a janela de coleta + 1 h se for maior: as brutas precisam cobrir toda hora reagregável."""
    try:
        janela = int(os.environ.get("WEATHER_JANELA_HORAS") or 0)
    except ValueError:
        janela = 0
    return max(AUX_HORAS, janela + 1)


def retencao_dias() -> int:
    return int(os.environ.get("WEATHER_RETENCAO_DIAS") or RETENCAO_PADRAO_DIAS)


def _fim_do_mes(ano: int, mes: int) -> date:
    return date(ano + (mes == 12), mes % 12 + 1, 1)


async def garantir_particoes(sessionmaker, a_frente: int = 2) -> None:
    """Cria as partições do mês atual e dos `a_frente` seguintes (idempotente)."""
    async with sessionmaker.begin() as sessao:
        await sessao.execute(text("SELECT clima.criar_particoes_antecipadas(:n)"), {"n": a_frente})


async def descartar_particoes_vencidas(sessionmaker, dias: int) -> list[str]:
    """DROP das partições cujo mês inteiro terminou há mais de `dias` dias."""
    async with sessionmaker.begin() as sessao:
        corte = (await sessao.execute(text("SELECT (now() AT TIME ZONE 'UTC')::date - CAST(:d AS integer)"), {"d": dias})).scalar_one()
        nomes = (await sessao.execute(text(
            "SELECT c.relname FROM pg_inherits i JOIN pg_class c ON c.oid = i.inhrelid "
            "JOIN pg_class p ON p.oid = i.inhparent JOIN pg_namespace n ON n.oid = p.relnamespace "
            "WHERE n.nspname = 'clima' AND p.relname = 'observacao' AND c.relkind = 'r'"))).scalars().all()
        vencidas = []
        for nome in sorted(nomes):
            m = _PARTICAO.match(nome)
            if m and _fim_do_mes(int(m[1]), int(m[2])) <= corte:
                await sessao.execute(text(f'DROP TABLE clima."{nome}"'))
                vencidas.append(nome)
    return vencidas


async def limpar_auxiliares(sessionmaker, dias: int) -> dict[str, int]:
    async with sessionmaker.begin() as sessao:
        aux = await sessao.execute(
            text("DELETE FROM clima.leitura_bruta_aux WHERE recebido_em < now() - make_interval(hours => :h)"),
            {"h": aux_horas()})
        exe = await sessao.execute(
            text("DELETE FROM clima.coleta_execucao WHERE inicio < now() - make_interval(days => :d)"),
            {"d": dias})
    return {"leitura_bruta_aux": aux.rowcount, "coleta_execucao": exe.rowcount}


async def executar_retencao(sessionmaker, dias: int | None = None) -> dict:
    dias = retencao_dias() if dias is None else dias
    await garantir_particoes(sessionmaker)
    particoes = await descartar_particoes_vencidas(sessionmaker, dias)
    return {"particoes_descartadas": particoes, **await limpar_auxiliares(sessionmaker, dias)}


async def executar_diario(sessionmaker, intervalo_s: float = INTERVALO_DIARIO_S) -> None:
    """Laço do serviço (rode como task): roda na partida e a cada `intervalo_s`. Falha não derruba o laço."""
    while True:
        try:
            log.info("retencao", **await executar_retencao(sessionmaker))
        except Exception as exc:  # noqa: BLE001 - tenta de novo no próximo ciclo
            log.error("retencao_falhou", erro=motivo_falha(exc))
        await asyncio.sleep(intervalo_s)
