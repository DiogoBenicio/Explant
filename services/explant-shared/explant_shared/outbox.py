"""Outbox transacional (design D5): a mensagem é gravada na mesma transação do efeito."""
from __future__ import annotations

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from explant_shared.comum import schema_valido as _schema_valido
from explant_shared.envelope import Envelope


def canal_notify(schema: str) -> str:
    """Canal LISTEN/NOTIFY do relay do schema."""
    return f"{_schema_valido(schema)}_outbox"


def ddl_outbox(schema: str) -> list[str]:
    """Comandos DDL (idempotentes) da tabela outbox do schema, para init ou migração.

    Além das colunas do design D5, guarda `exchange` e `routing_key` de destino.
    """
    s = _schema_valido(schema)
    return [
        f"CREATE SCHEMA IF NOT EXISTS {s}",
        f"""CREATE TABLE IF NOT EXISTS {s}.outbox (
            id bigserial PRIMARY KEY,
            envelope jsonb NOT NULL,
            exchange text NOT NULL,
            routing_key text NOT NULL,
            criado_em timestamptz NOT NULL DEFAULT now(),
            enviado_em timestamptz,
            tentativas integer NOT NULL DEFAULT 0
        )""",
        f"CREATE INDEX IF NOT EXISTS outbox_pendentes ON {s}.outbox (id) WHERE enviado_em IS NULL",
    ]


async def criar_outbox(conexao, schema: str) -> None:
    """Executa `ddl_outbox` numa AsyncConnection/AsyncSession."""
    for comando in ddl_outbox(schema):
        await conexao.execute(text(comando))


async def gravar_na_outbox(
    sessao: AsyncSession,
    envelope: Envelope,
    exchange: str,
    routing_key: str,
    schema: str = "public",
) -> None:
    """Grava a mensagem na outbox dentro da transação da `sessao` (sem commit).

    Se a transação sofrer rollback, a linha some e nada é publicado. O NOTIFY
    também só é entregue no commit.
    """
    s = _schema_valido(schema)
    await sessao.execute(
        text(
            f"INSERT INTO {s}.outbox (envelope, exchange, routing_key) "
            "VALUES (CAST(:env AS jsonb), :ex, :rk)"
        ),
        {"env": envelope.para_json(), "ex": exchange, "rk": routing_key},
    )
    await sessao.execute(text("SELECT pg_notify(:canal, '')"), {"canal": canal_notify(s)})
