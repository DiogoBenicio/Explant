"""Índices de consulta em leitura.estacao: (lat, lon) e (uf)

Revision ID: 0004
Revises: 0003
"""
from alembic import op

revision = "0004"
down_revision = "0003"


def upgrade() -> None:
    op.execute("CREATE INDEX IF NOT EXISTS estacao_lat_lon_idx ON leitura.estacao (lat, lon)")
    op.execute("CREATE INDEX IF NOT EXISTS estacao_uf_idx ON leitura.estacao (uf)")


def downgrade() -> None:
    op.execute("DROP INDEX IF EXISTS leitura.estacao_uf_idx")
    op.execute("DROP INDEX IF EXISTS leitura.estacao_lat_lon_idx")
