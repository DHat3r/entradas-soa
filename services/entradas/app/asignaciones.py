"""Qué validador controla qué evento. Solo el organizador del evento asigna y quita."""

import uuid
from datetime import datetime

from basedatos import Sesiones
from mensajeria import ErrorDeNegocio, SinRespuesta, exigir_rol
from pydantic import BaseModel, Field
from sqlalchemy import delete, func, select
from sqlalchemy.dialects.postgresql import insert

from app.modelos import Asignacion, Entrada

# Son dos consultas seguidas y deben caber en los 5 s que espera el gateway.
TIEMPO_CONSULTA_SEGUNDOS = 2.0


class EventoPorId(BaseModel):
    evento_id: uuid.UUID


class NuevaAsignacion(EventoPorId):
    # El formato lo valida auth, que es quien conoce las cuentas.
    correo: str = Field(min_length=3, max_length=254)


class AsignacionPorId(EventoPorId):
    validador_id: uuid.UUID


def _validador(asignacion: Asignacion) -> dict:
    return {
        "id": str(asignacion.validador_id),
        "nombre": asignacion.validador_nombre,
        "correo": asignacion.validador_correo,
    }


def registrar_asignaciones(bus, sesiones: Sesiones) -> None:
    async def _consultar(servicio: str, accion: str, datos: dict, identidad: dict) -> dict:
        try:
            return await bus.pedir(
                servicio, accion, datos, identidad, tiempo=TIEMPO_CONSULTA_SEGUNDOS
            )
        except SinRespuesta as error:
            raise ErrorDeNegocio(
                "no_disponible", "No se pudo asignar ahora, intenta de nuevo"
            ) from error

    async def _evento_propio(evento_id: uuid.UUID, identidad: dict) -> dict:
        evento = await _consultar("eventos", "detalle", {"evento_id": str(evento_id)}, identidad)
        # A los demás, eventos les responde sin organizador_id. Un evento ajeno se informa igual
        # que uno inexistente.
        if evento.get("organizador_id") != identidad["usuario_id"]:
            raise ErrorDeNegocio("no_encontrado", "Evento no encontrado")
        return evento

    @bus.accion("asignar_validador")
    async def asignar_validador(datos: dict, identidad) -> dict:
        exigir_rol(identidad, "organizador")
        pedido = NuevaAsignacion(**datos)
        # Primero el evento: quien no es su dueño no llega a consultar cuentas.
        evento = await _evento_propio(pedido.evento_id, identidad)
        correo = {"correo": pedido.correo}
        validador = await _consultar("auth", "buscar_validador", correo, identidad)
        async with sesiones() as sesion:
            # Asignar dos veces al mismo validador no es un error: queda asignado.
            await sesion.execute(
                insert(Asignacion)
                .values(
                    evento_id=pedido.evento_id,
                    validador_id=uuid.UUID(validador["id"]),
                    organizador_id=uuid.UUID(identidad["usuario_id"]),
                    validador_nombre=validador["nombre"],
                    validador_correo=validador["correo"],
                    evento_nombre=evento["nombre"],
                    evento_lugar=evento["lugar"],
                    evento_fecha=datetime.fromisoformat(evento["fecha"]),
                )
                .on_conflict_do_nothing()
            )
            await sesion.commit()
        return {"id": validador["id"], "nombre": validador["nombre"], "correo": validador["correo"]}

    @bus.accion("quitar_validador")
    async def quitar_validador(datos: dict, identidad) -> None:
        exigir_rol(identidad, "organizador")
        pedido = AsignacionPorId(**datos)
        async with sesiones() as sesion:
            # Filtra por organizador, así que no necesita preguntarle a eventos.
            await sesion.execute(
                delete(Asignacion).where(
                    Asignacion.evento_id == pedido.evento_id,
                    Asignacion.validador_id == pedido.validador_id,
                    Asignacion.organizador_id == uuid.UUID(identidad["usuario_id"]),
                )
            )
            await sesion.commit()

    @bus.accion("listar_validadores")
    async def listar_validadores(datos: dict, identidad) -> list[dict]:
        exigir_rol(identidad, "organizador")
        pedido = EventoPorId(**datos)
        async with sesiones() as sesion:
            asignaciones = await sesion.scalars(
                select(Asignacion)
                .where(
                    Asignacion.evento_id == pedido.evento_id,
                    Asignacion.organizador_id == uuid.UUID(identidad["usuario_id"]),
                )
                .order_by(Asignacion.validador_nombre)
            )
            return [_validador(asignacion) for asignacion in asignaciones]

    @bus.accion("mis_puertas")
    async def mis_puertas(datos: dict, identidad) -> list[dict]:
        """Los eventos que controla este validador, con cuánta gente ya entró."""
        exigir_rol(identidad, "validador")
        emitidas = func.count(Entrada.id)
        ingresaron = func.count(Entrada.usada_en)
        async with sesiones() as sesion:
            filas = await sesion.execute(
                select(Asignacion, emitidas, ingresaron)
                .outerjoin(Entrada, Entrada.evento_id == Asignacion.evento_id)
                .where(Asignacion.validador_id == uuid.UUID(identidad["usuario_id"]))
                .group_by(Asignacion.evento_id, Asignacion.validador_id)
                .order_by(Asignacion.evento_fecha)
            )
            return [
                {
                    "evento_id": str(asignacion.evento_id),
                    "nombre": asignacion.evento_nombre,
                    "lugar": asignacion.evento_lugar,
                    "fecha": asignacion.evento_fecha.isoformat(),
                    "emitidas": total,
                    "ingresaron": dentro,
                }
                for asignacion, total, dentro in filas
            ]
