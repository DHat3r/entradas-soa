import asyncio
import os
import uuid

import pytest

from app import limites
from app.limites import MAX_INTENTOS, LimitadorEnMemoria, LimitadorEnRedis, conectar_redis

# 127.0.0.1 y no localhost: en Windows, probar antes IPv6 supera la espera y entraría el respaldo.
URL = os.getenv("REDIS_URL", "redis://127.0.0.1:6379/0")


@pytest.fixture
async def redis():
    conexion = conectar_redis(URL)
    yield conexion
    await conexion.aclose()


@pytest.fixture
def nombre() -> str:
    # Un nombre por test: así no comparten la cuenta ni hay que borrar claves ajenas.
    return f"prueba-{uuid.uuid4().hex}"


async def agotar(limitador, ip: str = "ip") -> None:
    for _ in range(MAX_INTENTOS):
        assert await limitador.permitir(ip)
    assert not await limitador.permitir(ip)


async def test_en_memoria_vuelve_a_permitir_cuando_pasa_la_ventana():
    reloj = [0.0]
    limitador = LimitadorEnMemoria(ahora=lambda: reloj[0])
    await agotar(limitador)

    reloj[0] = 61.0

    assert await limitador.permitir("ip")


async def test_otra_instancia_del_gateway_comparte_la_cuenta(redis, nombre):
    await agotar(LimitadorEnRedis(redis, nombre))

    assert not await LimitadorEnRedis(redis, nombre).permitir("ip")


async def test_cada_ip_y_cada_formulario_llevan_su_cuenta(redis, nombre):
    limitador = LimitadorEnRedis(redis, nombre)
    await agotar(limitador)

    assert await limitador.permitir("otra-ip")
    assert await LimitadorEnRedis(redis, f"{nombre}-otro").permitir("ip")


async def test_en_redis_vuelve_a_permitir_aunque_se_siga_intentando(redis, nombre, monkeypatch):
    monkeypatch.setattr(limites, "VENTANA_SEGUNDOS", 1)
    limitador = LimitadorEnRedis(redis, nombre)
    await agotar(limitador)

    # Un intento bloqueado a mitad de la ventana no debe alargar la espera.
    await asyncio.sleep(0.6)
    assert not await limitador.permitir("ip")
    await asyncio.sleep(0.6)

    assert await limitador.permitir("ip")


async def test_los_intentos_simultaneos_no_pasan_el_limite(redis, nombre):
    limitador = LimitadorEnRedis(redis, nombre)

    permitidos = await asyncio.gather(*(limitador.permitir("ip") for _ in range(30)))

    assert permitidos.count(True) == MAX_INTENTOS


async def test_si_redis_no_responde_sigue_limitando_en_memoria(nombre):
    caido = conectar_redis("redis://127.0.0.1:1/0")

    await agotar(LimitadorEnRedis(caido, nombre))
