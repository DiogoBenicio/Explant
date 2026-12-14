"""Job diário: apaga inbox e outbox já enviada com mais de N dias (design D6)."""
from __future__ import annotations

import asyncio
from typing import Any

import structlog
from sqlalchemy import text

from .comum import motivo_falha, schema_valido

log = structlog.get_logger("explant.limpeza")

DIAS_PADRAO = 7
INTERVALO_DIARIO_S = 24 * 3600


async def limpar(
    sessionmaker: Any, schema: str, dias: int = DIAS_PADRAO, outbox: bool = True, inbox: bool = True
) -> dict[str, int]:
    """Apaga `inbox.processado_em` e `outbox.enviado_em` mais velhos que `dias`. Devolve as contagens.

    `inbox=False` / `outbox=False` pulam a tabela que o schema não tem (ex.: gateway sem inbox).
    """
    s = schema_valido(schema)
    corte = "now() - make_interval(days => :dias)"
    apagados: dict[str, int] = {}
    async with sessionmaker.begin() as sessao:
        if inbox:
            r = await sessao.execute(text(f"DELETE FROM {s}.inbox WHERE processado_em < {corte}"), {"dias": dias})
            apagados["inbox"] = r.rowcount
        if outbox:
            r = await sessao.execute(
                text(f"DELETE FROM {s}.outbox WHERE enviado_em IS NOT NULL AND enviado_em < {corte}"),
                {"dias": dias},
            )
            apagados["outbox"] = r.rowcount
    return apagados


async def executar_diario(
    sessionmaker: Any, schema: str, dias: int = DIAS_PADRAO, outbox: bool = True, inbox: bool = True,
    intervalo_s: float = INTERVALO_DIARIO_S,
) -> None:
    """Laço do serviço (rode como task): limpa na partida e a cada `intervalo_s`. Falha não derruba o laço."""
    while True:
        try:
            log.info("limpeza", schema=schema, apagados=await limpar(sessionmaker, schema, dias, outbox, inbox))
        except Exception as exc:  # noqa: BLE001 - tenta de novo no próximo ciclo
            log.error("limpeza_falhou", schema=schema, erro=motivo_falha(exc))
        await asyncio.sleep(intervalo_s)
