import asyncio
import os

from basedatos import crear_motor, crear_sesiones
from basedatos.outbox import tarea_de_outbox
from mensajeria import Bus, avisar_si_secreto_de_ejemplo, ejecutar_servicio

from app.acciones import registrar_acciones
from app.asignaciones import registrar_asignaciones
from app.modelos import EventoPendiente


async def main() -> None:
    qr_secret = os.environ["QR_SECRET"]
    if len(qr_secret) < 32:
        raise SystemExit("QR_SECRET debe tener al menos 32 caracteres")
    avisar_si_secreto_de_ejemplo("QR_SECRET", qr_secret)

    sesiones = crear_sesiones(crear_motor(os.environ["DATABASE_URL"], "entradas"))
    bus = Bus(os.environ["RABBITMQ_URL"], "entradas")
    registrar_acciones(bus, sesiones, qr_secret)
    registrar_asignaciones(bus, sesiones)
    await ejecutar_servicio(bus, [lambda: tarea_de_outbox(bus, sesiones, EventoPendiente)])


if __name__ == "__main__":
    asyncio.run(main())
