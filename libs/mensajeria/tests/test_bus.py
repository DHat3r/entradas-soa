"""Pruebas contra un RabbitMQ real: lo que importa aquí es cómo se comporta el broker."""

import asyncio
import json
import os
import time
import uuid
from datetime import datetime

import pytest
from aio_pika.exceptions import DeliveryError
from mensajeria import Bus, ErrorDeNegocio, SinRespuesta, fallidos
from mensajeria.bus import MAX_INTENTOS_EVENTO
from pydantic import BaseModel

URL = os.getenv("RABBITMQ_URL", "amqp://entradas:cambia-esto-en-local@localhost:5672/")


@pytest.fixture
async def buses():
    creados = []

    def crear(servicio: str, espera_base: float = 1.0) -> Bus:
        bus = Bus(URL, servicio, espera_base=espera_base)
        creados.append(bus)
        return bus

    yield crear
    for bus in creados:
        colas = (f"rpc.{bus.servicio}", f"{bus.servicio}.eventos", f"{bus.servicio}.fallidos")
        for cola in colas:
            if bus._canal and (bus._acciones or bus._eventos):
                await bus._canal.queue_delete(cola)
        await bus.cerrar()


def nombre_unico(prefijo: str) -> str:
    return f"{prefijo}-{uuid.uuid4().hex[:8]}"


async def test_pedir_devuelve_lo_que_responde_el_servicio(buses):
    nombre = nombre_unico("eco")
    servicio = buses(nombre)

    @servicio.accion("saludar")
    async def saludar(datos, identidad):
        return {"hola": datos["nombre"], "rol": identidad["rol"]}

    cliente = buses(nombre_unico("cliente"))
    await servicio.conectar()
    await cliente.conectar()

    respuesta = await cliente.pedir(nombre, "saludar", {"nombre": "Ana"}, {"rol": "cliente"})

    assert respuesta == {"hola": "Ana", "rol": "cliente"}


async def test_pedidos_simultaneos_no_se_cruzan_las_respuestas(buses):
    nombre = nombre_unico("eco")
    servicio = buses(nombre)

    @servicio.accion("eco")
    async def eco(datos, identidad):
        await asyncio.sleep(0.01)
        return datos["n"]

    cliente = buses(nombre_unico("cliente"))
    await servicio.conectar()
    await cliente.conectar()

    respuestas = await asyncio.gather(*(cliente.pedir(nombre, "eco", {"n": n}) for n in range(30)))

    assert respuestas == list(range(30))


async def test_error_de_negocio_llega_con_su_codigo(buses):
    nombre = nombre_unico("falla")
    servicio = buses(nombre)

    @servicio.accion("apartar")
    async def apartar(datos, identidad):
        raise ErrorDeNegocio("conflicto", "No quedan cupos")

    cliente = buses(nombre_unico("cliente"))
    await servicio.conectar()
    await cliente.conectar()

    with pytest.raises(ErrorDeNegocio) as error:
        await cliente.pedir(nombre, "apartar")

    assert error.value.codigo == "conflicto"
    assert error.value.mensaje == "No quedan cupos"


async def test_error_inesperado_no_filtra_el_detalle(buses):
    nombre = nombre_unico("falla")
    servicio = buses(nombre)

    @servicio.accion("explotar")
    async def explotar(datos, identidad):
        raise RuntimeError("password=secreta")

    cliente = buses(nombre_unico("cliente"))
    await servicio.conectar()
    await cliente.conectar()

    with pytest.raises(ErrorDeNegocio) as error:
        await cliente.pedir(nombre, "explotar")

    assert error.value.codigo == "interno"
    assert "secreta" not in error.value.mensaje


async def test_datos_invalidos_responden_error_de_validacion(buses):
    class Entrada(BaseModel):
        cantidad: int

    nombre = nombre_unico("valida")
    servicio = buses(nombre)

    @servicio.accion("crear")
    async def crear(datos, identidad):
        return Entrada(**datos).cantidad

    cliente = buses(nombre_unico("cliente"))
    await servicio.conectar()
    await cliente.conectar()

    with pytest.raises(ErrorDeNegocio) as error:
        await cliente.pedir(nombre, "crear", {"cantidad": "muchas"})

    assert error.value.codigo == "validacion"
    assert "cantidad" in error.value.mensaje


async def test_pedir_a_un_servicio_caido_avisa_sin_respuesta(buses):
    cliente = buses(nombre_unico("cliente"))
    await cliente.conectar()

    with pytest.raises(SinRespuesta):
        await cliente.pedir("servicio-que-no-existe", "algo", tiempo=0.2)


async def test_evento_llega_a_quien_se_suscribio(buses):
    tipo = f"prueba.{uuid.uuid4().hex[:8]}"
    recibido = asyncio.get_running_loop().create_future()
    consumidor = buses(nombre_unico("consumidor"))

    @consumidor.al_recibir(tipo)
    async def manejar(datos):
        recibido.set_result(datos)

    publicador = buses(nombre_unico("publicador"))
    await consumidor.conectar()
    await publicador.conectar()

    await publicador.publicar(tipo, {"reserva_id": "r1"})

    assert await asyncio.wait_for(recibido, 5) == {"reserva_id": "r1"}


async def test_evento_con_manejador_que_falla_se_reintenta(buses):
    tipo = f"prueba.{uuid.uuid4().hex[:8]}"
    intentos = []
    logrado = asyncio.get_running_loop().create_future()
    consumidor = buses(nombre_unico("consumidor"))

    @consumidor.al_recibir(tipo)
    async def manejar(datos):
        intentos.append(1)
        if len(intentos) < 3:
            raise RuntimeError("falla temporal")
        logrado.set_result(True)

    publicador = buses(nombre_unico("publicador"))
    await consumidor.conectar()
    await publicador.conectar()

    await publicador.publicar(tipo, {})

    await asyncio.wait_for(logrado, 10)
    assert len(intentos) == 3


async def test_publicar_evento_sin_consumidores_falla_en_vez_de_perderse(buses):
    publicador = buses(nombre_unico("publicador"))
    await publicador.conectar()

    with pytest.raises(DeliveryError):
        await publicador.publicar(f"nadie.{uuid.uuid4().hex[:8]}", {})


async def test_evento_que_siempre_falla_pasa_a_fallidos_tras_el_maximo_de_intentos(buses):
    tipo = f"prueba.{uuid.uuid4().hex[:8]}"
    entregas = []
    consumidor = buses(nombre_unico("consumidor"), espera_base=0)
    publicador = buses(nombre_unico("publicador"))

    @consumidor.al_recibir(tipo)
    async def manejar(datos):
        entregas.append(1)
        raise RuntimeError("correo=ana@correo.cl")

    await consumidor.conectar()
    await publicador.conectar()
    evento_id = uuid.uuid4()
    await publicador.publicar(tipo, {"reserva_id": "r1"}, evento_id=evento_id)

    cola = await publicador._canal.declare_queue(f"{consumidor.servicio}.fallidos", passive=True)
    mensaje = await esperar_mensaje(cola)
    # Margen para detectar entregas de más.
    await asyncio.sleep(1)

    assert len(entregas) == MAX_INTENTOS_EVENTO
    assert mensaje.message_id == str(evento_id)
    assert json.loads(mensaje.body)["datos"] == {"reserva_id": "r1"}
    assert mensaje.headers["x-intentos"] == MAX_INTENTOS_EVENTO
    assert mensaje.headers["x-error"] == "RuntimeError"
    assert datetime.fromisoformat(mensaje.headers["x-fallido-en"])
    assert "ana@correo.cl" not in str(mensaje.headers) + mensaje.body.decode()
    await mensaje.nack(requeue=True)


async def esperar_mensaje(cola):
    async with asyncio.timeout(15):
        while True:
            mensaje = await cola.get(fail=False)
            if mensaje:
                return mensaje
            await asyncio.sleep(0.1)


async def dejar_uno_en_fallidos(buses, manejador_arreglado: asyncio.Event):
    """Consumidor que falla hasta que se marque como arreglado, con un evento ya en fallidos."""
    tipo = f"prueba.{uuid.uuid4().hex[:8]}"
    recibidos = []
    consumidor = buses(nombre_unico("consumidor"), espera_base=0)
    publicador = buses(nombre_unico("publicador"))

    @consumidor.al_recibir(tipo)
    async def manejar(datos):
        if not manejador_arreglado.is_set():
            raise RuntimeError("password=secreta")
        recibidos.append(datos)

    await consumidor.conectar()
    await publicador.conectar()
    await publicador.publicar(tipo, {"correo": "ana@correo.cl"})
    async with asyncio.timeout(15):
        while not await fallidos.listar(URL, consumidor.servicio):
            await asyncio.sleep(0.1)
    return consumidor.servicio, tipo, recibidos


async def test_listar_no_consume_ni_muestra_datos_ni_el_texto_del_error(buses):
    servicio, tipo, _ = await dejar_uno_en_fallidos(buses, asyncio.Event())

    # Más veces que el límite de reentregas por defecto de una cola quorum (20).
    for _ in range(25):
        [fila] = await fallidos.listar(URL, servicio)

    assert fila["tipo"] == tipo
    assert fila["intentos"] == MAX_INTENTOS_EVENTO
    assert fila["error"] == "RuntimeError"
    assert set(fila) == {"id", "tipo", "intentos", "error", "fallido_en"}
    assert "secreta" not in str(fila)
    assert "ana@correo.cl" not in str(fila)


async def test_reenviar_hace_que_el_manejador_arreglado_lo_procese(buses):
    arreglado = asyncio.Event()
    servicio, _, recibidos = await dejar_uno_en_fallidos(buses, arreglado)
    [fila] = await fallidos.listar(URL, servicio)
    arreglado.set()

    assert await fallidos.reenviar(URL, servicio, id="otro-id") == 0
    assert await fallidos.reenviar(URL, servicio, id=fila["id"]) == 1

    async with asyncio.timeout(5):
        while not recibidos:
            await asyncio.sleep(0.05)
    assert recibidos == [{"correo": "ana@correo.cl"}]
    assert await fallidos.listar(URL, servicio) == []


async def test_descartar_exige_indicar_que_y_saca_solo_eso(buses):
    servicio, _, _ = await dejar_uno_en_fallidos(buses, asyncio.Event())
    [fila] = await fallidos.listar(URL, servicio)

    with pytest.raises(ValueError):
        await fallidos.descartar(URL, servicio)
    assert await fallidos.descartar(URL, servicio, id="otro-id") == 0
    assert len(await fallidos.listar(URL, servicio)) == 1
    assert await fallidos.descartar(URL, servicio, id=fila["id"]) == 1
    assert await fallidos.listar(URL, servicio) == []


def test_la_linea_de_comandos_no_descarta_sin_id_ni_todos():
    with pytest.raises(SystemExit) as salida:
        fallidos.main(["descartar", "reservas"])

    assert salida.value.code == 2


async def test_reintento_de_evento_espera_antes_de_volver_a_la_cola(buses):
    tipo = f"prueba.{uuid.uuid4().hex[:8]}"
    momentos = []
    logrado = asyncio.get_running_loop().create_future()
    consumidor = buses(nombre_unico("consumidor"), espera_base=0.3)
    publicador = buses(nombre_unico("publicador"))

    @consumidor.al_recibir(tipo)
    async def manejar(datos):
        momentos.append(time.monotonic())
        if len(momentos) == 1:
            raise RuntimeError("falla temporal")
        logrado.set_result(True)

    await consumidor.conectar()
    await publicador.conectar()
    await publicador.publicar(tipo, {})
    await asyncio.wait_for(logrado, 10)

    assert momentos[1] - momentos[0] >= 0.3
