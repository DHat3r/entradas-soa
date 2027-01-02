"""Outbox transaccional: el evento se guarda junto con el cambio de estado y se publica después.

Publicar directo en RabbitMQ no es parte de la transacción: si el servicio cae entre publicar y el
commit, el evento sale y el estado no cambia. Guardándolo en una tabla en la misma transacción,
quedan las dos cosas o ninguna. La entrega es al menos una vez: si cae después de publicar y antes
de borrar la fila, se publica otra vez con el mismo id.
"""

import asyncio
import logging
import uuid
from datetime import datetime, timedelta

from sqlalchemy import BigInteger, DateTime, Identity, Index, Integer, String, func, select
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import Mapped, declared_attr, mapped_column

from basedatos import Sesiones

LOTE = 50
INTERVALO_SEGUNDOS = 0.5
ESPERA_MAXIMA_SEGUNDOS = 60

log = logging.getLogger("outbox")


class EventoPendienteMixin:
    """Columnas de la tabla. Cada servicio la declara con su propia Base."""

    __tablename__ = "eventos_pendientes"

    @declared_attr.directive
    def __table_args__(cls):
        # Un índice nuevo por modelo: un mismo objeto no puede pertenecer a dos tablas.
        return (Index("ix_eventos_pendientes_proximo", "proximo_intento_en", "secuencia"),)

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    tipo: Mapped[str] = mapped_column(String(80))
    datos: Mapped[dict] = mapped_column(JSONB)
    creado_en: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    # El orden lo da la base: dentro de una transacción todas las filas comparten creado_en.
    secuencia: Mapped[int] = mapped_column(BigInteger, Identity())
    intentos: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    proximo_intento_en: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )


def encolar(sesion: AsyncSession, modelo, tipo: str, datos: dict) -> None:
    """Agrega el evento a la sesión. Se guarda con el commit de quien llama."""
    sesion.add(modelo(tipo=tipo, datos=datos))


async def despachar_pendientes(bus, sesiones: Sesiones, modelo, lote: int = LOTE) -> int:
    """Publica los eventos que toca enviar. Devuelve cuántos publicó."""
    publicados = 0
    async with sesiones() as sesion:
        # SKIP LOCKED: otro despachador toma filas distintas en vez de publicar las mismas.
        filas = (
            await sesion.scalars(
                select(modelo)
                .where(modelo.proximo_intento_en <= func.now())
                .order_by(modelo.secuencia)
                .limit(lote)
                .with_for_update(skip_locked=True)
            )
        ).all()
        for fila in filas:
            try:
                await bus.publicar(fila.tipo, fila.datos, evento_id=fila.id)
            except Exception as error:
                fila.intentos += 1
                # El exponente se acota para no calcular potencias enormes tras una caída larga.
                espera = min(2 ** min(fila.intentos - 1, 10), ESPERA_MAXIMA_SEGUNDOS)
                ahora = func.clock_timestamp(type_=DateTime(timezone=True))
                fila.proximo_intento_en = ahora + timedelta(seconds=espera)
                log.warning(
                    "No se pudo publicar %s (%s), intento %s",
                    fila.tipo,
                    type(error).__name__,
                    fila.intentos,
                )
            else:
                await sesion.delete(fila)
                publicados += 1
        await sesion.commit()
    return publicados


async def tarea_de_outbox(
    bus, sesiones: Sesiones, modelo, intervalo: float = INTERVALO_SEGUNDOS
) -> None:
    while True:
        try:
            # Un lote completo indica que puede quedar más: sigue sin esperar.
            if await despachar_pendientes(bus, sesiones, modelo) >= LOTE:
                continue
        except Exception:
            log.exception("Error al despachar eventos pendientes")
        await asyncio.sleep(intervalo)
