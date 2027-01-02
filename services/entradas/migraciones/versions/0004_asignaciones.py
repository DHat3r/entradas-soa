"""crea las asignaciones de validadores a eventos

Revision ID: 0004
Revises: 0003
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import UUID

revision = "0004"
down_revision = "0003"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "asignaciones",
        sa.Column("evento_id", UUID(as_uuid=True), primary_key=True),
        sa.Column("validador_id", UUID(as_uuid=True), primary_key=True),
        sa.Column("organizador_id", UUID(as_uuid=True), nullable=False),
        sa.Column("validador_nombre", sa.String(120), nullable=False),
        sa.Column("validador_correo", sa.String(254), nullable=False),
        sa.Column("evento_nombre", sa.String(160), nullable=False),
        sa.Column("evento_lugar", sa.String(160), nullable=False),
        sa.Column("evento_fecha", sa.DateTime(timezone=True), nullable=False),
        sa.Column(
            "creada_en", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
    )
    op.create_index("ix_asignaciones_validador_id", "asignaciones", ["validador_id"])
    op.create_index("ix_entradas_evento_id", "entradas", ["evento_id"])


def downgrade() -> None:
    op.drop_index("ix_entradas_evento_id", "entradas")
    op.drop_table("asignaciones")
