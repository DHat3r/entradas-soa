"""crea la tabla de eventos pendientes de publicar (outbox)

Revision ID: 0004
Revises: 0003
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB, UUID

revision = "0004"
down_revision = "0003"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "eventos_pendientes",
        sa.Column("id", UUID(as_uuid=True), primary_key=True),
        sa.Column("tipo", sa.String(80), nullable=False),
        sa.Column("datos", JSONB(), nullable=False),
        sa.Column(
            "creado_en", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column("secuencia", sa.BigInteger(), sa.Identity(), nullable=False),
        sa.Column("intentos", sa.Integer(), server_default="0", nullable=False),
        sa.Column(
            "proximo_intento_en",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
    )
    op.create_index(
        "ix_eventos_pendientes_proximo",
        "eventos_pendientes",
        ["proximo_intento_en", "secuencia"],
    )


def downgrade() -> None:
    op.drop_table("eventos_pendientes")
