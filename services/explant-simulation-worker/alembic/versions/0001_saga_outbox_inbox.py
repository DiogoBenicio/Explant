"""saga, outbox e inbox no schema simulacao (design D2)

Revision ID: 0001
Revises:
"""
from alembic import op

from explant_simulation.esquema import ddl_saga

revision = "0001"
down_revision = None


def upgrade() -> None:
    # o schema `simulacao` já existe (init do banco); o papel não pode criar schemas
    for comando in ddl_saga("simulacao"):
        op.execute(comando)


def downgrade() -> None:
    op.execute("DROP TABLE IF EXISTS simulacao.saga")
    op.execute("DROP TABLE IF EXISTS simulacao.inbox")
    op.execute("DROP TABLE IF EXISTS simulacao.outbox")
