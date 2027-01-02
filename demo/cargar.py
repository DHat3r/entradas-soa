"""Carga eventos de ejemplo por la API, igual que lo haría un organizador.

Usa solo la biblioteca estándar para correr en una imagen de Python sin instalar nada.
"""

import json
import os
import time
import urllib.error
import urllib.request
from datetime import UTC, datetime, timedelta

INTENTOS = 30
PAUSA_SEGUNDOS = 4

# Cada sector es (nombre, precio en CLP, capacidad). En Chile continental son 3 o 4 horas menos
# que en UTC. Artistas y lugares son inventados.
EVENTOS = [
    {
        "nombre": "Marea Baja en vivo",
        "descripcion": "Presentación del segundo disco, con banda completa y artista invitada.",
        "lugar": "Teatro Las Palmeras, Santiago",
        "dias": 14,
        "hora_utc": 0,
        "sectores": [("Galería", 12000, 300), ("Platea", 22000, 180), ("Palco", 38000, 24)],
    },
    {
        "nombre": "Noche de humor: Sin Filtro",
        "descripcion": "Cuatro comediantes y micrófono abierto al final. Para mayores de 18 años.",
        "lugar": "Sala Subterránea, Valparaíso",
        "dias": 20,
        "hora_utc": 1,
        "sectores": [("General", 9000, 120)],
    },
    {
        "nombre": "El faro de papel",
        "descripcion": "Teatro familiar con títeres y música en vivo. Dura 55 minutos.",
        "lugar": "Centro Cultural El Molino, Concepción",
        "dias": 30,
        "hora_utc": 20,
        "sectores": [("Niños", 4000, 80), ("Adultos", 7000, 120)],
    },
    {
        "nombre": "Festival Cordillera Sonora",
        "descripcion": "Ocho bandas en dos escenarios, con feria de comida desde el mediodía.",
        "lugar": "Parque Los Quillayes, Santiago",
        "dias": 43,
        "hora_utc": 16,
        "sectores": [("Cancha", 28000, 2500), ("Preferencial", 45000, 600), ("VIP", 90000, 80)],
    },
    {
        "nombre": "Charla: construir software que dura",
        "descripcion": "Tres desarrolladoras cuentan qué cambiarían de sus primeros proyectos.",
        "lugar": "Auditorio Biblioteca Norte, Antofagasta",
        "dias": 48,
        "hora_utc": 22,
        "sectores": [("General", 3000, 150)],
    },
    {
        "nombre": "Orquesta de Barrio: clásicos del cine",
        "descripcion": "Cuarenta músicos jóvenes interpretan bandas sonoras conocidas.",
        "lugar": "Gimnasio Municipal, Temuco",
        "dias": 65,
        "hora_utc": 23,
        "sectores": [("Tribuna", 6000, 400), ("Platea", 11000, 250)],
    },
]


def a_pedido(evento: dict, ahora: datetime) -> dict:
    fecha = (ahora + timedelta(days=evento["dias"])).replace(
        hour=evento["hora_utc"], minute=0, second=0, microsecond=0
    )
    return {
        "nombre": evento["nombre"],
        "descripcion": evento["descripcion"],
        "lugar": evento["lugar"],
        "fecha": fecha.isoformat(),
        "sectores": [
            {"nombre": nombre, "precio_clp": precio, "capacidad": capacidad}
            for nombre, precio, capacidad in evento["sectores"]
        ],
    }


class Api:
    def __init__(self, base: str) -> None:
        self._base = base
        self._cookie = ""

    def pedir(self, metodo: str, ruta: str, datos: dict | None = None):
        pedido = urllib.request.Request(
            f"{self._base}{ruta}",
            method=metodo,
            data=None if datos is None else json.dumps(datos).encode(),
            headers={"Content-Type": "application/json", "Cookie": self._cookie},
        )
        with urllib.request.urlopen(pedido, timeout=20) as respuesta:
            # Se copia a mano porque una cookie Secure no viaja sola por la red interna sin HTTPS.
            if cookie := respuesta.headers.get("Set-Cookie"):
                self._cookie = cookie.split(";")[0]
            return json.loads(respuesta.read())


def esperar(accion, dormir=time.sleep):
    """Reintenta mientras los servicios arrancan. Un 4xx no se arregla esperando, salvo el 429."""
    for intento in range(1, INTENTOS + 1):
        try:
            return accion()
        except urllib.error.HTTPError as error:
            if error.code < 500 and error.code != 429:
                raise
            ultimo = error
        except OSError as error:
            ultimo = error
        if intento < INTENTOS:
            dormir(PAUSA_SEGUNDOS)
    raise ultimo


def cargar(api, correo_validador: str, ahora: datetime) -> int:
    """Deja los eventos de ejemplo a la venta. Devuelve cuántos publicó."""
    # Los que ya pasaron no cuentan: al volver a cargar, la portada tiene eventos otra vez.
    vigentes = {
        evento["nombre"]: evento
        for evento in esperar(lambda: api.pedir("GET", "/interno/eventos"))
        if datetime.fromisoformat(evento["fecha"]) > ahora
    }
    publicados = 0
    for ejemplo in EVENTOS:
        evento = vigentes.get(ejemplo["nombre"])
        if evento is None:
            evento = api.pedir("POST", "/eventos", a_pedido(ejemplo, ahora))
        elif evento["estado"] == "PUBLICADO":
            continue
        # Publicar va al final: un borrador es una carga que quedó a medias y se retoma aquí.
        # Las dos llamadas se pueden repetir sin efecto, así que es seguro reintentarlas.
        ruta = f"/interno/eventos/{evento['id']}/validadores"
        esperar(lambda ruta=ruta: api.pedir("POST", ruta, {"correo": correo_validador}))
        ruta = f"/eventos/{evento['id']}/publicar"
        esperar(lambda ruta=ruta: api.pedir("POST", ruta))
        publicados += 1
    return publicados


def main() -> None:
    api = Api(os.environ["API_URL"])
    credenciales = {
        "correo": os.environ["SEED_ORGANIZADOR_CORREO"],
        "password": os.environ["SEED_PASSWORD"],
    }
    esperar(lambda: api.pedir("POST", "/auth/login", credenciales))
    publicados = cargar(api, os.environ["SEED_VALIDADOR_CORREO"], datetime.now(UTC))
    print(f"Eventos de ejemplo publicados: {publicados} de {len(EVENTOS)}", flush=True)


if __name__ == "__main__":
    main()
