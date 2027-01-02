"""Revisar, reenviar o descartar los eventos que agotaron sus intentos.

    python -m mensajeria.fallidos {listar|reenviar|descartar} <servicio> [--id ID | --todos]

Usa RABBITMQ_URL. Nunca muestra `datos`, que puede llevar correos u otros datos personales.
"""

import argparse
import asyncio
import contextlib
import json
import os
import sys
from collections.abc import AsyncIterator, Sequence

import aio_pika
from aio_pika.abc import AbstractChannel, AbstractIncomingMessage

from mensajeria.bus import (
    ENCABEZADO_ERROR,
    ENCABEZADO_FALLIDO_EN,
    ENCABEZADO_INTENTOS,
    TIEMPO_PUBLICACION_SEGUNDOS,
    cola_de_eventos,
    cola_de_fallidos,
)


def _describir(mensaje: AbstractIncomingMessage) -> dict:
    try:
        tipo = json.loads(mensaje.body)["tipo"]
    except (ValueError, KeyError, TypeError):
        # Un cuerpo ilegible también termina aquí, y tiene que poder verse y descartarse.
        tipo = "?"
    encabezados = mensaje.headers or {}
    return {
        "id": mensaje.message_id,
        "tipo": tipo,
        "intentos": encabezados.get(ENCABEZADO_INTENTOS),
        "error": encabezados.get(ENCABEZADO_ERROR),
        "fallido_en": encabezados.get(ENCABEZADO_FALLIDO_EN),
    }


@contextlib.asynccontextmanager
async def _fallidos(
    url: str, servicio: str
) -> AsyncIterator[tuple[AbstractChannel, list[AbstractIncomingMessage]]]:
    """Toma todos los fallidos sin confirmarlos. Al salir devuelve a la cola los no confirmados."""
    conexion = await aio_pika.connect(url)
    async with conexion:
        canal = await conexion.channel(publisher_confirms=True, on_return_raises=True)
        cola = await canal.declare_queue(cola_de_fallidos(servicio), passive=True)
        mensajes: list[AbstractIncomingMessage] = []
        try:
            while mensaje := await cola.get(fail=False):
                mensajes.append(mensaje)
            yield canal, mensajes
        finally:
            # Devolverlos de forma explícita: cerrar el canal con mensajes sin confirmar cuenta
            # como reentrega en una cola quorum.
            for mensaje in mensajes:
                if not mensaje.processed:
                    await mensaje.nack(requeue=True)


async def listar(url: str, servicio: str) -> list[dict]:
    async with _fallidos(url, servicio) as (_, mensajes):
        return [_describir(mensaje) for mensaje in mensajes]


async def reenviar(url: str, servicio: str, id: str | None = None) -> int:
    """Devuelve a la cola de eventos el indicado, o todos. Cuenta los intentos desde cero."""
    cantidad = 0
    async with _fallidos(url, servicio) as (canal, mensajes):
        for mensaje in mensajes:
            if id is not None and mensaje.message_id != id:
                continue
            await canal.default_exchange.publish(
                aio_pika.Message(
                    mensaje.body,
                    content_type="application/json",
                    message_id=mensaje.message_id,
                    delivery_mode=aio_pika.DeliveryMode.PERSISTENT,
                ),
                routing_key=cola_de_eventos(servicio),
                timeout=TIEMPO_PUBLICACION_SEGUNDOS,
            )
            # Recién con la publicación confirmada sale de fallidos.
            await mensaje.ack()
            cantidad += 1
    return cantidad


async def descartar(url: str, servicio: str, id: str | None = None, todos: bool = False) -> int:
    """Borra para siempre el indicado, o todos si se pide de forma explícita."""
    if id is None and not todos:
        raise ValueError("Para descartar indica un id o todos")
    cantidad = 0
    async with _fallidos(url, servicio) as (_, mensajes):
        for mensaje in mensajes:
            if todos or mensaje.message_id == id:
                await mensaje.ack()
                cantidad += 1
    return cantidad


def main(argumentos: Sequence[str] | None = None) -> None:
    analizador = argparse.ArgumentParser(
        prog="python -m mensajeria.fallidos", description="Eventos que agotaron sus intentos"
    )
    analizador.add_argument("accion", choices=["listar", "reenviar", "descartar"])
    analizador.add_argument("servicio")
    cuales = analizador.add_mutually_exclusive_group()
    cuales.add_argument("--id", help="solo el evento con este id")
    cuales.add_argument("--todos", action="store_true", help="todos los de la cola")
    args = analizador.parse_args(argumentos)
    if args.accion == "descartar" and not (args.id or args.todos):
        analizador.error("descartar exige --id o --todos")
    url = os.getenv("RABBITMQ_URL")
    if not url:
        analizador.error("falta la variable de entorno RABBITMQ_URL")

    try:
        if args.accion == "listar":
            filas = asyncio.run(listar(url, args.servicio))
            for fila in filas:
                print("  ".join(f"{campo}={valor}" for campo, valor in fila.items()))
            print(f"{len(filas)} en {cola_de_fallidos(args.servicio)}")
        elif args.accion == "reenviar":
            print(f"{asyncio.run(reenviar(url, args.servicio, args.id))} reenviados")
        else:
            cantidad = asyncio.run(descartar(url, args.servicio, args.id, args.todos))
            print(f"{cantidad} descartados")
    except aio_pika.exceptions.ChannelNotFoundEntity:
        sys.exit(f"No existe la cola {cola_de_fallidos(args.servicio)}")


if __name__ == "__main__":
    main()
