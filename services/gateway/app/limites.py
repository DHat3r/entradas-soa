"""Límite de intentos por IP para el login y el registro."""

import logging
import time
from collections import defaultdict

from redis.asyncio import Redis
from redis.asyncio.retry import Retry
from redis.backoff import NoBackoff
from redis.exceptions import RedisError

MAX_INTENTOS = 5
VENTANA_SEGUNDOS = 60
ESPERA_REDIS_SEGUNDOS = 0.5

log = logging.getLogger("limites")


class LimitadorEnMemoria:
    """Ventana deslizante. Vale solo para esta instancia del gateway."""

    def __init__(self, ahora=time.monotonic) -> None:
        self._ahora = ahora
        self._intentos: dict[str, list[float]] = defaultdict(list)

    async def permitir(self, ip: str) -> bool:
        limite = self._ahora() - VENTANA_SEGUNDOS
        recientes = [t for t in self._intentos[ip] if t > limite]
        permitido = len(recientes) < MAX_INTENTOS
        if permitido:
            recientes.append(self._ahora())
        self._intentos[ip] = recientes
        return permitido


class LimitadorEnRedis:
    """Cuenta compartida entre instancias, que no se pierde al reiniciar el gateway.

    Si Redis no responde, sigue con un límite en memoria: bloquear a todos dejaría el sitio sin
    login, y dejar pasar a todos abriría la puerta a probar contraseñas.
    """

    def __init__(self, redis: Redis, nombre: str) -> None:
        self._redis = redis
        self._nombre = nombre
        self._respaldo = LimitadorEnMemoria()

    async def permitir(self, ip: str) -> bool:
        clave = f"intentos:{self._nombre}:{ip}"
        try:
            # Las dos órdenes van juntas: sin vencimiento, la IP quedaría bloqueada para siempre.
            async with self._redis.pipeline(transaction=True) as orden:
                orden.incr(clave)
                orden.expire(clave, VENTANA_SEGUNDOS, nx=True)
                intentos, _ = await orden.execute()
        except (RedisError, OSError) as error:
            log.warning("Redis no responde (%s): límite en memoria", type(error).__name__)
            return await self._respaldo.permitir(ip)
        return intentos <= MAX_INTENTOS


def conectar_redis(url: str) -> Redis:
    # Sin reintentos: con Redis caído, cada login esperaría varios segundos antes del respaldo.
    return Redis.from_url(
        url,
        socket_timeout=ESPERA_REDIS_SEGUNDOS,
        socket_connect_timeout=ESPERA_REDIS_SEGUNDOS,
        retry=Retry(NoBackoff(), 0),
    )
