"""recibo do pedido de simulação (design D4)

Revision ID: 0002
Revises: 0001
"""
from alembic import op

revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        "CREATE TABLE IF NOT EXISTS gateway.simulacao_pedido ("
        "id uuid PRIMARY KEY, criado_em timestamptz NOT NULL DEFAULT now())"
    )
    op.execute(
        "CREATE INDEX IF NOT EXISTS simulacao_pedido_criado_em_idx ON gateway.simulacao_pedido (criado_em)"
    )


def downgrade() -> None:
    op.execute("DROP TABLE IF EXISTS gateway.simulacao_pedido")
