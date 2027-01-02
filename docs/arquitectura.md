# Arquitectura

Venta de entradas construida como servicios independientes que solo se hablan por RabbitMQ.
Este documento es el contrato: si un mensaje cambia, se cambia primero aquí.

## Piezas

| Pieza | Responsabilidad | Esquema en PostgreSQL |
|---|---|---|
| `gateway` | Única puerta HTTP. Valida la sesión y traduce HTTP a mensajes | ninguno |
| `auth` | Usuarios, contraseñas, roles y emisión de JWT | `auth` |
| `eventos` | Eventos, sectores y cupos disponibles | `eventos` |
| `reservas` | Reservas y coordinación de la saga de compra | `reservas` |
| `pagos` | Pago simulado | `pagos` |
| `entradas` | Emisión de entradas con QR firmado y validación en la puerta | `entradas` |
| `notificaciones` | Correos: las entradas compradas y los avisos de registro | `notificaciones` |
| `frontend` | App React con dos sistemas: clientes (`/`) e interno (`/interno`) | ninguno |
| `redis` | Contadores de intentos de login y registro del `gateway`. No guarda nada más ni publica puerto | ninguno |

Hay una sola instancia de PostgreSQL, pero cada servicio usa solo su esquema: ninguno lee las
tablas de otro. Si necesita un dato ajeno, lo pide por mensaje o guarda una copia al recibirlo.

## Roles

| Rol | Cómo se crea | Puede |
|---|---|---|
| `cliente` | Registro público, confirmado por correo | Comprar y ver sus entradas |
| `organizador` | Seed | Crear y publicar eventos, ver sus ventas y validar entradas |
| `validador` | Seed | Solo validar entradas en la puerta de los eventos que tiene asignados |

El gateway valida el JWT y agrega la identidad al mensaje. Los servicios confían en esa identidad
porque RabbitMQ no publica su puerto AMQP fuera de la red de Docker. Su panel web sí queda abierto
en `127.0.0.1` para revisar colas: quien tenga acceso a esa máquina y a sus credenciales podría publicar
mensajes con una identidad falsa, así que en producción habría que cerrarlo. Ningún servicio acepta un
`usuario_id` que venga del cuerpo de la petición.

## Formatos de mensaje

### Pedir-responder

Cola durable `rpc.<servicio>`. El cliente usa `reply_to` y `correlation_id`, y espera 5 segundos.

```json
{"accion": "crear", "identidad": {"usuario_id": "uuid", "rol": "cliente", "correo": "a@b.cl"}, "datos": {}}
```

`identidad` es `null` en las acciones públicas. Las respuestas son una de estas dos:

```json
{"ok": true, "datos": {}}
{"ok": false, "error": {"codigo": "conflicto", "mensaje": "Texto para el usuario"}}
```

| `codigo` | HTTP |
|---|---|
| `validacion` | 422 |
| `no_autorizado` | 401 |
| `prohibido` | 403 |
| `no_encontrado` | 404 |
| `conflicto` | 409 |
| Demasiados intentos de login o registro (`demasiados_intentos`, lo responde el gateway) | 429 |
| `no_disponible` | 503 |
| Sin respuesta en 5 s | 504 |

Un error inesperado responde `{"codigo": "interno"}` (HTTP 500) sin detalles: el detalle queda en
el log del servicio.

### Eventos

Exchange durable `entradas.eventos` de tipo `topic`. Cada servicio consume desde una cola quorum
`<servicio>.eventos`. Si un consumidor falla, espera (1, 2, 4... hasta 30 s) y republica el mensaje
con el encabezado `x-intentos`; al décimo intento lo pasa a la cola de fallidos. La cuenta es propia
porque `x-delivery-limit` no cuenta los `nack` con `requeue` en RabbitMQ 4.

```json
{"id": "uuid", "tipo": "reserva.confirmada", "ocurrido_en": "2026-11-04T12:00:00Z", "datos": {}}
```

Se publican con *publisher confirms* y como persistentes. La entrega es **al menos una vez**, así
que todo consumidor debe ser idempotente.

### Outbox

Ningún servicio publica un evento dentro de su transacción. Lo guarda en la tabla `eventos_pendientes`
de su esquema, en la **misma** transacción que el cambio de estado, y una tarea lo publica después:

- Cada 0,5 s toma hasta 50 filas en orden de `secuencia` con `FOR UPDATE SKIP LOCKED`, las publica con
  el id de la fila como id del evento y borra las publicadas. Con un lote completo sigue sin esperar.
- Si una falla, suma un intento y se pospone (1, 2, 4... hasta 60 s) sin frenar a las demás. No se
  abandona: queda en la tabla hasta que se publique.
- Si el servicio cae después de publicar y antes de borrar la fila, el evento sale de nuevo con el
  mismo id. Es la entrega al menos una vez de siempre.

### Eventos fallidos

Un evento que agota sus intentos va a la cola durable quorum `<servicio>.fallidos` con los encabezados
`x-intentos`, `x-fallido-en` y `x-error`. `x-error` lleva solo el nombre de la clase de la excepción,
porque su texto podría incluir datos personales. El original se confirma recién cuando esa publicación
está confirmada; si falla, vuelve a la cola de eventos.

```bash
docker compose exec reservas python -m mensajeria.fallidos listar reservas
docker compose exec reservas python -m mensajeria.fallidos reenviar reservas --id <id>   # o sin --id: todos
docker compose exec reservas python -m mensajeria.fallidos descartar reservas --id <id>  # o --todos
```

`listar` muestra id, tipo, intentos, error y fecha, nunca `datos`, y deja los mensajes en la cola.
`reenviar` los devuelve a `<servicio>.eventos` con la cuenta de intentos en cero: conviene hacerlo
después de corregir la causa. `descartar` los borra para siempre.

## Acciones

| Servicio | Acción | Quién | Datos | Devuelve |
|---|---|---|---|---|
| auth | `registrar` | público | `nombre, correo, password` | nada: responde igual si el correo existe o no |
| auth | `confirmar` | público | `token` | usuario |
| auth | `login` | público | `correo, password` | `token`, usuario |
| auth | `buscar_validador` | organizador (la pide `entradas`) | `correo` | usuario |
| eventos | `listar_publicados` | público | | eventos con sectores |
| eventos | `detalle` | público | `evento_id` | evento con sectores |
| eventos | `crear` | organizador | `nombre, descripcion, lugar, fecha, sectores[{nombre, precio_clp, capacidad}]` | evento en borrador |
| eventos | `publicar` | organizador dueño | `evento_id` | evento |
| eventos | `listar_mios` | organizador | | eventos con cupos vendidos |
| eventos | `apartar_cupos` | interno (`reservas`) | `reserva_id, sector_id, cantidad` | `evento_id, evento_nombre, sector_nombre, precio_clp` |
| reservas | `crear` | cliente | `sector_id, cantidad` (1 a 6) | reserva |
| reservas | `pagar` | cliente dueño | `reserva_id, resultado_simulado` (`aprobar` o `rechazar`) | reserva en `PAGANDO` |
| reservas | `detalle` | cliente dueño | `reserva_id` | reserva |
| reservas | `listar_mias` | cliente | | reservas |
| entradas | `listar_mias` | cliente | | entradas con QR |
| entradas | `validar` | organizador (solo sus eventos), validador (solo eventos asignados) | `codigo, evento_id` (opcional) | resultado y datos de la entrada |
| entradas | `asignar_validador` | organizador dueño | `evento_id, correo` | `id, nombre, correo` |
| entradas | `quitar_validador` | organizador que asignó | `evento_id, validador_id` | |
| entradas | `listar_validadores` | organizador que asignó | `evento_id` | validadores |
| entradas | `mis_puertas` | validador | | `evento_id, nombre, lugar, fecha, emitidas, ingresaron` |

### Rutas HTTP de la sesión

| Método y ruta | Acción |
|---|---|
| `POST /api/auth/registro` con `{nombre, correo, password}` (202) | `registrar` |
| `POST /api/auth/confirmar` con `{token}` (200) | `confirmar` |
| `POST /api/auth/login` con `{correo, password}` | `login` |

El registro responde siempre `{"mensaje": "Te enviamos un correo para continuar"}`, salvo 422 por datos
inválidos o 429 por demasiados intentos.

### Registro con confirmación

1. `registrar` guarda la solicitud con su contraseña ya cifrada y el hash de un token. La cuenta todavía
   no existe.
2. Si el correo es nuevo, publica `cuenta.por_confirmar` y `notificaciones` envía el enlace
   `{URL_PUBLICA}/confirmar#TOKEN`. Si ya tenía cuenta, publica `cuenta.repetida` y el correo lleva a
   `/ingresar`.
3. La web confirma solo al pulsar un botón, porque los antivirus de correo abren los enlaces solos.
4. `confirmar` crea el usuario con rol `cliente` y borra las solicitudes de ese correo. No inicia sesión.
   Si el enlace venció o ya se usó, responde `no_encontrado`.

El enlace vence en 24 horas y cada dirección recibe como máximo 3 correos por hora. Cada solicitud guarda
su propia contraseña: el enlace activa la que se escribió al pedirlo.

### Rutas HTTP de la puerta

| Método y ruta | Acción |
|---|---|
| `GET /api/interno/eventos/{id}/validadores` | `listar_validadores` |
| `POST /api/interno/eventos/{id}/validadores` con `{correo}` (201) | `asignar_validador` |
| `DELETE /api/interno/eventos/{id}/validadores/{validador_id}` (204) | `quitar_validador` |
| `GET /api/interno/puertas` | `mis_puertas` |
| `POST /api/entradas/validar` con `{codigo, evento_id?}` | `validar` |

## Saga de compra

`reservas` coordina. No hay transacción entre servicios: cada paso confirma lo suyo y, si algo falla
después, se deshace con un paso compensatorio (liberar el cupo).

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

### Estados de una reserva

```mermaid
stateDiagram-v2
    [*] --> CREADA
    CREADA --> PENDIENTE_PAGO: cupos apartados
    CREADA --> CANCELADA: sin cupos, sin respuesta o abandonada
    PENDIENTE_PAGO --> PAGANDO: pagar
    PENDIENTE_PAGO --> VENCIDA: pasan 10 minutos
    PAGANDO --> CONFIRMADA: pago.aprobado
    PAGANDO --> RECHAZADA: pago.rechazado
```

Las transiciones que reaccionan a un mensaje bloquean la fila con `SELECT ... FOR UPDATE`, comprueban
el estado esperado y recién ahí lo cambian. Si el estado ya es otro, otro proceso hizo la transición y el mensaje se ignora. Así se
resuelven los mensajes repetidos.

No sirve un `UPDATE ... WHERE estado = 'PAGANDO'`: en READ COMMITTED, si la versión visible de la fila
no cumple el `WHERE`, PostgreSQL no espera el bloqueo y afecta 0 filas, y el mensaje que llegara
mientras otra transacción tiene la fila sin confirmar se perdería.

La carrera entre pagar y vencer se resuelve con `vence_en`: `pagar` exige que el plazo siga vigente y
el vencimiento solo toma reservas con el plazo cumplido, saltando con `SKIP LOCKED` las filas ocupadas.

Una reserva en `PAGANDO` no vence, así que no puede llegar un pago aprobado sobre una reserva ya
liberada.

### Reparación

Si un mensaje termina en fallidos o el broker pierde datos, una reserva podría quedar detenida. Cada
30 segundos, `reservas` busca las que llevan más de 2 minutos en `PAGANDO`, en `CONFIRMADA` sin que haya
llegado `entradas.emitidas`, o canceladas sin que haya llegado `cupos.liberados`, y reenvía el paso.
Repetir es seguro: `pagos` conserva su resultado, `entradas` no emite dos veces, `notificaciones` no
reenvía el correo y `eventos` no libera dos veces.

### Eventos publicados

| Tipo | Publica | Consume | Datos |
|---|---|---|---|
| `cuenta.por_confirmar` | auth | notificaciones | `correo, token` |
| `cuenta.repetida` | auth | notificaciones | `correo` |
| `pago.solicitado` | reservas | pagos | `reserva_id, monto_clp, resultado_simulado` |
| `pago.aprobado` | pagos | reservas | `reserva_id, pago_id` |
| `pago.rechazado` | pagos | reservas | `reserva_id, pago_id` |
| `reserva.confirmada` | reservas | entradas | `reserva_id, cliente_id, cliente_correo, evento_id, evento_nombre, sector_nombre, cantidad, organizador_id` |
| `reserva.cancelada` | reservas | eventos | `reserva_id, sector_id, motivo` (`rechazada`, `vencida`, `error`, `reintento`) |
| `cupos.liberados` | eventos | reservas | `reserva_id` |
| `entradas.emitidas` | entradas | notificaciones, reservas | `reserva_id, cliente_correo, evento_nombre, sector_nombre, entradas[{id, codigo}]` |

## Reglas que no se pueden romper

**No sobrevender.** El descuento es atómico, en la misma transacción que registra el apartado:

```sql
UPDATE sectores SET disponibles = disponibles - :n WHERE id = :id AND disponibles >= :n;
```

Si no afecta filas, no hay cupos. Leer y luego escribir permitiría que dos compras vieran el mismo cupo.

**Liberar una sola vez.** La tabla `apartados` (`reserva_id` como clave primaria) hace idempotentes las
dos operaciones: apartar dos veces la misma reserva no descuenta de nuevo, y liberar solo suma si
`liberado` pasa de falso a verdadero. Si la cancelación llega antes que un `apartar_cupos` atrasado,
deja un apartado ya liberado y sin cantidad, y ese pedido se rechaza.

**Estado y evento en la misma transacción.** Cada transición guarda su evento en el *outbox* (ver
[Outbox](#outbox)): quedan los dos o ninguno. Nunca se publica directo desde un manejador.

**Códigos estables.** El id de una entrada se deriva de la reserva y su número, así que procesar de
nuevo la confirmación genera los mismos códigos y el QR que ya salió por correo sigue siendo válido.

**El precio lo pone el servidor.** `reservas` calcula el monto con el precio que devuelve `eventos`.
Los montos son enteros en pesos chilenos.

**Solo valida quien tiene la puerta asignada.** Un validador necesita una fila en `asignaciones` para el
evento de la entrada, y el permiso se comprueba dentro del mismo `UPDATE` que la marca. Sin permiso, o si
`evento_id` indica otro evento, responde `no_encontrado` y la entrada queda sin usar. El organizador
valida las de sus eventos sin asignarse. Para asignar, `entradas` pide el detalle del evento a `eventos`
y la cuenta a `auth` (2 s cada uno; si no responden, `no_disponible`). `buscar_validador` responde igual
para un correo inexistente y para el de un cliente.

La asignación copia el nombre y correo del validador y el nombre, lugar y fecha del evento, para que la
puerta funcione aunque `auth` o `eventos` estén caídos. Al actualizar una instalación existente, los
validadores parten sin eventos: hay que asignarlos.

**Una entrada entra una vez.** `UNIQUE (reserva_id, numero)` evita emitir dos veces. La validación es
`UPDATE entradas SET usada_en = now() WHERE id = :id AND usada_en IS NULL`. El código del QR lleva una
firma HMAC, así que un código inventado o alterado se rechaza sin ir a la base.

**Sin datos de tarjeta.** El pago es simulado y solo recibe `aprobar` o `rechazar`.

## Límite de intentos

El `gateway` cuenta por IP y por separado el login y el registro. La cuenta vive en Redis: la comparten
las instancias y no se pierde al reiniciar el `gateway`. Si Redis no responde, cada instancia sigue con un
límite en memoria.

| Límite | Valor | Dónde |
|---|---|---|
| Intentos de login | 5 por minuto por IP | `gateway`, Redis |
| Solicitudes de registro | 5 por minuto por IP | `gateway`, Redis |
| Correos de registro | 3 por hora por dirección | `auth`, PostgreSQL |
| Vigencia del enlace | 24 horas | `auth`, PostgreSQL |

## Decisiones del registro y los límites

- **Respuesta única en el registro:** no revela qué correos tienen cuenta. Lo que cambia es el correo que
  llega, y eso solo lo ve el dueño.
- **El usuario se crea al confirmar:** nadie ocupa un correo que no puede leer.
- **Token tras el `#`:** el navegador no lo envía al servidor, así que no queda en los logs. En la base se
  guarda solo su hash.
- **Correos sin el nombre:** lo escribe quien se registra y serviría para mandar texto ajeno en nombre de
  Taquilla.
- **Respaldo en memoria:** bloquear a todos dejaría el sitio sin login, y dejar pasar a todos permitiría
  probar contraseñas.

## Sesión

El gateway guarda el JWT en una cookie `httpOnly` con `SameSite=Strict`: JavaScript no puede leerla
(protege de XSS) y el navegador no la envía desde otros sitios (protege de CSRF). También acepta
`Authorization: Bearer` para clientes que no son navegadores. El token no viaja en el cuerpo de la
respuesta de login: esos clientes lo toman de la cabecera `Set-Cookie`. La web y la API comparten
origen porque nginx hace de proxy de `/api`.

## Límites conocidos

- **Tope de reservas por cliente, no de entradas por evento.** Cada cliente puede tener 3 reservas sin
  pagar, de hasta 6 entradas y 10 minutos de vigencia. Con varias cuentas se podría saltar.
- **El outbox agrega hasta medio segundo por paso** porque consulta la tabla a intervalos. El orden de
  publicación no está garantizado si un evento falla y se pospone, o si corren varias instancias.
- **Los fallidos se revisan a mano.** No hay alerta cuando llega uno: hay que correr `listar` o mirar
  la cola en el panel de RabbitMQ. La reparación recupera el pago, la emisión y la liberación de cupos;
  un `entradas.emitidas` fallido deja el correo sin enviar hasta que se reenvíe.
- **Se puede frenar el registro de otra persona.** Quien pida 3 registros con un correo ajeno impide que
  su dueño reciba otro enlace durante una hora.
- **El token de confirmación viaja en el evento.** Pasa por RabbitMQ y queda en `eventos_pendientes` hasta
  que se publica.
- **Pago simulado.** No hay pasarela real ni reembolsos.
- **Las cuentas de validador solo se crean por seed.** El organizador asigna cuentas que ya existen.
- **Las copias de la asignación no se actualizan.** Hoy un evento no se edita; si se pudiera, habría que
  propagar el cambio.
