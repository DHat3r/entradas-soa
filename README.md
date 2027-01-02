# Taquilla, venta de entradas con servicios y RabbitMQ

[![CI](https://github.com/DHat3r/entradas-soa/actions/workflows/ci.yml/badge.svg)](https://github.com/DHat3r/entradas-soa/actions/workflows/ci.yml)

Venta de entradas para eventos, hecha con servicios independientes en Python que solo se comunican por RabbitMQ, y una web en React.

Contratos de mensajes, saga y estados: [docs/arquitectura.md](docs/arquitectura.md)

## Capturas

Hay dos sistemas en la misma web: clientes (`/`) e interno (`/interno`).

### Sistema de clientes

![Portada con el título, los datos clave de la compra y una entrada de ejemplo](docs/capturas/portada.png)
*Portada: qué ofrece y cómo se ve una entrada.*

![Próximos eventos en tarjetas oscuras con forma de entrada troquelada](docs/capturas/eventos.png)
*Próximos eventos: cada tarjeta tiene las muescas de una entrada de papel.*

![Página de un evento con sectores, precios, cupos disponibles y el total](docs/capturas/evento.png)
*Evento: el cliente elige sector y cantidad, y ve el total antes de reservar.*

![Pantalla de pago con el resumen de la reserva y la cuenta regresiva](docs/capturas/pago.png)
*Pago simulado: los cupos quedan apartados por 10 minutos.*

<img src="docs/capturas/entradas-movil.png" alt="Mis entradas en el celular, con el código QR de cada entrada" width="320">

*Mis entradas en el celular: cada entrada tiene su QR y su estado.*

### Dos temas

La web sigue la preferencia del sistema operativo la primera vez, y después recuerda la que elijas con el botón de tema.

![Portada en modo claro, en café claro con blanco pastel](docs/capturas/portada-claro.png)
*Modo claro: café claro con blanco pastel.*

### Sistema interno

![Eventos del organizador como boletos con talón, con una barra de ocupación por sector y los ingresos potenciales en el talón](docs/capturas/interno-eventos.png)
*Eventos: cada boleto muestra la ocupación por sector y, en el talón, lo apartado o vendido y los ingresos potenciales.*

![Boleto de un evento con la sección de validadores abierta: la credencial de un validador y el formulario para asignar otro](docs/capturas/interno-validadores.png)
*Validadores: el organizador asigna y quita a quienes controlan la puerta de cada evento.*

![Formulario para crear un evento con sus sectores](docs/capturas/interno-nuevo-evento.png)
*Nuevo evento: se crea en borrador y se publica cuando está listo.*

![Los boletos de eventos del sistema interno en modo claro](docs/capturas/interno-eventos-claro.png)
*El sistema interno también tiene modo claro.*

![El validador elige entre sus eventos, mostrados como boletos con un botón de opción](docs/capturas/puerta-elegir.png)
*Puerta: el validador elige cuál de sus eventos está controlando.*

![Puerta con el aforo de 5 de 12 adentro y un boleto verde con el talón separado: puede entrar](docs/capturas/puerta-valida.png)
*Puerta: una entrada válida puede pasar.*

![Puerta rechazando una entrada ya usada con un boleto rojo entero: no pasa](docs/capturas/puerta-usada.png)
*Puerta: un QR ya usado se rechaza e indica cuándo se usó.*

<img src="docs/capturas/puerta-camara.png" alt="Puerta en el celular con la cámara leyendo un QR y, debajo, el boleto que dice que puede entrar" width="320">

*Puerta con cámara: el QR se lee con el teléfono y el resultado queda debajo del video.*

> Capturas del diseño anterior (negro con verde esmeralda) en [docs/capturas/v1](docs/capturas/v1).

## Demo

No hay despliegue público. Se corre en local con Docker Compose, según la sección [Cómo ejecutarlo](#cómo-ejecutarlo).

## Qué hace

**Flujo del cliente (`/`)**

- Crea su cuenta y la activa con un enlace que llega por correo.
- Ve los eventos publicados y el detalle de cada sector, con precio y cupos disponibles.
- Reserva de 1 a 6 entradas de un sector. La reserva aparta los cupos y tiene 10 minutos para pagarse.
- Paga con un pago simulado, que solo puede aprobarse o rechazarse.
- Recibe un correo con sus entradas y las ve en "Mis entradas".

**Flujo del equipo interno (`/interno`)**

- El organizador crea eventos con sectores, los publica, ve los cupos apartados o vendidos y los ingresos potenciales, y asigna validadores a cada evento.
- El validador elige uno de sus eventos, ve cuánta gente entró y valida entradas con la cámara del teléfono, con un lector o pegando el código del QR. Solo puede validar entradas de los eventos que tiene asignados, y cada entrada entra una sola vez.

## Stack

| Capa | Tecnología |
|------|------------|
| Lenguaje y API | Python 3.14, FastAPI (solo en el gateway) |
| Mensajería | aio-pika, RabbitMQ 4 |
| Base de datos | PostgreSQL 17, SQLAlchemy 2 + Alembic |
| Seguridad | argon2 + JWT |
| Límite de intentos | Redis 8 |
| Frontend | React 19 + TypeScript + Vite, servido por nginx |
| Correo de desarrollo | Mailpit |
| Infraestructura | Docker Compose, GitHub Actions |

## Cómo ejecutarlo

Necesitas Docker con Docker Compose.

```bash
git clone https://github.com/DHat3r/entradas-soa.git
cd entradas-soa
cp .env.example .env
docker compose up --build
```

Direcciones una vez levantado:

- Web: http://localhost:8080
- Sistema interno: http://localhost:8080/interno
- Swagger: http://localhost:8080/api/docs
- Correos (Mailpit): http://localhost:8025
- Panel de RabbitMQ: http://localhost:15672 (con `RABBITMQ_USER` y `RABBITMQ_PASSWORD` del `.env`)

La cámara de la puerta funciona en `localhost`. Desde cualquier otra dirección, como un teléfono en la misma red, el navegador la exige por HTTPS. El campo de código sigue funcionando sin ella.

Las cuentas de cliente se crean en la web. El enlace de confirmación llega a Mailpit, porque en local no se envían correos reales.

Cuentas internas de demo: `organizador@entradas.dev` y `validador@entradas.dev`. La contraseña es la de `SEED_PASSWORD` en `.env.example` (`Demo1234!`).

La base parte vacía. Para empezar con seis eventos de ejemplo a la venta, ya asignados al validador de demo, levanta el stack con el perfil `demo`:

```bash
docker compose --profile demo up --build
```

Se puede repetir sin duplicar eventos. Sin ese perfil, entra como organizador, crea un evento y publícalo. Para usar la puerta como validador, asígnalo antes al evento desde "Validadores en la puerta".

Si actualizas una instalación que ya existía, asigna los validadores a sus eventos: parten sin ninguno y hasta entonces no pueden validar.

> **Advertencia:** los valores de `.env.example` son solo para desarrollo. Fuera de tu equipo cambia `JWT_SECRET`, `QR_SECRET`, las contraseñas de PostgreSQL y RabbitMQ, y `SEED_PASSWORD`. En local `COOKIE_SECURE` va en `false` porque no hay HTTPS; si el sitio se sirve con HTTPS, déjalo en `true`.

### Eventos fallidos

Un evento que falla 10 veces queda en la cola `<servicio>.fallidos`. Para revisarlo y, una vez corregida la causa, reenviarlo:

```bash
docker compose exec reservas python -m mensajeria.fallidos listar reservas
docker compose exec reservas python -m mensajeria.fallidos reenviar reservas --id <id>
```

También existe `descartar` (con `--id` o `--todos`). El detalle está en [docs/arquitectura.md](docs/arquitectura.md#eventos-fallidos).

RabbitMQ y PostgreSQL guardan sus credenciales en sus volúmenes en el primer arranque. Si cambias esas contraseñas en `.env` después, recrea los volúmenes con `docker compose down -v`, lo que también borra los datos.

## Tests

Para los tests de Python hay que levantar PostgreSQL, RabbitMQ y Redis, porque algunas suites usan las dependencias reales:

```bash
docker compose -f docker-compose.yml -f docker-compose.dev.yml up -d --wait postgres rabbitmq redis
```

Crea el venv e instala las dependencias. Para cada servicio, reemplaza `services/<servicio>` por la carpeta que vayas a probar (por ejemplo `services/auth`):

```bash
python -m venv .venv
.venv\Scripts\activate        # en Linux o macOS: source .venv/bin/activate
pip install -r requirements-dev.txt -e libs/mensajeria -e libs/basedatos -r services/<servicio>/requirements.txt
```

Corre las suites de Python desde cada carpeta:

```bash
cd services/auth
python -m pytest
```

Frontend:

```bash
cd frontend
npm ci
npm test
```

E2E: recorre la compra completa por nginx, así que necesita todo el stack arriba. Crea eventos y usuarios de prueba en la base local.

```bash
docker compose up -d --build --wait
pip install pytest httpx
cd e2e
python -m pytest
```

El workflow `.github/workflows/ci.yml` corre el lint con ruff, los tests de cada carpeta, las migraciones (`alembic upgrade head` y `alembic check`), el frontend y el e2e.

Cantidad de tests por carpeta, contada con `python -m pytest --collect-only -q` y `npx vitest run`:

| Carpeta | Tests |
|---------|------:|
| `libs/mensajeria` | 15 |
| `libs/basedatos` | 6 |
| `services/auth` | 25 |
| `services/gateway` | 30 |
| `services/eventos` | 31 |
| `services/reservas` | 34 |
| `services/pagos` | 7 |
| `services/entradas` | 33 |
| `services/notificaciones` | 9 |
| `demo` | 7 |
| **Subtotal Python** | **197** |
| `e2e` (necesita el stack) | 8 |
| `frontend` (Vitest) | 56 |
| **Total** | **261** |

## Arquitectura

Servicios independientes que solo se hablan por RabbitMQ. El gateway es la única puerta HTTP, y cada servicio tiene su propio esquema en PostgreSQL.

```mermaid
flowchart LR
    navegador["Navegador"] --> nginx["nginx :8080"]
    nginx -->|"/"| web["web (React)"]
    nginx -->|"/api"| gateway["gateway (FastAPI)"]
    gateway --> rabbit[("RabbitMQ")]
    gateway --> redis[("Redis")]
    rabbit --> auth["auth"]
    rabbit --> eventos["eventos"]
    rabbit --> reservas["reservas"]
    rabbit --> pagos["pagos"]
    rabbit --> entradas["entradas"]
    rabbit --> notificaciones["notificaciones"]
    auth & eventos & reservas & pagos & entradas & notificaciones --> postgres[("PostgreSQL 17, un esquema por servicio")]
    notificaciones --> mailpit["Mailpit"]
```

Diagrama resumido de la compra, copiado de [docs/arquitectura.md](docs/arquitectura.md):

```mermaid
sequenceDiagram
    actor C as Cliente
    participant R as reservas
    participant E as eventos
    participant P as pagos
    participant T as entradas
    participant N as notificaciones

    C->>R: crear reserva
    R->>E: apartar_cupos (RPC)
    E-->>R: precio y nombres
    R-->>C: PENDIENTE_PAGO, vence en 10 min
    C->>R: pagar
    R-->>C: PAGANDO
    R-)P: pago.solicitado
    alt pago aprobado
        P-)R: pago.aprobado
        R-)T: reserva.confirmada
        T-)N: entradas.emitidas
        N-->>C: correo con QR
    else pago rechazado
        P-)R: pago.rechazado
        R-)E: reserva.cancelada
    end
```

## Decisiones técnicas

- **RabbitMQ con pedir-responder y con eventos:** las acciones que necesitan respuesta, como el login o apartar cupos, usan pedir-responder con un plazo (5 segundos en el gateway y 3 para apartar cupos, para que `reservas` alcance a compensar). Los cambios de estado de la compra se publican como eventos, para que cada servicio reaccione sin acoplarse a los demás.
- **Saga en vez de transacción distribuida:** entre servicios no hay una transacción común. Cada paso confirma lo suyo, y si algo falla después, un paso compensatorio libera el cupo.
- **Descuento atómico de cupos:** el `UPDATE` solo descuenta si hay disponibles, así que no se puede vender de más. La prueba e2e lanza 50 compras simultáneas por 10 cupos contra el stack real y comprueba que solo 10 se aprueban.
- **Idempotencia de mensajes:** RabbitMQ entrega al menos una vez. Cada transición bloquea la fila y comprueba el estado esperado, y la tabla de apartados usa la reserva como clave primaria, así que un mensaje repetido no cambia nada.
- **`SELECT FOR UPDATE` en vez de un `UPDATE` condicionado:** en READ COMMITTED, un `UPDATE ... WHERE estado = 'PAGANDO'` no espera si la versión visible de la fila no cumple el filtro, y un mensaje que llegara mientras otra transacción tiene la fila sin confirmar se perdería. Un test lo reproduce.
- **Reintentos con espera y reparación:** un fallo pasajero no agota los intentos en milisegundos, y una tarea reenvía los pasos atascados, porque cada consumidor tolera repetirlos.
- **Outbox transaccional:** el evento se guarda en la misma transacción que el cambio de estado y una tarea lo publica después. Si RabbitMQ está caído, la compra queda esperando en la tabla en vez de fallar o quedar a medias.
- **Cola de mensajes fallidos:** lo que agota sus reintentos se aparta con el tipo de error, sin el texto de la excepción, y se puede reenviar cuando la causa está corregida.
- **Gateway delgado y permisos en cada servicio:** el gateway valida el JWT y traduce HTTP a mensajes. Cada servicio vuelve a exigir el rol de la acción, así que no depende solo de la puerta.
- **Registro con confirmación por correo:** la API responde igual exista o no la cuenta, y el usuario se crea al confirmar.
- **Límite de intentos en Redis:** la cuenta no se pierde al reiniciar el gateway. Si Redis no responde, sigue en memoria.
- **Cookie `httpOnly` y `SameSite=Strict`:** JavaScript no puede leer la sesión y el navegador no la envía desde otros sitios. La web y la API comparten origen gracias al proxy de nginx.
- **QR firmado con HMAC:** un código inventado o alterado se rechaza sin consultar la base.
- **Asignación de validadores en `entradas`:** el permiso se comprueba en el mismo `UPDATE` que marca la entrada, así que quitarlo surte efecto al instante aunque la sesión siga abierta. Nombre, lugar y fecha del evento se copian en la asignación para que la puerta no dependa de `eventos` ni de `auth`.
- **QR leído en el navegador:** jsQR se descarga solo al encender la cámara. No se usa `BarcodeDetector` porque no existe en iOS ni en Windows. Un mismo código no se reenvía mientras siga a la vista, para no responder "ya usada" a quien acaba de entrar.
- **Precio calculado por el servidor:** el cliente no envía montos. `reservas` usa el precio que devuelve `eventos`.
- **Un esquema por servicio en una sola base:** simplifica el entorno local. Es un compromiso frente a una base por servicio: los servicios no comparten tablas, pero sí una misma instancia de PostgreSQL.

## Límites conocidos

- **Tope de reservas por cliente, no de entradas por evento.** Cada cliente puede tener 3 reservas sin pagar, de hasta 6 entradas y 10 minutos de vigencia. Con varias cuentas se podría saltar.
- **El outbox agrega hasta medio segundo por paso** porque consulta la tabla a intervalos. El orden no está garantizado si un evento se pospone o si corren varias instancias.
- **Los fallidos se revisan a mano.** No hay alerta cuando llega uno.
- **Se puede frenar el registro de otra persona.** Quien pida 3 registros con un correo ajeno impide que su dueño reciba otro enlace durante una hora.
- **El token de confirmación viaja en el evento.** Pasa por RabbitMQ y queda en la tabla `eventos_pendientes` hasta que se publica.
- **Pago simulado.** No hay pasarela real ni reembolsos.
- **Las cuentas de validador solo se crean por seed.** El organizador asigna cuentas que ya existen, no crea nuevas.
- **La asignación guarda una copia del nombre, lugar y fecha del evento.** Hoy un evento no se edita; si se pudiera, habría que actualizar la copia.

## Qué mejoraría con más tiempo

- Alertas cuando llega un evento a fallidos.
- Una base de datos por servicio.
- Crear cuentas de validador desde el sistema interno.
- Despliegue público.
- Trazas entre servicios.

## Origen

Este proyecto nace de `SCG-SOA`, un control de gastos hecho en equipo en un ramo de Arquitectura de Software de la universidad, con un bus TCP. Aquí se cambió el dominio, se reemplazó el bus por RabbitMQ y Supabase por un stack local. No reutiliza el código de ese proyecto.

## Autor

Leandro · [GitHub](https://github.com/DHat3r)
