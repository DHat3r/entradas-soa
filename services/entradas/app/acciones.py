import uuid
from datetime import UTC, datetime

from basedatos import Sesiones
from basedatos.outbox import encolar
from mensajeria import ErrorDeNegocio, exigir_rol
from pydantic import BaseModel, Field
from sqlalchemy import select, update
from sqlalchemy.dialects.postgresql import insert

from app.codigos import generar_codigo, leer_codigo, qr_como_data_uri
from app.modelos import Asignacion, Entrada, EventoPendiente


class ReservaConfirmada(BaseModel):
    reserva_id: uuid.UUID
    cliente_id: uuid.UUID
    cliente_correo: str
    evento_id: uuid.UUID
    evento_nombre: str
    sector_nombre: str
    cantidad: int = Field(ge=1, le=6)
    organizador_id: uuid.UUID | None = None


class PedidoDeValidacion(BaseModel):
    codigo: str = Field(min_length=1, max_length=200)
    # La puerta que se está controlando: una entrada de otro evento no sirve aquí.
    evento_id: uuid.UUID | None = None


def _a_dict(entrada: Entrada) -> dict:
    return {
        "id": str(entrada.id),
        "evento_nombre": entrada.evento_nombre,
        "sector_nombre": entrada.sector_nombre,
        "numero": entrada.numero,
        "usada_en": entrada.usada_en.isoformat() if entrada.usada_en else None,
    }


def registrar_acciones(bus, sesiones: Sesiones, qr_secret: str) -> None:
    @bus.al_recibir("reserva.confirmada")
    async def al_confirmar_reserva(datos: dict) -> None:
        reserva = ReservaConfirmada.model_validate(datos)
        filas = [
            {
                # Determinista: el id depende solo de la reserva y el número, así que repetir el
                # procesamiento nunca cambia un QR.
                "id": uuid.uuid5(reserva.reserva_id, str(numero)),
                "reserva_id": reserva.reserva_id,
                "numero": numero,
                "cliente_id": reserva.cliente_id,
                "cliente_correo": reserva.cliente_correo,
                "evento_id": reserva.evento_id,
                "evento_nombre": reserva.evento_nombre,
                "sector_nombre": reserva.sector_nombre,
                "organizador_id": reserva.organizador_id,
            }
            for numero in range(1, reserva.cantidad + 1)
        ]
        async with sesiones() as sesion:
            await sesion.execute(insert(Entrada).values(filas).on_conflict_do_nothing())
            # Se leen de vuelta: en una reentrega, los id válidos son los que ya estaban guardados.
            entradas = (
                await sesion.scalars(
                    select(Entrada)
                    .where(Entrada.reserva_id == reserva.reserva_id)
                    .order_by(Entrada.numero)
                )
            ).all()
            encolar(
                sesion,
                EventoPendiente,
                "entradas.emitidas",
                {
                    "reserva_id": str(reserva.reserva_id),
                    "cliente_correo": reserva.cliente_correo,
                    "evento_nombre": reserva.evento_nombre,
                    "sector_nombre": reserva.sector_nombre,
                    "entradas": [
                        {"id": str(e.id), "codigo": generar_codigo(e.id, qr_secret)}
                        for e in entradas
                    ],
                },
            )
            await sesion.commit()

    @bus.accion("listar_mias")
    async def listar_mias(datos: dict, identidad) -> list[dict]:
        exigir_rol(identidad, "cliente")
        async with sesiones() as sesion:
            entradas = (
                await sesion.scalars(
                    select(Entrada)
                    .where(Entrada.cliente_id == uuid.UUID(identidad["usuario_id"]))
                    .order_by(Entrada.emitida_en.desc(), Entrada.numero)
                )
            ).all()
        respuesta = []
        for entrada in entradas:
            # El texto del código sirve de respaldo si en la puerta no se puede escanear el QR.
            codigo = generar_codigo(entrada.id, qr_secret)
            respuesta.append({**_a_dict(entrada), "codigo": codigo, "qr": qr_como_data_uri(codigo)})
        return respuesta

    @bus.accion("validar")
    async def validar(datos: dict, identidad) -> dict:
        exigir_rol(identidad, "organizador", "validador")
        pedido = PedidoDeValidacion(**datos)
        entrada_id = leer_codigo(pedido.codigo.strip(), qr_secret)
        if entrada_id is None:
            return {"resultado": "invalida", "mensaje": "Código inválido"}
        condiciones = [Entrada.id == entrada_id]
        usuario_id = uuid.UUID(identidad["usuario_id"])
        # El permiso va en el mismo UPDATE: si se quita la asignación, deja de valer al instante,
        # aunque la sesión del validador siga abierta.
        if identidad["rol"] == "organizador":
            condiciones.append(Entrada.organizador_id == usuario_id)
        else:
            condiciones.append(
                select(Asignacion.evento_id)
                .where(
                    Asignacion.evento_id == Entrada.evento_id,
                    Asignacion.validador_id == usuario_id,
                )
                .exists()
            )
        if pedido.evento_id is not None:
            condiciones.append(Entrada.evento_id == pedido.evento_id)
        async with sesiones() as sesion:
            # Atómico: si dos personas escanean el mismo QR a la vez, solo una puede ganar.
            usada = await sesion.scalar(
                update(Entrada)
                .where(*condiciones, Entrada.usada_en.is_(None))
                .values(usada_en=datetime.now(UTC))
                .returning(Entrada)
            )
            await sesion.commit()
            if usada:
                return {"resultado": "valida", "mensaje": "Puede entrar", "entrada": _a_dict(usada)}
            existente = await sesion.scalar(select(Entrada).where(*condiciones))
        # Una entrada ajena responde igual que una inexistente: no revela nada de ella.
        if existente is None:
            raise ErrorDeNegocio("no_encontrado", "Entrada no encontrada")
        return {
            "resultado": "ya_usada",
            "mensaje": "Esta entrada ya se usó",
            "entrada": _a_dict(existente),
        }
