import uuid
from datetime import datetime

from basedatos.outbox import EventoPendienteMixin
from sqlalchemy import DateTime, Index, Integer, String, UniqueConstraint, func
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


class Base(DeclarativeBase):
    pass


class EventoPendiente(EventoPendienteMixin, Base):
    """Eventos por publicar. Se guardan en la misma transacción que el cambio que avisan."""


class Asignacion(Base):
    """Permiso de un validador para controlar la puerta de un evento."""

    __tablename__ = "asignaciones"
    __table_args__ = (Index("ix_asignaciones_validador_id", "validador_id"),)

    evento_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True)
    validador_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True)
    organizador_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    # Copias: la puerta debe seguir funcionando aunque auth o eventos estén caídos.
    validador_nombre: Mapped[str] = mapped_column(String(120))
    validador_correo: Mapped[str] = mapped_column(String(254))
    evento_nombre: Mapped[str] = mapped_column(String(160))
    evento_lugar: Mapped[str] = mapped_column(String(160))
    evento_fecha: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    creada_en: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class Entrada(Base):
    __tablename__ = "entradas"
    __table_args__ = (
        # Evita emitir dos veces la misma entrada si el evento llega repetido.
        UniqueConstraint("reserva_id", "numero", name="entradas_reserva_numero_key"),
        Index("ix_entradas_cliente_id", "cliente_id"),
        Index("ix_entradas_evento_id", "evento_id"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    reserva_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    numero: Mapped[int] = mapped_column(Integer)
    cliente_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    cliente_correo: Mapped[str] = mapped_column(String(254))
    evento_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    evento_nombre: Mapped[str] = mapped_column(String(160))
    sector_nombre: Mapped[str] = mapped_column(String(80))
    # Vacío en entradas emitidas antes de guardar este dato: solo las valida la puerta.
    organizador_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    usada_en: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    emitida_en: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
