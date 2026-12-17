"""Retenção da saga (design D6): apaga sagas finais com mais de N dias; inbox e outbox ficam com `explant_shared.limpeza`."""
from __future__ import annotations

import asyncio
from typing import Any

import structlog
from sqlalchemy import text

from explant_shared.comum import motivo_falha, schema_valido
from explant_shared.limpeza import DIAS_PADRAO, INTERVALO_DIARIO_S

log = structlog.get_logger("explant.limpeza")


async def limpar_sagas(sessionmaker: Any, schema: str, dias: int = DIAS_PADRAO) -> int:
    s = schema_valido(schema)
    async with sessionmaker.begin() as sessao:
        r = await sessao.execute(text(
            f"DELETE FROM {s}.saga WHERE status IN ('concluida', 'falhou') "
            "AND atualizado_em < now() - make_interval(days => :dias)"), {"dias": dias})
    return r.rowcount


async def executar_diario_sagas(sessionmaker: Any, schema: str, dias: int = DIAS_PADRAO,
                                intervalo_s: float = INTERVALO_DIARIO_S) -> None:
    while True:
        try:
            n = await limpar_sagas(sessionmaker, schema, dias)
            log.info("limpeza_sagas", apagadas=n)
        except Exception as e:  # noqa: BLE001
            log.error("limpeza_sagas_falhou", detalhe=motivo_falha(e))
        await asyncio.sleep(intervalo_s)
