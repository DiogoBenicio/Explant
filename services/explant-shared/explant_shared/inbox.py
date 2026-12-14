"""Inbox (design D6): `<schema>.inbox (message_id, consumidor, type, processado_em)`, PK (message_id, consumidor)."""
from __future__ import annotations

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from .comum import schema_valido
from .envelope import Envelope

identificador = schema_valido  # nome histórico; a validação é única, em `comum`


def ddl_inbox(schema: str) -> str:
    s = schema_valido(schema)
    return (
        f"CREATE TABLE IF NOT EXISTS {s}.inbox ("
        "message_id uuid NOT NULL, consumidor text NOT NULL, type text NOT NULL, "
        "processado_em timestamptz NOT NULL DEFAULT now(), "
        "PRIMARY KEY (message_id, consumidor))"
    )


async def registrar(session: AsyncSession, schema: str, env: Envelope, consumidor: str) -> bool:
    """Grava a mensagem na inbox, na transação da sessão.

    `consumidor` (nome da fila) separa os consumidores do mesmo schema: cada um aplica o efeito
    uma vez. True = primeira vez; False = duplicata (conflito de message_id+consumidor), sem efeito.
    """
    s = schema_valido(schema)
    r = await session.execute(
        text(
            f"INSERT INTO {s}.inbox (message_id, consumidor, type) VALUES (:id, :c, :type) "
            "ON CONFLICT (message_id, consumidor) DO NOTHING"
        ),
        {"id": env.message_id, "c": consumidor, "type": env.type},
    )
    return r.rowcount == 1
