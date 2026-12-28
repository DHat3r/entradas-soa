"""guarda el organizador de cada entrada

Revision ID: 0002
Revises: 0001
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import UUID

revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("entradas", sa.Column("organizador_id", UUID(as_uuid=True), nullable=True))


def downgrade() -> None:
    op.drop_column("entradas", "organizador_id")
