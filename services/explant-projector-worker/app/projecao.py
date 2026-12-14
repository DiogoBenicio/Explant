"""Handler de pipeline.ping: upsert em leitura.pings tolerando fora de ordem."""
from __future__ import annotations

import structlog
from sqlalchemy import text

from explant_shared.envelope import Envelope

log = structlog.get_logger()

# O registro só é sobrescrito por um occurred_at mais novo; o atraso é calculado pelo banco.
UPSERT = text(
    "INSERT INTO leitura.pings (message_id, sequencia, occurred_at, projetado_em) "
    "VALUES (:id, :seq, :occ, now()) "
    "ON CONFLICT (message_id) DO UPDATE SET sequencia = EXCLUDED.sequencia, "
    "occurred_at = EXCLUDED.occurred_at, projetado_em = EXCLUDED.projetado_em "
    "WHERE EXCLUDED.occurred_at > leitura.pings.occurred_at"
)


async def projetar_ping(sessao, env: Envelope, payload) -> None:
    await sessao.execute(UPSERT, {"id": env.message_id, "seq": payload.sequencia, "occ": env.occurred_at})
    log.info("ping_projetado", message_id=str(env.message_id), correlation_id=env.correlation_id, sequencia=payload.sequencia)
