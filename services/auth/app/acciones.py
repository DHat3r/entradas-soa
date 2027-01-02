import asyncio
import secrets
from datetime import timedelta
from hashlib import sha256

from basedatos import Sesiones
from basedatos.outbox import encolar
from mensajeria import ErrorDeNegocio, exigir_rol
from pydantic import BaseModel, EmailStr, Field
from sqlalchemy import delete, func, select
from sqlalchemy.exc import IntegrityError

from app.modelos import EventoPendiente, RegistroPendiente, Usuario
from app.seguridad import emitir_token, hashear, verificar

DURACION_REGISTRO = timedelta(hours=24)
MAX_CORREOS_POR_HORA = 3


class Registro(BaseModel):
    nombre: str = Field(min_length=2, max_length=120)
    correo: EmailStr
    # Tope para que nadie haga trabajar a argon2 con una contraseña gigante.
    password: str = Field(min_length=8, max_length=128)


class Confirmacion(BaseModel):
    token: str = Field(min_length=1, max_length=100)


class Login(BaseModel):
    correo: EmailStr
    password: str = Field(max_length=128)


class CorreoDeValidador(BaseModel):
    correo: EmailStr


def hash_de_token(token: str) -> str:
    # Basta un hash rápido: el token es aleatorio y largo, no una contraseña que se pueda adivinar.
    return sha256(token.encode()).hexdigest()


def a_dict(usuario: Usuario) -> dict:
    return {
        "id": str(usuario.id),
        "nombre": usuario.nombre,
        "correo": usuario.correo,
        "rol": usuario.rol,
    }


def registrar_acciones(bus, sesiones: Sesiones, jwt_secret: str) -> None:
    @bus.accion("registrar")
    async def registrar(datos: dict, identidad) -> None:
        """Siempre responde igual y hace el mismo trabajo: quien pregunta no sabe si hay cuenta."""
        registro = Registro(**datos)
        correo = registro.correo.lower()
        # En un hilo aparte: argon2 tarda a propósito y no debe frenar a los demás pedidos.
        password_hash = await asyncio.to_thread(hashear, registro.password)
        token = secrets.token_urlsafe(32)
        async with sesiones() as sesion:
            await sesion.execute(
                delete(RegistroPendiente).where(
                    RegistroPendiente.creado_en < func.now() - DURACION_REGISTRO
                )
            )
            recientes = await sesion.scalar(
                select(func.count())
                .select_from(RegistroPendiente)
                .where(
                    RegistroPendiente.correo == correo,
                    RegistroPendiente.creado_en > func.now() - timedelta(hours=1),
                )
            )
            # El límite por IP no basta: sin este tope se podría llenar de correos a otra persona.
            if recientes < MAX_CORREOS_POR_HORA:
                existe = await sesion.scalar(select(Usuario.id).where(Usuario.correo == correo))
                sesion.add(
                    RegistroPendiente(
                        token_hash=hash_de_token(token),
                        nombre=registro.nombre.strip(),
                        correo=correo,
                        password_hash=password_hash,
                    )
                )
                if existe:
                    encolar(sesion, EventoPendiente, "cuenta.repetida", {"correo": correo})
                else:
                    aviso = {"correo": correo, "token": token}
                    encolar(sesion, EventoPendiente, "cuenta.por_confirmar", aviso)
            await sesion.commit()

    @bus.accion("confirmar")
    async def confirmar(datos: dict, identidad) -> dict:
        token_hash = hash_de_token(Confirmacion(**datos).token)
        enlace_invalido = ErrorDeNegocio("no_encontrado", "El enlace venció o ya se usó")
        async with sesiones() as sesion:
            pendiente = await sesion.scalar(
                select(RegistroPendiente).where(
                    RegistroPendiente.token_hash == token_hash,
                    RegistroPendiente.creado_en > func.now() - DURACION_REGISTRO,
                )
            )
            if pendiente is None:
                raise enlace_invalido
            # El rol está fijo: los datos del cliente nunca deciden permisos.
            usuario = Usuario(
                nombre=pendiente.nombre,
                correo=pendiente.correo,
                password_hash=pendiente.password_hash,
                rol="cliente",
            )
            sesion.add(usuario)
            try:
                await sesion.flush()
            except IntegrityError as error:
                raise enlace_invalido from error
            # También los demás enlaces de ese correo: ya no sirven.
            await sesion.execute(
                delete(RegistroPendiente).where(RegistroPendiente.correo == usuario.correo)
            )
            await sesion.commit()
        return a_dict(usuario)

    @bus.accion("login")
    async def login(datos: dict, identidad) -> dict:
        credenciales = Login(**datos)
        async with sesiones() as sesion:
            usuario = await sesion.scalar(
                select(Usuario).where(Usuario.correo == credenciales.correo.lower())
            )
        hash_guardado = usuario.password_hash if usuario else None
        if not await asyncio.to_thread(verificar, credenciales.password, hash_guardado):
            raise ErrorDeNegocio("no_autorizado", "Correo o contraseña incorrectos")
        return {"token": emitir_token(usuario, jwt_secret), "usuario": a_dict(usuario)}

    @bus.accion("buscar_validador")
    async def buscar_validador(datos: dict, identidad) -> dict:
        exigir_rol(identidad, "organizador")
        correo = CorreoDeValidador(**datos).correo.lower()
        async with sesiones() as sesion:
            usuario = await sesion.scalar(
                select(Usuario).where(Usuario.correo == correo, Usuario.rol == "validador")
            )
        # No distingue "no existe" de "es un cliente": así no revela quién compra entradas.
        if usuario is None:
            raise ErrorDeNegocio("no_encontrado", "No hay un validador con ese correo")
        return a_dict(usuario)


async def sembrar_internos(sesiones: Sesiones, cuentas: list[tuple[str, str, str, str]]) -> None:
    """Crea las cuentas internas si no existen. Es la única forma de obtener esos roles."""
    async with sesiones() as sesion:
        for nombre, correo, password, rol in cuentas:
            correo = correo.lower()
            existe = await sesion.scalar(select(Usuario.id).where(Usuario.correo == correo))
            if not existe:
                sesion.add(
                    Usuario(nombre=nombre, correo=correo, password_hash=hashear(password), rol=rol)
                )
        await sesion.commit()
