"""Envía los correos: las entradas compradas y los avisos de registro."""

from basedatos import Sesiones
from sqlalchemy.dialects.postgresql import insert

from app.correo import (
    DatosDeEntradas,
    construir_correo,
    correo_de_confirmacion,
    correo_de_cuenta_repetida,
)
from app.modelos import CorreoEnviado


def registrar_notificador(
    bus, sesiones: Sesiones, enviador, remitente: str, url_publica: str
) -> None:
    # Estos dos no se anotan en la base: si uno llega repetido, el segundo correo no hace daño.
    @bus.al_recibir("cuenta.por_confirmar")
    async def al_registrarse(datos: dict) -> None:
        # Tras el # el navegador no lo envía al servidor: el token no queda en los logs.
        enlace = f"{url_publica}/confirmar#{datos['token']}"
        await enviador.enviar(correo_de_confirmacion(remitente, datos["correo"], enlace))

    @bus.al_recibir("cuenta.repetida")
    async def al_repetir_registro(datos: dict) -> None:
        enlace = f"{url_publica}/ingresar"
        await enviador.enviar(correo_de_cuenta_repetida(remitente, datos["correo"], enlace))

    @bus.al_recibir("entradas.emitidas")
    async def al_emitir_entradas(datos: dict) -> None:
        entradas = DatosDeEntradas.model_validate(datos)
        async with sesiones() as sesion:
            # Se registra antes de enviar y en la misma transacción. Una copia simultánea espera
            # este commit y luego no inserta nada, así que no reenvía. Si el envío falla, la
            # transacción se revierte y el reintento vuelve a intentarlo.
            nuevo = await sesion.execute(
                insert(CorreoEnviado)
                .values(reserva_id=entradas.reserva_id, destinatario=entradas.cliente_correo)
                .on_conflict_do_nothing()
            )
            if nuevo.rowcount == 0:
                return
            await enviador.enviar(construir_correo(remitente, entradas))
            await sesion.commit()
