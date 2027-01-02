"""Pruebas contra PostgreSQL real: el orden y los bloqueos dependen de la base."""

import asyncio

import pytest
from basedatos import sesiones_de_prueba
from basedatos.outbox import (
    EventoPendienteMixin,
    despachar_pendientes,
    encolar,
    tarea_de_outbox,
)
from sqlalchemy import func, select, update
from sqlalchemy.orm import DeclarativeBase


class Base(DeclarativeBase):
    pass


class EventoPendiente(EventoPendienteMixin, Base):
    pass


class BusFalso:
    def __init__(self, demora: float = 0) -> None:
        self.publicados = []
        self.fallan: set[str] = set()
        self.demora = demora

    async def publicar(self, tipo, datos, evento_id=None):
        await asyncio.sleep(self.demora)
        if tipo in self.fallan:
            raise ConnectionError("RabbitMQ caído")
        self.publicados.append((tipo, datos, evento_id))


@pytest.fixture
async def sesiones():
    async with sesiones_de_prueba(Base.metadata) as creadas:
        yield creadas


async def guardar(sesiones, *tipos: str) -> None:
    async with sesiones() as sesion:
        for numero, tipo in enumerate(tipos):
            encolar(sesion, EventoPendiente, tipo, {"n": numero})
        await sesion.commit()


async def filas(sesiones) -> list[EventoPendiente]:
    async with sesiones() as sesion:
        return list(
            await sesion.scalars(select(EventoPendiente).order_by(EventoPendiente.secuencia))
        )


async def adelantar(sesiones) -> None:
    """Deja todo listo para reintentar sin esperar de verdad."""
    async with sesiones() as sesion:
        await sesion.execute(update(EventoPendiente).values(proximo_intento_en=func.now()))
        await sesion.commit()


async def test_publica_en_orden_con_el_id_de_la_fila_y_la_borra(sesiones):
    await guardar(sesiones, "a", "b", "c")
    await guardar(sesiones, "d")
    ids = [fila.id for fila in await filas(sesiones)]
    bus = BusFalso()

    assert await despachar_pendientes(bus, sesiones, EventoPendiente) == 4

    assert [tipo for tipo, _, _ in bus.publicados] == ["a", "b", "c", "d"]
    assert [evento_id for _, _, evento_id in bus.publicados] == ids
    assert await filas(sesiones) == []


async def test_un_rollback_no_deja_evento(sesiones):
    async with sesiones() as sesion:
        encolar(sesion, EventoPendiente, "a", {})
        await sesion.flush()
        await sesion.rollback()

    assert await filas(sesiones) == []


async def test_dos_despachadores_simultaneos_no_publican_dos_veces(sesiones):
    await guardar(sesiones, *[f"t{n}" for n in range(20)])
    bus = BusFalso(demora=0.02)

    cantidades = await asyncio.gather(
        *(despachar_pendientes(bus, sesiones, EventoPendiente, lote=10) for _ in range(2))
    )

    assert sum(cantidades) == 20
    assert len({evento_id for _, _, evento_id in bus.publicados}) == len(bus.publicados) == 20


async def test_un_evento_que_falla_no_frena_a_los_demas_y_se_publica_despues(sesiones):
    await guardar(sesiones, "a", "malo", "c")
    bus = BusFalso()
    bus.fallan = {"malo"}

    assert await despachar_pendientes(bus, sesiones, EventoPendiente) == 2
    assert [(f.tipo, f.intentos) for f in await filas(sesiones)] == [("malo", 1)]
    # Pospuesto: la vuelta inmediata no lo toma.
    assert await despachar_pendientes(bus, sesiones, EventoPendiente) == 0
    assert (await filas(sesiones))[0].intentos == 1

    bus.fallan = set()
    await adelantar(sesiones)
    assert await despachar_pendientes(bus, sesiones, EventoPendiente) == 1
    assert await filas(sesiones) == []


async def test_la_espera_crece_hasta_un_tope(sesiones):
    await guardar(sesiones, "malo")
    bus = BusFalso()
    bus.fallan = {"malo"}

    async def espera_tras_fallar() -> float:
        await adelantar(sesiones)
        await despachar_pendientes(bus, sesiones, EventoPendiente)
        async with sesiones() as sesion:
            restante = await sesion.scalar(
                select(EventoPendiente.proximo_intento_en - func.clock_timestamp())
            )
        return restante.total_seconds()

    assert [round(await espera_tras_fallar()) for _ in range(4)] == [1, 2, 4, 8]

    async with sesiones() as sesion:
        await sesion.execute(update(EventoPendiente).values(intentos=5000))
        await sesion.commit()
    assert round(await espera_tras_fallar()) == 60


async def test_la_tarea_sobrevive_a_un_error(sesiones):
    await guardar(sesiones, "a")
    bus = BusFalso()
    llamadas = []

    def sesiones_que_fallan_una_vez():
        llamadas.append(1)
        if len(llamadas) == 1:
            raise ConnectionError("PostgreSQL caído")
        return sesiones()

    tarea = asyncio.create_task(
        tarea_de_outbox(bus, sesiones_que_fallan_una_vez, EventoPendiente, intervalo=0.01)
    )
    try:
        async with asyncio.timeout(5):
            while not bus.publicados:
                await asyncio.sleep(0.01)
    finally:
        tarea.cancel()
