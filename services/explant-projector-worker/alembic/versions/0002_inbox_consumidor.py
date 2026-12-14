"""inbox por consumidor: coluna consumidor e PK (message_id, consumidor)

Revision ID: 0002
Revises: 0001
"""
from alembic import op

revision = "0002"
down_revision = "0001"


def upgrade() -> None:
    op.execute("ALTER TABLE projector.inbox ADD COLUMN IF NOT EXISTS consumidor text NOT NULL DEFAULT 'projector.events'")
    op.execute("ALTER TABLE projector.inbox DROP CONSTRAINT IF EXISTS inbox_pkey")
    op.execute("ALTER TABLE projector.inbox ADD PRIMARY KEY (message_id, consumidor)")


def downgrade() -> None:
    op.execute("ALTER TABLE projector.inbox DROP CONSTRAINT IF EXISTS inbox_pkey")
    op.execute("ALTER TABLE projector.inbox ADD PRIMARY KEY (message_id)")
    op.execute("ALTER TABLE projector.inbox DROP COLUMN IF EXISTS consumidor")
