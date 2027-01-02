import uuid
from datetime import datetime

from basedatos.outbox import EventoPendienteMixin
from sqlalchemy import CheckConstraint, DateTime, String, func
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

ROLES = ("cliente", "organizador", "validador")


class Base(DeclarativeBase):
    pass


class EventoPendiente(EventoPendienteMixin, Base):
    """Eventos por publicar. Se guardan en la misma transacción que el cambio que avisan."""


class RegistroPendiente(Base):
    """Un registro sin confirmar. La cuenta nace cuando el dueño del correo abre su enlace.

    Cada solicitud guarda su propia contraseña: si otra persona se registra con el mismo correo,
    no cambia la que eligió el dueño.
    """

    __tablename__ = "registros_pendientes"

    # Solo el hash: quien lea esta tabla no puede confirmar cuentas ajenas.
    token_hash: Mapped[str] = mapped_column(String(64), primary_key=True)
    nombre: Mapped[str] = mapped_column(String(120))
    correo: Mapped[str] = mapped_column(String(254), index=True)
    password_hash: Mapped[str] = mapped_column(String(255))
    creado_en: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class Usuario(Base):
    __tablename__ = "usuarios"
    __table_args__ = (
        CheckConstraint("rol IN ('cliente', 'organizador', 'validador')", name="rol_valido"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    nombre: Mapped[str] = mapped_column(String(120))
    correo: Mapped[str] = mapped_column(String(254), unique=True)
    password_hash: Mapped[str] = mapped_column(String(255))
    rol: Mapped[str] = mapped_column(String(20))
    creado_en: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
