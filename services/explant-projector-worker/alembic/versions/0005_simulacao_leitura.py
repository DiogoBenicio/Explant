"""leitura.simulacao: estado, transições, resultado e erro das simulações

Revision ID: 0005
Revises: 0004
"""
from alembic import op

revision = "0005"
down_revision = "0004"


def upgrade() -> None:
    # Criada pelo explant_projector (dono de `leitura`); o gateway lê pelos default privileges.
    op.execute(
        "CREATE TABLE IF NOT EXISTS leitura.simulacao ("
        "id uuid PRIMARY KEY, status text NOT NULL, seq integer NOT NULL, "
        "transicoes jsonb NOT NULL DEFAULT '[]'::jsonb, resultado jsonb, erro jsonb, "
        "atualizado_em timestamptz NOT NULL DEFAULT now())"
    )
    op.execute("CREATE INDEX IF NOT EXISTS simulacao_atualizado_em_idx ON leitura.simulacao (atualizado_em)")


def downgrade() -> None:
    op.execute("DROP TABLE IF EXISTS leitura.simulacao")
