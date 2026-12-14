"""outbox do gateway

Revision ID: 0001
Revises:
"""
from alembic import op

from explant_shared.outbox import ddl_outbox

revision = "0001"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    # o schema `gateway` já existe (init do banco); o papel não pode criar schemas
    for comando in ddl_outbox("gateway")[1:]:
        op.execute(comando)


def downgrade() -> None:
    op.execute("DROP TABLE IF EXISTS gateway.outbox")
