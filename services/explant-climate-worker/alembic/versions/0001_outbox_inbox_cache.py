"""outbox, inbox e cache da NASA POWER no schema climate

Revision ID: 0001
Revises:
"""
from alembic import op

from explant_shared.inbox import ddl_inbox
from explant_shared.outbox import ddl_outbox

revision = "0001"
down_revision = None


def upgrade() -> None:
    # o schema `climate` já existe (init do banco); o papel não pode criar schemas
    for comando in ddl_outbox("climate")[1:]:
        op.execute(comando)
    op.execute(ddl_inbox("climate"))
    # coordenada exata do comando (4 casas) e dia; `valores` guarda os 4 parâmetros da NASA POWER
    op.execute(
        "CREATE TABLE IF NOT EXISTS climate.nasa_cache ("
        "lat double precision NOT NULL, lon double precision NOT NULL, data date NOT NULL, "
        "valores jsonb NOT NULL, obtido_em timestamptz NOT NULL DEFAULT now(), "
        "PRIMARY KEY (lat, lon, data))"
    )


def downgrade() -> None:
    op.execute("DROP TABLE IF EXISTS climate.nasa_cache")
    op.execute("DROP TABLE IF EXISTS climate.inbox")
    op.execute("DROP TABLE IF EXISTS climate.outbox")
