"""inbox do projector e leitura.pings

Revision ID: 0001
Revises:
"""
from alembic import op

from explant_shared.inbox import ddl_inbox

revision = "0001"
down_revision = None


def upgrade() -> None:
    op.execute(ddl_inbox("projector"))
    # O papel explant_projector é dono do schema leitura; o ALTER DEFAULT PRIVILEGES do init
    # dá SELECT ao gateway e ao climate nesta tabela.
    op.execute(
        "CREATE TABLE IF NOT EXISTS leitura.pings ("
        "message_id uuid PRIMARY KEY, "
        "sequencia integer NOT NULL, "
        "occurred_at timestamptz NOT NULL, "
        "projetado_em timestamptz NOT NULL, "
        "atraso interval GENERATED ALWAYS AS (projetado_em - occurred_at) STORED)"
    )
    op.execute("CREATE INDEX IF NOT EXISTS pings_occurred_at_idx ON leitura.pings (occurred_at DESC)")


def downgrade() -> None:
    op.execute("DROP TABLE IF EXISTS leitura.pings")
    op.execute("DROP TABLE IF EXISTS projector.inbox")
