"""ip_hash no recibo do pedido (limite de simulações em andamento por IP, design D4)

Revision ID: 0003
Revises: 0002
"""
from alembic import op

revision = "0003"
down_revision = "0002"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # nulo nos recibos antigos
    op.execute("ALTER TABLE gateway.simulacao_pedido ADD COLUMN IF NOT EXISTS ip_hash text")
    op.execute("CREATE INDEX IF NOT EXISTS simulacao_pedido_ip_hash_idx "
               "ON gateway.simulacao_pedido (ip_hash, criado_em)")


def downgrade() -> None:
    op.execute("DROP INDEX IF EXISTS gateway.simulacao_pedido_ip_hash_idx")
    op.execute("ALTER TABLE gateway.simulacao_pedido DROP COLUMN IF EXISTS ip_hash")
