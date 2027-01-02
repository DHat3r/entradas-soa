import asyncio
import uuid
from datetime import UTC, datetime, timedelta

import pytest
from basedatos import sesiones_de_prueba
from basedatos.outbox import despachar_pendientes
from mensajeria import BusDePrueba, ErrorDeNegocio, SinRespuesta
from sqlalchemy import func, select, update

from app.modelos import Base, EventoPendiente, Reserva
from app.saga import registrar_saga, reparar_reservas, vencer_reservas

ANA = {"usuario_id": str(uuid.uuid4()), "rol": "cliente", "correo": "ana@correo.cl"}
BETO = {"usuario_id": str(uuid.uuid4()), "rol": "cliente", "correo": "beto@correo.cl"}
SECTOR = str(uuid.uuid4())
CUPOS = {
    "evento_id": str(uuid.uuid4()),
    "evento_nombre": "Concierto",
    "sector_nombre": "General",
    "precio_clp": 15000,
    "organizador_id": str(uuid.uuid4()),
}


@pytest.fixture
async def sesiones():
    async with sesiones_de_prueba(Base.metadata) as creadas:
        yield creadas


@pytest.fixture
def bus(sesiones):
    async def despachar():
        await despachar_pendientes(bus, sesiones, EventoPendiente)

    bus = BusDePrueba("reservas", al_terminar=despachar)
    bus.respuestas[("eventos", "apartar_cupos")] = CUPOS
    registrar_saga(bus, sesiones)
    return bus


async def nueva_reserva(bus, cantidad=2, identidad=ANA) -> dict:
    return await bus.llamar("crear", {"sector_id": SECTOR, "cantidad": cantidad}, identidad)


async def estado(sesiones, reserva_id: str) -> str:
    async with sesiones() as sesion:
        reserva = await sesion.get(Reserva, uuid.UUID(reserva_id))
    return reserva.estado


async def pagando(bus) -> dict:
    reserva = await nueva_reserva(bus)
    await bus.llamar("pagar", {"reserva_id": reserva["id"], "resultado_simulado": "aprobar"}, ANA)
    return reserva


async def vencer_plazo(sesiones, reserva_id: str) -> None:
    async with sesiones() as sesion:
        reserva = await sesion.get(Reserva, uuid.UUID(reserva_id))
        reserva.vence_en = datetime.now(UTC) - timedelta(seconds=1)
        await sesion.commit()


def tipos(bus) -> list[str]:
    return [tipo for tipo, _ in bus.publicados]


async def despachar_de_nuevo(bus, sesiones) -> None:
    """Adelanta el reintento del outbox para no esperar de verdad."""
    async with sesiones() as sesion:
        await sesion.execute(update(EventoPendiente).values(proximo_intento_en=func.now()))
        await sesion.commit()
    await despachar_pendientes(bus, sesiones, EventoPendiente)


async def pendientes(sesiones) -> list[str]:
    async with sesiones() as sesion:
        return list(await sesion.scalars(select(EventoPendiente.tipo)))


async def vencer(bus, sesiones) -> int:
    cantidad = await vencer_reservas(sesiones)
    await despachar_pendientes(bus, sesiones, EventoPendiente)
    return cantidad


async def reparar(bus, sesiones) -> int:
    cantidad = await reparar_reservas(sesiones)
    await despachar_pendientes(bus, sesiones, EventoPendiente)
    return cantidad


async def test_crear_aparta_cupos_y_calcula_el_monto_con_el_precio_del_servidor(bus):
    reserva = await bus.llamar("crear", {"sector_id": SECTOR, "cantidad": 2, "monto_clp": 1}, ANA)

    assert reserva["estado"] == "PENDIENTE_PAGO"
    assert reserva["monto_clp"] == 30000
    assert reserva["evento_nombre"] == "Concierto"


async def test_crear_exige_ser_cliente(bus):
    with pytest.raises(ErrorDeNegocio) as sin_sesion:
        await bus.llamar("crear", {"sector_id": SECTOR, "cantidad": 1})
    with pytest.raises(ErrorDeNegocio) as organizador:
        await bus.llamar(
            "crear", {"sector_id": SECTOR, "cantidad": 1}, {**ANA, "rol": "organizador"}
        )

    assert sin_sesion.value.codigo == "no_autorizado"
    assert organizador.value.codigo == "prohibido"


@pytest.mark.parametrize("cantidad", [0, 7, -1])
async def test_crear_rechaza_cantidades_fuera_de_rango(bus, cantidad):
    with pytest.raises(ErrorDeNegocio) as error:
        await nueva_reserva(bus, cantidad=cantidad)

    assert error.value.codigo == "validacion"


async def test_sin_cupos_cancela_sin_publicar_nada_que_liberar(bus, sesiones):
    bus.respuestas[("eventos", "apartar_cupos")] = ErrorDeNegocio("conflicto", "Sin cupos")

    with pytest.raises(ErrorDeNegocio) as error:
        await nueva_reserva(bus)

    assert error.value.codigo == "conflicto"
    assert bus.publicados == []
    async with sesiones() as sesion:
        reserva = await sesion.scalar(select(Reserva))
    assert reserva.estado == "CANCELADA"


async def test_sin_respuesta_de_eventos_cancela_y_compensa_por_si_alcanzo_a_apartar(bus, sesiones):
    bus.respuestas[("eventos", "apartar_cupos")] = SinRespuesta("eventos no respondió")

    with pytest.raises(ErrorDeNegocio) as error:
        await nueva_reserva(bus)

    assert error.value.codigo == "no_disponible"
    await despachar_pendientes(bus, sesiones, EventoPendiente)
    assert tipos(bus) == ["reserva.cancelada"]
    assert bus.publicados[0][1]["motivo"] == "error"
    assert bus.publicados[0][1]["sector_id"] == SECTOR


async def test_pagar_pasa_a_pagando_y_solicita_el_pago(bus, sesiones):
    reserva = await pagando(bus)

    assert await estado(sesiones, reserva["id"]) == "PAGANDO"
    assert tipos(bus) == ["pago.solicitado"]
    assert bus.publicados[0][1]["monto_clp"] == 30000
    assert bus.publicados[0][1]["resultado_simulado"] == "aprobar"


async def test_pagar_dos_veces_solicita_un_solo_pago(bus):
    reserva = await pagando(bus)

    with pytest.raises(ErrorDeNegocio) as error:
        await bus.llamar(
            "pagar", {"reserva_id": reserva["id"], "resultado_simulado": "aprobar"}, ANA
        )

    assert error.value.codigo == "conflicto"
    assert tipos(bus) == ["pago.solicitado"]


async def test_no_se_puede_pagar_una_reserva_ajena(bus):
    reserva = await nueva_reserva(bus)

    with pytest.raises(ErrorDeNegocio) as error:
        await bus.llamar(
            "pagar", {"reserva_id": reserva["id"], "resultado_simulado": "aprobar"}, BETO
        )

    assert error.value.codigo == "no_encontrado"
    assert bus.publicados == []


async def test_no_se_puede_pagar_con_el_plazo_vencido_aunque_no_haya_corrido_el_vencimiento(
    bus, sesiones
):
    reserva = await nueva_reserva(bus)
    await vencer_plazo(sesiones, reserva["id"])

    with pytest.raises(ErrorDeNegocio) as error:
        await bus.llamar(
            "pagar", {"reserva_id": reserva["id"], "resultado_simulado": "aprobar"}, ANA
        )

    assert error.value.codigo == "conflicto"


async def test_si_publicar_el_pago_falla_queda_pagando_y_se_solicita_despues(bus, sesiones):
    reserva = await nueva_reserva(bus)
    publicar_real = bus.publicar

    async def publicar_que_falla(tipo, datos, evento_id=None):
        raise ConnectionError("RabbitMQ caído")

    bus.publicar = publicar_que_falla
    await bus.llamar("pagar", {"reserva_id": reserva["id"], "resultado_simulado": "aprobar"}, ANA)

    assert await estado(sesiones, reserva["id"]) == "PAGANDO"
    assert await pendientes(sesiones) == ["pago.solicitado"]

    bus.publicar = publicar_real
    await despachar_de_nuevo(bus, sesiones)

    assert tipos(bus) == ["pago.solicitado"]
    assert await pendientes(sesiones) == []


async def test_pago_aprobado_confirma_y_avisa_a_entradas(bus, sesiones):
    reserva = await pagando(bus)

    await bus.entregar("pago.aprobado", {"reserva_id": reserva["id"], "pago_id": "p1"})

    assert await estado(sesiones, reserva["id"]) == "CONFIRMADA"
    tipo, datos = bus.publicados[-1]
    assert tipo == "reserva.confirmada"
    assert datos["cliente_correo"] == ANA["correo"]
    assert datos["cantidad"] == 2


async def test_pago_aprobado_repetido_confirma_una_sola_vez(bus):
    reserva = await pagando(bus)
    evento = {"reserva_id": reserva["id"], "pago_id": "p1"}

    await asyncio.gather(*(bus.entregar("pago.aprobado", evento) for _ in range(5)))

    assert tipos(bus).count("reserva.confirmada") == 1


async def test_pago_rechazado_libera_los_cupos(bus, sesiones):
    reserva = await pagando(bus)

    await bus.entregar("pago.rechazado", {"reserva_id": reserva["id"], "pago_id": "p1"})

    assert await estado(sesiones, reserva["id"]) == "RECHAZADA"
    tipo, datos = bus.publicados[-1]
    assert tipo == "reserva.cancelada"
    assert datos["motivo"] == "rechazada"


async def test_si_publicar_la_confirmacion_falla_queda_confirmada_y_sale_despues(bus, sesiones):
    reserva = await pagando(bus)
    publicar_real = bus.publicar

    async def publicar_que_falla(tipo, datos, evento_id=None):
        raise ConnectionError("RabbitMQ caído")

    bus.publicar = publicar_que_falla
    await bus.entregar("pago.aprobado", {"reserva_id": reserva["id"]})
    assert await estado(sesiones, reserva["id"]) == "CONFIRMADA"
    assert await pendientes(sesiones) == ["reserva.confirmada"]

    bus.publicar = publicar_real
    await despachar_de_nuevo(bus, sesiones)

    assert tipos(bus).count("reserva.confirmada") == 1
    assert await pendientes(sesiones) == []


async def test_vencimiento_libera_las_reservas_pendientes_con_plazo_vencido(bus, sesiones):
    vencida = await nueva_reserva(bus)
    vigente = await nueva_reserva(bus)
    await vencer_plazo(sesiones, vencida["id"])

    assert await vencer(bus, sesiones) == 1

    assert await estado(sesiones, vencida["id"]) == "VENCIDA"
    assert await estado(sesiones, vigente["id"]) == "PENDIENTE_PAGO"
    assert bus.publicados[-1][1]["motivo"] == "vencida"


async def test_vencimiento_recupera_reservas_abandonadas_en_creada(bus, sesiones):
    async with sesiones() as sesion:
        abandonada = Reserva(
            id=uuid.uuid4(),
            cliente_id=uuid.UUID(ANA["usuario_id"]),
            cliente_correo=ANA["correo"],
            sector_id=uuid.UUID(SECTOR),
            cantidad=1,
            estado="CREADA",
            vence_en=datetime.now(UTC) - timedelta(seconds=1),
        )
        sesion.add(abandonada)
        await sesion.commit()

    await vencer(bus, sesiones)

    assert await estado(sesiones, str(abandonada.id)) == "CANCELADA"
    assert bus.publicados[-1][1]["motivo"] == "error"


async def test_una_reserva_pagando_no_vence(bus, sesiones):
    reserva = await pagando(bus)
    await vencer_plazo(sesiones, reserva["id"])

    assert await vencer(bus, sesiones) == 0

    assert await estado(sesiones, reserva["id"]) == "PAGANDO"


async def test_vencimiento_salta_la_fila_bloqueada_y_la_toma_en_la_vuelta_siguiente(bus, sesiones):
    reserva = await nueva_reserva(bus)
    await vencer_plazo(sesiones, reserva["id"])

    async with sesiones() as otra_transaccion:
        await otra_transaccion.scalar(
            select(Reserva).where(Reserva.id == uuid.UUID(reserva["id"])).with_for_update()
        )
        assert await vencer(bus, sesiones) == 0

    assert await vencer(bus, sesiones) == 1


async def test_vencimiento_no_toca_una_reserva_con_plazo_vigente_que_se_esta_pagando(bus, sesiones):
    reserva = await nueva_reserva(bus)

    await asyncio.gather(
        bus.llamar("pagar", {"reserva_id": reserva["id"], "resultado_simulado": "aprobar"}, ANA),
        vencer(bus, sesiones),
    )

    assert await estado(sesiones, reserva["id"]) == "PAGANDO"
    assert tipos(bus) == ["pago.solicitado"]


async def envejecer(sesiones, reserva_id: str) -> None:
    async with sesiones() as sesion:
        reserva = await sesion.get(Reserva, uuid.UUID(reserva_id))
        reserva.transicion_en = datetime.now(UTC) - timedelta(minutes=5)
        await sesion.commit()


async def test_reparacion_reenvia_el_pago_de_una_reserva_atascada_con_su_resultado(bus, sesiones):
    reserva = await nueva_reserva(bus)
    await bus.llamar("pagar", {"reserva_id": reserva["id"], "resultado_simulado": "rechazar"}, ANA)
    await envejecer(sesiones, reserva["id"])
    bus.publicados.clear()

    assert await reparar(bus, sesiones) == 1

    tipo, datos = bus.publicados[-1]
    assert tipo == "pago.solicitado"
    assert datos["resultado_simulado"] == "rechazar"
    assert datos["monto_clp"] == 30000


async def test_reparacion_espera_el_margen_y_no_reenvia_en_cada_vuelta(bus, sesiones):
    reserva = await pagando(bus)

    assert await reparar(bus, sesiones) == 0

    await envejecer(sesiones, reserva["id"])
    assert await reparar(bus, sesiones) == 1
    assert await reparar(bus, sesiones) == 0


async def test_reparacion_reenvia_la_confirmacion_hasta_que_se_emitan_las_entradas(bus, sesiones):
    reserva = await pagando(bus)
    await bus.entregar("pago.aprobado", {"reserva_id": reserva["id"]})
    await envejecer(sesiones, reserva["id"])

    assert await reparar(bus, sesiones) == 1
    assert bus.publicados[-1][0] == "reserva.confirmada"

    await envejecer(sesiones, reserva["id"])
    await bus.entregar("entradas.emitidas", {"reserva_id": reserva["id"]})
    assert await reparar(bus, sesiones) == 0


async def test_error_interno_al_apartar_cancela_y_compensa(bus, sesiones):
    bus.respuestas[("eventos", "apartar_cupos")] = ErrorDeNegocio("interno", "Error interno")

    with pytest.raises(ErrorDeNegocio) as error:
        await nueva_reserva(bus)

    assert error.value.codigo == "no_disponible"
    await despachar_pendientes(bus, sesiones, EventoPendiente)
    assert tipos(bus) == ["reserva.cancelada"]


async def test_detalle_de_una_reserva_ajena_no_existe(bus):
    reserva = await nueva_reserva(bus)

    with pytest.raises(ErrorDeNegocio) as error:
        await bus.llamar("detalle", {"reserva_id": reserva["id"]}, BETO)

    assert error.value.codigo == "no_encontrado"


async def test_listar_mias_solo_trae_las_propias(bus):
    await nueva_reserva(bus, identidad=ANA)
    await nueva_reserva(bus, identidad=BETO)

    reservas = await bus.llamar("listar_mias", identidad=ANA)

    assert len(reservas) == 1


async def test_pago_que_llega_con_la_fila_sin_confirmar_no_se_pierde(bus, sesiones):
    reserva = await nueva_reserva(bus)
    reserva_id = uuid.UUID(reserva["id"])

    # Otra transacción pasó la reserva a PAGANDO y todavía no confirma: la entrega debe esperarla.
    async with sesiones() as transaccion_de_pagar:
        await transaccion_de_pagar.execute(
            update(Reserva).where(Reserva.id == reserva_id).values(estado="PAGANDO")
        )
        entrega = asyncio.create_task(bus.entregar("pago.aprobado", {"reserva_id": reserva["id"]}))
        # Margen para que la entrega alcance a abrir su conexión.
        await asyncio.sleep(2)
        await transaccion_de_pagar.commit()
    await entrega

    assert await estado(sesiones, reserva["id"]) == "CONFIRMADA"
    assert tipos(bus).count("reserva.confirmada") == 1


async def test_reparacion_reenvia_la_cancelacion_hasta_que_eventos_confirme(bus, sesiones):
    reserva = await pagando(bus)
    await bus.entregar("pago.rechazado", {"reserva_id": reserva["id"]})
    await envejecer(sesiones, reserva["id"])

    assert await reparar(bus, sesiones) == 1
    tipo, datos = bus.publicados[-1]
    assert tipo == "reserva.cancelada"
    assert datos["motivo"] == "reintento"
    assert await estado(sesiones, reserva["id"]) == "RECHAZADA"

    await envejecer(sesiones, reserva["id"])
    await bus.entregar("cupos.liberados", {"reserva_id": reserva["id"]})
    assert await reparar(bus, sesiones) == 0


async def test_cancelar_por_falta_de_cupos_no_deja_nada_por_liberar(bus, sesiones):
    bus.respuestas[("eventos", "apartar_cupos")] = ErrorDeNegocio("conflicto", "Sin cupos")
    with pytest.raises(ErrorDeNegocio):
        await nueva_reserva(bus)

    async with sesiones() as sesion:
        reserva = await sesion.scalar(select(Reserva))
        assert reserva.liberacion_pendiente is False
        reserva.transicion_en = datetime.now(UTC) - timedelta(minutes=5)
        await sesion.commit()

    assert await reparar(bus, sesiones) == 0


async def test_un_cliente_no_puede_acumular_reservas_sin_pagar(bus):
    for _ in range(3):
        await nueva_reserva(bus)

    with pytest.raises(ErrorDeNegocio) as error:
        await nueva_reserva(bus)

    assert error.value.codigo == "conflicto"
    # El tope es por cliente: otro puede seguir comprando.
    assert (await nueva_reserva(bus, identidad=BETO))["estado"] == "PENDIENTE_PAGO"


async def test_pedidos_simultaneos_no_superan_el_tope(bus):
    resultados = await asyncio.gather(
        *(nueva_reserva(bus) for _ in range(12)), return_exceptions=True
    )

    creadas = [r for r in resultados if isinstance(r, dict)]
    rechazos = [r for r in resultados if isinstance(r, ErrorDeNegocio)]
    assert (len(creadas), len(rechazos)) == (3, 9)


async def test_una_reserva_vencida_o_pagada_no_cuenta_para_el_tope(bus, sesiones):
    primera, segunda, _ = [await nueva_reserva(bus) for _ in range(3)]
    await vencer_plazo(sesiones, primera["id"])
    await bus.llamar("pagar", {"reserva_id": segunda["id"], "resultado_simulado": "aprobar"}, ANA)
    await bus.entregar("pago.aprobado", {"reserva_id": segunda["id"]})

    for _ in range(2):
        assert (await nueva_reserva(bus))["estado"] == "PENDIENTE_PAGO"


async def test_la_confirmacion_lleva_el_organizador_del_evento(bus):
    reserva = await pagando(bus)

    await bus.entregar("pago.aprobado", {"reserva_id": reserva["id"]})

    tipo, datos = bus.publicados[-1]
    assert tipo == "reserva.confirmada"
    assert datos["organizador_id"] == CUPOS["organizador_id"]
