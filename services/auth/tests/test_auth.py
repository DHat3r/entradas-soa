from datetime import timedelta

import jwt
import pytest
from basedatos import sesiones_de_prueba
from basedatos.outbox import despachar_pendientes
from mensajeria import BusDePrueba, ErrorDeNegocio
from sqlalchemy import func, select, update

from app.acciones import MAX_CORREOS_POR_HORA, registrar_acciones, sembrar_internos
from app.modelos import Base, EventoPendiente, RegistroPendiente, Usuario

SECRETO = "secreto-de-prueba-con-mas-de-32-caracteres"
ANA = {"nombre": "Ana Pérez", "correo": "Ana@Correo.cl", "password": "Clave1234"}


@pytest.fixture
async def sesiones():
    async with sesiones_de_prueba(Base.metadata) as creadas:
        yield creadas


@pytest.fixture
def bus(sesiones):
    async def despachar():
        await despachar_pendientes(bus, sesiones, EventoPendiente)

    bus = BusDePrueba("auth", al_terminar=despachar)
    registrar_acciones(bus, sesiones, SECRETO)
    return bus


async def pedir_registro(bus, **cambios) -> str:
    """Registra y devuelve el token que le llegaría al dueño del correo."""
    await bus.llamar("registrar", {**ANA, **cambios})
    tipo, datos = bus.publicados[-1]
    assert tipo == "cuenta.por_confirmar"
    return datos["token"]


async def crear_cuenta(bus, **cambios) -> dict:
    return await bus.llamar("confirmar", {"token": await pedir_registro(bus, **cambios)})


async def falla(bus, accion: str, datos: dict) -> str:
    with pytest.raises(ErrorDeNegocio) as error:
        await bus.llamar(accion, datos)
    return error.value.codigo


async def test_confirmar_crea_un_cliente_con_correo_normalizado(bus):
    usuario = await crear_cuenta(bus)

    assert usuario["rol"] == "cliente"
    assert usuario["correo"] == "ana@correo.cl"
    assert "password" not in usuario and "password_hash" not in usuario


async def test_registro_ignora_un_rol_enviado_por_el_cliente(bus):
    assert (await crear_cuenta(bus, rol="organizador"))["rol"] == "cliente"


async def test_ni_la_contrasena_ni_el_token_se_guardan_en_texto_plano(bus, sesiones):
    token = await pedir_registro(bus)

    async with sesiones() as sesion:
        pendiente = await sesion.scalar(select(RegistroPendiente))

    assert pendiente.password_hash.startswith("$argon2")
    assert token not in pendiente.token_hash


async def test_sin_confirmar_no_hay_cuenta(bus):
    await pedir_registro(bus)

    assert await falla(bus, "login", {k: ANA[k] for k in ("correo", "password")}) == "no_autorizado"


async def test_registrar_un_correo_con_cuenta_responde_igual_y_no_la_cambia(bus):
    nueva = await bus.llamar("registrar", ANA)
    await bus.llamar("confirmar", {"token": bus.publicados[-1][1]["token"]})

    repetida = await bus.llamar(
        "registrar", {**ANA, "correo": "ana@correo.cl", "password": "OtraClave99"}
    )

    assert repetida == nueva
    # El aviso va solo al dueño del correo, y sin token: no hay nada que confirmar.
    assert bus.publicados[-1] == ("cuenta.repetida", {"correo": "ana@correo.cl"})
    await bus.llamar("login", {"correo": "ana@correo.cl", "password": ANA["password"]})


async def test_otra_persona_no_puede_cambiar_la_clave_de_un_registro_sin_confirmar(bus):
    token_de_ana = await pedir_registro(bus)
    token_ajeno = await pedir_registro(bus, password="ClaveIntrusa1")

    await bus.llamar("confirmar", {"token": token_de_ana})

    await bus.llamar("login", {"correo": ANA["correo"], "password": ANA["password"]})
    intrusa = {"correo": ANA["correo"], "password": "ClaveIntrusa1"}
    assert await falla(bus, "login", intrusa) == "no_autorizado"
    assert await falla(bus, "confirmar", {"token": token_ajeno}) == "no_encontrado"


async def test_un_enlace_sirve_una_sola_vez(bus):
    token = await pedir_registro(bus)
    await bus.llamar("confirmar", {"token": token})

    assert await falla(bus, "confirmar", {"token": token}) == "no_encontrado"


async def test_un_enlace_vencido_no_crea_la_cuenta_y_el_registro_se_borra(bus, sesiones):
    token = await pedir_registro(bus)
    async with sesiones() as sesion:
        await sesion.execute(
            update(RegistroPendiente).values(creado_en=func.now() - timedelta(hours=25))
        )
        await sesion.commit()

    assert await falla(bus, "confirmar", {"token": token}) == "no_encontrado"

    await pedir_registro(bus, correo="otra@correo.cl")
    async with sesiones() as sesion:
        assert (await sesion.scalars(select(RegistroPendiente.correo))).all() == ["otra@correo.cl"]


@pytest.mark.parametrize("con_cuenta", [False, True])
async def test_no_se_puede_llenar_de_correos_a_otra_persona(bus, con_cuenta):
    if con_cuenta:
        await crear_cuenta(bus)
    bus.publicados.clear()

    for _ in range(MAX_CORREOS_POR_HORA + 2):
        assert await bus.llamar("registrar", ANA) is None

    assert len(bus.publicados) == MAX_CORREOS_POR_HORA


async def test_un_token_inventado_no_confirma_nada(bus):
    assert await falla(bus, "confirmar", {"token": "inventado"}) == "no_encontrado"
    assert await falla(bus, "confirmar", {"token": ""}) == "validacion"


@pytest.mark.parametrize(
    "cambio",
    [{"password": "corta"}, {"correo": "no-es-correo"}, {"nombre": ""}, {"password": "x" * 129}],
)
async def test_registro_rechaza_datos_invalidos(bus, cambio):
    with pytest.raises(ErrorDeNegocio) as error:
        await bus.llamar("registrar", {**ANA, **cambio})

    assert error.value.codigo == "validacion"


async def test_login_devuelve_un_token_con_la_identidad(bus):
    creado = await crear_cuenta(bus)

    respuesta = await bus.llamar("login", {"correo": "ana@correo.cl", "password": ANA["password"]})

    claims = jwt.decode(respuesta["token"], SECRETO, algorithms=["HS256"])
    assert claims["sub"] == creado["id"]
    assert claims["rol"] == "cliente"
    assert claims["exp"] > claims["iat"]


@pytest.mark.parametrize(
    "credenciales",
    [
        {"correo": "ana@correo.cl", "password": "ClaveMala1"},
        {"correo": "nadie@correo.cl", "password": "Clave1234"},
    ],
)
async def test_login_falla_con_el_mismo_mensaje_si_la_clave_o_el_correo_son_malos(
    bus, credenciales
):
    await crear_cuenta(bus)

    with pytest.raises(ErrorDeNegocio) as error:
        await bus.llamar("login", credenciales)

    assert error.value.codigo == "no_autorizado"
    assert error.value.mensaje == "Correo o contraseña incorrectos"


async def test_seed_crea_cuentas_internas_una_sola_vez(sesiones, bus):
    cuentas = [("Org", "org@entradas.dev", "Clave1234", "organizador")]

    await sembrar_internos(sesiones, cuentas)
    await sembrar_internos(sesiones, cuentas)

    respuesta = await bus.llamar("login", {"correo": "org@entradas.dev", "password": "Clave1234"})
    assert respuesta["usuario"]["rol"] == "organizador"
    async with sesiones() as sesion:
        assert len((await sesion.scalars(select(Usuario))).all()) == 1


ORGANIZADOR = {"usuario_id": "u1", "rol": "organizador", "correo": "org@entradas.dev"}
PUERTA = ("Puerta", "puerta@entradas.dev", "Clave1234", "validador")


async def test_buscar_validador_ignora_mayusculas_y_no_expone_el_hash(sesiones, bus):
    await sembrar_internos(sesiones, [PUERTA])

    encontrado = await bus.llamar(
        "buscar_validador", {"correo": "Puerta@Entradas.DEV"}, ORGANIZADOR
    )

    assert encontrado["correo"] == "puerta@entradas.dev"
    assert encontrado["rol"] == "validador"
    assert "password_hash" not in encontrado


@pytest.mark.parametrize("correo", ["nadie@correo.cl", "ana@correo.cl"])
async def test_buscar_validador_no_distingue_un_cliente_de_un_correo_inexistente(bus, correo):
    await crear_cuenta(bus)

    with pytest.raises(ErrorDeNegocio) as error:
        await bus.llamar("buscar_validador", {"correo": correo}, ORGANIZADOR)

    assert error.value.codigo == "no_encontrado"
    assert error.value.mensaje == "No hay un validador con ese correo"


@pytest.mark.parametrize(
    ("identidad", "codigo"),
    [
        (None, "no_autorizado"),
        ({**ORGANIZADOR, "rol": "cliente"}, "prohibido"),
        ({**ORGANIZADOR, "rol": "validador"}, "prohibido"),
    ],
)
async def test_buscar_validador_exige_ser_organizador(bus, identidad, codigo):
    with pytest.raises(ErrorDeNegocio) as error:
        await bus.llamar("buscar_validador", {"correo": "puerta@entradas.dev"}, identidad)

    assert error.value.codigo == codigo
