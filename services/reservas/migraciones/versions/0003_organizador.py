"""guarda el organizador del evento reservado

Revision ID: 0003
Revises: 0002
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import UUID

revision = "0003"
down_revision = "0002"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("reservas", sa.Column("organizador_id", UUID(as_uuid=True), nullable=True))


def downgrade() -> None:
    op.drop_column("reservas", "organizador_id")
