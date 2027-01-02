"""Coordinación de la compra. Los estados y eventos están en docs/arquitectura.md.

Regla de esta saga: cada transición bloquea la fila, comprueba el estado esperado y guarda su
evento en la MISMA transacción (outbox). Una tarea lo publica después del commit.
- El cambio de estado y el aviso quedan los dos o ninguno: si RabbitMQ está caído, el evento
  espera en la tabla.
- Si otra transacción tiene la fila, SELECT FOR UPDATE espera y luego lee el estado nuevo.
  Un UPDATE ... WHERE estado = 'PAGANDO' no serviría: en READ COMMITTED, si la versión visible
  de la fila no cumple el WHERE, no espera el bloqueo y afecta 0 filas (hay un test de esto).
- Si el mensaje entrante está repetido, el estado ya no es el esperado y no se hace nada.
- Si un mensaje se pierde, la tarea de reparación reenvía el paso: repetirlo es seguro.
"""

import asyncio
import logging
import uuid
from datetime import UTC, datetime, timedelta
from typing import Literal

from basedatos import Sesiones
from basedatos.outbox import encolar
from mensajeria import ErrorDeNegocio, SinRespuesta, exigir_rol
from pydantic import BaseModel, Field
from sqlalchemy import and_, func, or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.modelos import EventoPendiente, Reserva

PLAZO_DE_PAGO = timedelta(minutes=10)
TIEMPO_PARA_APARTAR_SEGUNDOS = 3.0  # Menos que los 5 s que espera el gateway.
INTERVALO_VENCIMIENTO_SEGUNDOS = 15
LOTE_VENCIMIENTO = 100
INTERVALO_REPARACION_SEGUNDOS = 30
MAX_RESERVAS_SIN_PAGAR = 3
MARGEN_REPARACION = timedelta(minutes=2)

NO_SE_PUDO_APARTAR = "No pudimos apartar tus entradas, intenta de nuevo"

log = logging.getLogger("reservas")


class ReservaNueva(BaseModel):
    sector_id: uuid.UUID
    cantidad: int = Field(ge=1, le=6)


class ReservaPorId(BaseModel):
    reserva_id: uuid.UUID


class PedidoDePago(ReservaPorId):
    resultado_simulado: Literal["aprobar", "rechazar"]


class AvisoDeReserva(BaseModel):
    reserva_id: uuid.UUID


def a_dict(reserva: Reserva) -> dict:
    return {
        "id": str(reserva.id),
        "estado": reserva.estado,
        "cantidad": reserva.cantidad,
        "monto_clp": reserva.monto_clp,
        "evento_id": str(reserva.evento_id) if reserva.evento_id else None,
        "evento_nombre": reserva.evento_nombre,
        "sector_nombre": reserva.sector_nombre,
        "vence_en": reserva.vence_en.isoformat(),
    }


def _cancelacion(sesion: AsyncSession, reserva: Reserva, motivo: str) -> None:
    # Queda pendiente hasta que eventos confirme: si el mensaje se pierde, la reparación lo reenvía.
    reserva.liberacion_pendiente = True
    reserva.transicion_en = datetime.now(UTC)
    encolar(
        sesion,
        EventoPendiente,
        "reserva.cancelada",
        {"reserva_id": str(reserva.id), "sector_id": str(reserva.sector_id), "motivo": motivo},
    )


async def _transicion(sesion: AsyncSession, reserva_id, desde: str, hacia: str, **cambios):
    """Cambia de estado solo si sigue en el esperado. Devuelve la reserva o None si no aplicó."""
    # El filtro es solo por id para que espere a quien tenga la fila y lea su versión más nueva.
    reserva = await sesion.scalar(select(Reserva).where(Reserva.id == reserva_id).with_for_update())
    if reserva is None or reserva.estado != desde:
        return None
    reserva.estado = hacia
    for campo, valor in cambios.items():
        setattr(reserva, campo, valor)
    return reserva


def _encolar_confirmacion(sesion: AsyncSession, reserva: Reserva) -> None:
    encolar(
        sesion,
        EventoPendiente,
        "reserva.confirmada",
        {
            "reserva_id": str(reserva.id),
            "cliente_id": str(reserva.cliente_id),
            "cliente_correo": reserva.cliente_correo,
            "evento_id": str(reserva.evento_id),
            "evento_nombre": reserva.evento_nombre,
            "sector_nombre": reserva.sector_nombre,
            "cantidad": reserva.cantidad,
            # Vacío solo en reservas creadas antes de guardar este dato.
            "organizador_id": str(reserva.organizador_id) if reserva.organizador_id else None,
        },
    )


def _encolar_solicitud_de_pago(sesion: AsyncSession, reserva: Reserva) -> None:
    encolar(
        sesion,
        EventoPendiente,
        "pago.solicitado",
        {
            "reserva_id": str(reserva.id),
            "monto_clp": reserva.monto_clp,
            "resultado_simulado": reserva.resultado_simulado,
        },
    )


async def vencer_reservas(sesiones: Sesiones) -> int:
    """Libera las reservas cuyo plazo pasó. Devuelve cuántas venció."""
    async with sesiones() as sesion:
        # SKIP LOCKED: si otra transacción tiene la fila (por ejemplo, un pago), no la espera.
        vencidas = (
            await sesion.scalars(
                select(Reserva)
                .where(
                    Reserva.estado.in_(("CREADA", "PENDIENTE_PAGO")),
                    Reserva.vence_en <= datetime.now(UTC),
                )
                .limit(LOTE_VENCIMIENTO)
                .with_for_update(skip_locked=True)
            )
        ).all()
        for reserva in vencidas:
            # Una reserva CREADA vencida significa que el servicio cayó mientras apartaba.
            sin_apartar = reserva.estado == "CREADA"
            reserva.estado = "CANCELADA" if sin_apartar else "VENCIDA"
            _cancelacion(sesion, reserva, "error" if sin_apartar else "vencida")
        await sesion.commit()
    return len(vencidas)


async def reparar_reservas(sesiones: Sesiones) -> int:
    """Reenvía los pasos atascados. Devuelve cuántos reenvió.

    Si un mensaje agota sus intentos pasa a fallidos y la reserva quedaría detenida. Repetir es
    seguro: pagos conserva su resultado, entradas no emite dos veces, notificaciones no reenvía
    el correo y eventos no libera dos veces.
    """
    ahora = datetime.now(UTC)
    async with sesiones() as sesion:
        atascadas = (
            await sesion.scalars(
                select(Reserva)
                .where(
                    or_(
                        Reserva.estado == "PAGANDO",
                        and_(Reserva.estado == "CONFIRMADA", Reserva.entradas_emitidas.is_(False)),
                        Reserva.liberacion_pendiente.is_(True),
                    ),
                    Reserva.transicion_en <= ahora - MARGEN_REPARACION,
                )
                .limit(LOTE_VENCIMIENTO)
                .with_for_update(skip_locked=True)
            )
        ).all()
        for reserva in atascadas:
            log.warning("Reenviando paso atascado de la reserva %s", reserva.id)
            if reserva.liberacion_pendiente:
                _cancelacion(sesion, reserva, "reintento")
            elif reserva.estado == "PAGANDO":
                _encolar_solicitud_de_pago(sesion, reserva)
            else:
                _encolar_confirmacion(sesion, reserva)
            reserva.transicion_en = ahora
        await sesion.commit()
    return len(atascadas)


async def tarea_de_reparacion(sesiones: Sesiones) -> None:
    while True:
        try:
            await reparar_reservas(sesiones)
        except Exception:
            log.exception("Error al reparar reservas")
        await asyncio.sleep(INTERVALO_REPARACION_SEGUNDOS)


async def tarea_de_vencimiento(sesiones: Sesiones) -> None:
    while True:
        try:
            await vencer_reservas(sesiones)
        except Exception:
            # Se reintenta en la siguiente vuelta: un fallo puntual no debe detener la tarea.
            log.exception("Error al vencer reservas")
        await asyncio.sleep(INTERVALO_VENCIMIENTO_SEGUNDOS)


async def _exigir_cupo_de_reservas(sesion: AsyncSession, cliente_id: uuid.UUID) -> None:
    """Impide que un cliente acapare cupos reservando una y otra vez sin pagar."""
    # Bloqueo por cliente hasta el commit: sin él, dos pedidos simultáneos contarían lo mismo
    # y ambos pasarían. No hay una fila que bloquear, porque la que se cuenta aún no existe.
    await sesion.execute(
        select(func.pg_advisory_xact_lock(func.hashtextextended(str(cliente_id), 0)))
    )
    sin_pagar = await sesion.scalar(
        select(func.count())
        .select_from(Reserva)
        .where(
            Reserva.cliente_id == cliente_id,
            or_(
                Reserva.estado == "PAGANDO",
                and_(
                    Reserva.estado.in_(("CREADA", "PENDIENTE_PAGO")),
                    Reserva.vence_en > datetime.now(UTC),
                ),
            ),
        )
    )
    if sin_pagar >= MAX_RESERVAS_SIN_PAGAR:
        raise ErrorDeNegocio(
            "conflicto",
            f"Tienes {MAX_RESERVAS_SIN_PAGAR} reservas sin pagar: paga una o espera a que venzan",
        )


def registrar_saga(bus, sesiones: Sesiones) -> None:
    @bus.accion("crear")
    async def crear(datos: dict, identidad) -> dict:
        exigir_rol(identidad, "cliente")
        nueva = ReservaNueva(**datos)
        # Se guarda antes de pedir cupos: si este servicio cae a la mitad, queda un rastro
        # que el vencimiento puede compensar.
        reserva = Reserva(
            id=uuid.uuid4(),
            cliente_id=uuid.UUID(identidad["usuario_id"]),
            cliente_correo=identidad["correo"],
            sector_id=nueva.sector_id,
            cantidad=nueva.cantidad,
            estado="CREADA",
            vence_en=datetime.now(UTC) + PLAZO_DE_PAGO,
        )
        async with sesiones() as sesion:
            await _exigir_cupo_de_reservas(sesion, reserva.cliente_id)
            sesion.add(reserva)
            await sesion.commit()

        pedido = {
            "reserva_id": str(reserva.id),
            "sector_id": str(reserva.sector_id),
            "cantidad": reserva.cantidad,
        }
        try:
            cupos = await bus.pedir(
                "eventos", "apartar_cupos", pedido, tiempo=TIEMPO_PARA_APARTAR_SEGUNDOS
            )
        except ErrorDeNegocio as error:
            incierto = error.codigo == "interno"
            async with sesiones() as sesion:
                # Un error de negocio revirtió en eventos y no hay nada que liberar. Con un error
                # interno no se sabe si alcanzó a confirmar, así que se compensa.
                cancelada = await _transicion(sesion, reserva.id, "CREADA", "CANCELADA")
                if cancelada and incierto:
                    _cancelacion(sesion, cancelada, "error")
                await sesion.commit()
            if incierto:
                raise ErrorDeNegocio("no_disponible", NO_SE_PUDO_APARTAR) from error
            raise
        except SinRespuesta as error:
            # No se sabe si alcanzó a apartar, así que se compensa de todos modos.
            async with sesiones() as sesion:
                cancelada = await _transicion(sesion, reserva.id, "CREADA", "CANCELADA")
                if cancelada:
                    _cancelacion(sesion, cancelada, "error")
                await sesion.commit()
            raise ErrorDeNegocio("no_disponible", NO_SE_PUDO_APARTAR) from error

        async with sesiones() as sesion:
            # El monto lo calcula el servidor con el precio de eventos, nunca el cliente.
            confirmada = await _transicion(
                sesion,
                reserva.id,
                "CREADA",
                "PENDIENTE_PAGO",
                evento_id=uuid.UUID(cupos["evento_id"]),
                evento_nombre=cupos["evento_nombre"],
                sector_nombre=cupos["sector_nombre"],
                organizador_id=uuid.UUID(cupos["organizador_id"]),
                monto_clp=cupos["precio_clp"] * reserva.cantidad,
                vence_en=datetime.now(UTC) + PLAZO_DE_PAGO,
            )
            await sesion.commit()
        if confirmada is None:
            raise ErrorDeNegocio("conflicto", "La reserva ya no está disponible")
        return a_dict(confirmada)

    @bus.accion("pagar")
    async def pagar(datos: dict, identidad) -> dict:
        exigir_rol(identidad, "cliente")
        pedido = PedidoDePago(**datos)
        cliente_id = uuid.UUID(identidad["usuario_id"])
        async with sesiones() as sesion:
            # La condición de vence_en resuelve la carrera entre pagar y vencer.
            reserva = await sesion.scalar(
                update(Reserva)
                .where(
                    Reserva.id == pedido.reserva_id,
                    Reserva.cliente_id == cliente_id,
                    Reserva.estado == "PENDIENTE_PAGO",
                    Reserva.vence_en > datetime.now(UTC),
                )
                .values(
                    estado="PAGANDO",
                    resultado_simulado=pedido.resultado_simulado,
                    transicion_en=datetime.now(UTC),
                )
                .returning(Reserva)
            )
            if reserva is None:
                actual = await sesion.get(Reserva, pedido.reserva_id)
                if actual is None or actual.cliente_id != cliente_id:
                    raise ErrorDeNegocio("no_encontrado", "Reserva no encontrada")
                raise ErrorDeNegocio("conflicto", "Esta reserva ya no se puede pagar")
            _encolar_solicitud_de_pago(sesion, reserva)
            await sesion.commit()
        return a_dict(reserva)

    @bus.accion("detalle")
    async def detalle(datos: dict, identidad) -> dict:
        exigir_rol(identidad, "cliente")
        pedido = ReservaPorId(**datos)
        async with sesiones() as sesion:
            reserva = await sesion.get(Reserva, pedido.reserva_id)
        # Si es ajena, responde igual que si no existiera.
        if reserva is None or str(reserva.cliente_id) != identidad["usuario_id"]:
            raise ErrorDeNegocio("no_encontrado", "Reserva no encontrada")
        return a_dict(reserva)

    @bus.accion("listar_mias")
    async def listar_mias(datos: dict, identidad) -> list[dict]:
        exigir_rol(identidad, "cliente")
        async with sesiones() as sesion:
            reservas = (
                await sesion.scalars(
                    select(Reserva)
                    .where(Reserva.cliente_id == uuid.UUID(identidad["usuario_id"]))
                    .order_by(Reserva.creada_en.desc())
                )
            ).all()
        return [a_dict(reserva) for reserva in reservas]

    @bus.al_recibir("pago.aprobado")
    async def al_aprobar_pago(datos: dict) -> None:
        resultado = AvisoDeReserva.model_validate(datos)
        async with sesiones() as sesion:
            reserva = await _transicion(
                sesion,
                resultado.reserva_id,
                "PAGANDO",
                "CONFIRMADA",
                transicion_en=datetime.now(UTC),
            )
            if reserva:
                _encolar_confirmacion(sesion, reserva)
            await sesion.commit()

    @bus.al_recibir("cupos.liberados")
    async def al_liberar_cupos(datos: dict) -> None:
        resultado = AvisoDeReserva.model_validate(datos)
        async with sesiones() as sesion:
            await sesion.execute(
                update(Reserva)
                .where(Reserva.id == resultado.reserva_id)
                .values(liberacion_pendiente=False)
            )
            await sesion.commit()

    @bus.al_recibir("entradas.emitidas")
    async def al_emitir_entradas(datos: dict) -> None:
        resultado = AvisoDeReserva.model_validate(datos)
        async with sesiones() as sesion:
            await sesion.execute(
                update(Reserva)
                .where(Reserva.id == resultado.reserva_id)
                .values(entradas_emitidas=True)
            )
            await sesion.commit()

    @bus.al_recibir("pago.rechazado")
    async def al_rechazar_pago(datos: dict) -> None:
        resultado = AvisoDeReserva.model_validate(datos)
        async with sesiones() as sesion:
            reserva = await _transicion(sesion, resultado.reserva_id, "PAGANDO", "RECHAZADA")
            if reserva:
                _cancelacion(sesion, reserva, "rechazada")
            await sesion.commit()
