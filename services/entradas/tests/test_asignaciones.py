import uuid

import pytest
from basedatos import sesiones_de_prueba
from basedatos.outbox import despachar_pendientes
from mensajeria import BusDePrueba, ErrorDeNegocio, SinRespuesta

from app.acciones import registrar_acciones
from app.asignaciones import registrar_asignaciones
from app.modelos import Base, EventoPendiente

SECRETO = "secreto-de-qr-con-mas-de-32-caracteres"


def persona(rol: str) -> dict:
    return {"usuario_id": str(uuid.uuid4()), "rol": rol, "correo": f"{rol}@entradas.dev"}


ORGANIZADOR = persona("organizador")
OTRO_ORGANIZADOR = persona("organizador")
VALIDADOR = persona("validador")
CLIENTE = persona("cliente")
CUENTA = {"id": VALIDADOR["usuario_id"], "nombre": "Vale Puerta", "correo": VALIDADOR["correo"]}


def evento(dueno: dict | None = ORGANIZADOR, nombre: str = "Concierto") -> dict:
    datos = {
        "id": str(uuid.uuid4()),
        "nombre": nombre,
        "lugar": "Teatro",
        "fecha": "2027-03-01T23:00:00+00:00",
    }
    # Eventos solo le muestra organizador_id al dueño.
    if dueno:
        datos["organizador_id"] = dueno["usuario_id"]
    return datos


@pytest.fixture
async def sesiones():
    async with sesiones_de_prueba(Base.metadata) as creadas:
        yield creadas


@pytest.fixture
def bus(sesiones):
    async def despachar():
        await despachar_pendientes(bus, sesiones, EventoPendiente)

    bus = BusDePrueba("entradas", al_terminar=despachar)
    registrar_acciones(bus, sesiones, SECRETO)
    registrar_asignaciones(bus, sesiones)
    bus.respuestas[("auth", "buscar_validador")] = CUENTA
    return bus


async def asignar(bus, datos_evento: dict, identidad: dict = ORGANIZADOR) -> dict:
    bus.respuestas[("eventos", "detalle")] = datos_evento
    pedido = {"evento_id": datos_evento["id"], "correo": CUENTA["correo"]}
    return await bus.llamar("asignar_validador", pedido, identidad)


async def emitir(bus, datos_evento: dict, cantidad: int = 1) -> list[str]:
    reserva = {
        "reserva_id": str(uuid.uuid4()),
        "cliente_id": CLIENTE["usuario_id"],
        "cliente_correo": CLIENTE["correo"],
        "evento_id": datos_evento["id"],
        "evento_nombre": datos_evento["nombre"],
        "sector_nombre": "General",
        "cantidad": cantidad,
        "organizador_id": ORGANIZADOR["usuario_id"],
    }
    await bus.entregar("reserva.confirmada", reserva)
    return [e["codigo"] for e in bus.publicados[-1][1]["entradas"]]


async def validar(bus, codigo: str, **extra) -> dict:
    return await bus.llamar("validar", {"codigo": codigo, **extra}, VALIDADOR)


async def falla(bus, accion: str, datos: dict, identidad) -> str:
    with pytest.raises(ErrorDeNegocio) as error:
        await bus.llamar(accion, datos, identidad)
    return error.value.codigo


async def test_sin_asignacion_no_valida_y_la_entrada_queda_sin_usar(bus):
    concierto = evento()
    [codigo] = await emitir(bus, concierto)

    assert await falla(bus, "validar", {"codigo": codigo}, VALIDADOR) == "no_encontrado"

    await asignar(bus, concierto)
    assert (await validar(bus, codigo))["resultado"] == "valida"


async def test_al_quitarlo_deja_de_poder_validar(bus):
    concierto = evento()
    await asignar(bus, concierto)
    primero, segundo = await emitir(bus, concierto, cantidad=2)
    assert (await validar(bus, primero))["resultado"] == "valida"

    pedido = {"evento_id": concierto["id"], "validador_id": CUENTA["id"]}
    await bus.llamar("quitar_validador", pedido, ORGANIZADOR)

    assert await falla(bus, "validar", {"codigo": segundo}, VALIDADOR) == "no_encontrado"


async def test_en_la_puerta_de_otro_evento_suyo_no_marca_la_entrada(bus):
    concierto, obra = evento(), evento(nombre="Obra")
    await asignar(bus, concierto)
    await asignar(bus, obra)
    [codigo] = await emitir(bus, concierto)

    datos = {"codigo": codigo, "evento_id": obra["id"]}
    assert await falla(bus, "validar", datos, VALIDADOR) == "no_encontrado"

    resultado = await validar(bus, codigo, evento_id=concierto["id"])
    assert resultado["resultado"] == "valida"


@pytest.mark.parametrize("dueno", [OTRO_ORGANIZADOR, None])
async def test_no_asigna_en_un_evento_ajeno_ni_consulta_cuentas(bus, dueno):
    bus.respuestas[("eventos", "detalle")] = ajeno = evento(dueno)
    pedido = {"evento_id": ajeno["id"], "correo": CUENTA["correo"]}

    assert await falla(bus, "asignar_validador", pedido, ORGANIZADOR) == "no_encontrado"
    assert [servicio for servicio, _, _ in bus.pedidos] == ["eventos"]


async def test_asignar_dos_veces_no_duplica(bus):
    concierto = evento()

    await asignar(bus, concierto)
    await asignar(bus, concierto)

    lista = await bus.llamar("listar_validadores", {"evento_id": concierto["id"]}, ORGANIZADOR)
    assert lista == [CUENTA]


async def test_otro_organizador_no_lista_ni_quita_asignaciones_ajenas(bus):
    concierto = evento()
    await asignar(bus, concierto)
    pedido = {"evento_id": concierto["id"]}

    assert await bus.llamar("listar_validadores", pedido, OTRO_ORGANIZADOR) == []
    await bus.llamar("quitar_validador", {**pedido, "validador_id": CUENTA["id"]}, OTRO_ORGANIZADOR)

    assert await bus.llamar("listar_validadores", pedido, ORGANIZADOR) == [CUENTA]


@pytest.mark.parametrize("identidad", [CLIENTE, VALIDADOR])
async def test_solo_un_organizador_asigna(bus, identidad):
    pedido = {"evento_id": str(uuid.uuid4()), "correo": CUENTA["correo"]}

    assert await falla(bus, "asignar_validador", pedido, identidad) == "prohibido"
    assert bus.pedidos == []


async def test_mis_puertas_trae_solo_las_propias_con_sus_conteos(bus):
    concierto, sin_asignar = evento(), evento(nombre="Obra")
    await asignar(bus, concierto)
    codigos = await emitir(bus, concierto, cantidad=3)
    await emitir(bus, sin_asignar, cantidad=2)
    await validar(bus, codigos[0])

    [puerta] = await bus.llamar("mis_puertas", identidad=VALIDADOR)

    assert puerta["evento_id"] == concierto["id"]
    assert (puerta["nombre"], puerta["lugar"]) == ("Concierto", "Teatro")
    assert (puerta["emitidas"], puerta["ingresaron"]) == (3, 1)
    assert await bus.llamar("mis_puertas", identidad=persona("validador")) == []


@pytest.mark.parametrize("caido", [("eventos", "detalle"), ("auth", "buscar_validador")])
async def test_si_otro_servicio_no_responde_queda_no_disponible(bus, caido):
    concierto = evento()
    bus.respuestas[("eventos", "detalle")] = concierto
    bus.respuestas[caido] = SinRespuesta("no respondió")
    pedido = {"evento_id": concierto["id"], "correo": CUENTA["correo"]}

    assert await falla(bus, "asignar_validador", pedido, ORGANIZADOR) == "no_disponible"
