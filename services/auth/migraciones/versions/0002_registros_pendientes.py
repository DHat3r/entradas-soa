"""crea los registros por confirmar y la tabla de eventos pendientes de publicar (outbox)

Revision ID: 0002
Revises: 0001
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB, UUID

revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "registros_pendientes",
        sa.Column("token_hash", sa.String(64), primary_key=True),
        sa.Column("nombre", sa.String(120), nullable=False),
        sa.Column("correo", sa.String(254), nullable=False),
        sa.Column("password_hash", sa.String(255), nullable=False),
        sa.Column(
            "creado_en", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
    )
    op.create_index("ix_registros_pendientes_correo", "registros_pendientes", ["correo"])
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
    op.drop_table("registros_pendientes")
