# Iteraciones

## 01-01-2027: outbox y mensajes fallidos

**Qué se hizo**
- Los eventos se guardan en la misma transacción que el cambio de estado y una tarea los publica después.
- Lo que agota sus reintentos pasa a `<servicio>.fallidos` y se revisa con `python -m mensajeria.fallidos`.

**Verificación**
- 153 tests de Python, migraciones sin diferencias con los modelos y los 6 recorridos e2e.
- Con RabbitMQ detenido 15 segundos en medio de un pago, la compra se confirmó 8 segundos después de que volvió.

**Decisiones**
- El nombre de la excepción se guarda en el mensaje fallido, pero no su texto, que podría llevar datos personales.
- La tabla se consulta cada medio segundo en vez de usar `LISTEN/NOTIFY`: es más simple y el retraso no se nota en una compra.

**Límite conocido**
- Si RabbitMQ no responde, el despachador retiene las filas del lote mientras lo intenta, hasta 10 segundos por cada una.

## 01-01-2027: validadores por evento

**Qué se hizo**
- El organizador asigna y quita validadores en cada evento, y un validador solo valida entradas de los eventos asignados.
- Eventos, puerta y resultado de la validación toman forma de boleto con talón.

**Verificación**
- 175 tests de Python, 42 del frontend, migraciones sin diferencias con los modelos y los 6 recorridos e2e.
- Capturas revisadas en escritorio y a 375 px, en tema oscuro y claro.

**Decisiones**
- El permiso va dentro del `UPDATE` que marca la entrada: quitarlo vale al instante.
- La asignación copia nombre, lugar y fecha del evento para que la puerta no dependa de otros servicios.
- Al actualizar una instalación existente hay que asignar a los validadores: parten sin eventos.

**Límite conocido**
- Las cuentas de validador solo se crean por seed.

## 01-01-2027: registro con confirmación y límites en Redis

**Qué se hizo**
- El registro responde igual exista o no la cuenta. El usuario se crea al confirmar desde un enlace que llega por correo.
- Los límites de intentos de login y registro se guardan en Redis, con respaldo en memoria.

**Verificación**
- 44 tests del frontend, build y los 8 recorridos e2e.
- Al reiniciar el gateway la cuenta de intentos se mantiene. Con Redis detenido el login sigue funcionando y limitando.
- Capturas revisadas en escritorio, y "Revisa tu correo" también a 375 px.

**Decisiones**
- La web confirma al pulsar un botón, porque los antivirus de correo abren los enlaces solos.
- El token va tras el `#` del enlace para que no quede en los logs.
- Sin Redis se limita en memoria: ni se bloquea a todos ni se deja pasar a todos.

**Límite conocido**
- Quien pida 3 registros con un correo ajeno impide que su dueño reciba otro enlace durante una hora.
- El token viaja en el evento por RabbitMQ y queda en `eventos_pendientes` hasta que se publica.

## 01-01-2027: cámara en la puerta

**Qué se hizo**
- La puerta lee el QR con la cámara del teléfono. El lector y el campo de código siguen igual.
- La cámara se enciende solo al pulsar el botón. Se apaga con el botón, al cambiar de evento o de pantalla y al ocultar la pestaña.

**Verificación**
- 52 tests del frontend, chequeo de tipos y build. jsQR queda en un archivo aparte.
- Recorrido en Edge con una cámara simulada: un QR sostenido 5 segundos hace una sola petición.
- Permiso denegado, sin cámara, cámara ocupada y contexto no seguro muestran su mensaje, y el campo manual funciona.
- Capturas a 375x812 y en escritorio, en tema oscuro y claro.

**Decisiones**
- Un código se acepta de nuevo solo si dejó de verse 2 segundos.
- Si falla la red o el servidor, el mismo código se reintenta tras 2 segundos.
- La cámara no devuelve el foco al campo, para que el teléfono no abra el teclado.

**Límite conocido**
- Fuera de `localhost` la cámara exige HTTPS.
- Falta probarla en un teléfono real.

## 01-01-2027: eventos de ejemplo

**Qué se hizo**
- `docker compose --profile demo up` deja seis eventos a la venta, asignados al validador de demo.

**Verificación**
- 7 tests de la carga y los 8 recorridos e2e con los eventos cargados.
- Cargar dos veces seguidas no duplica eventos.

**Decisiones**
- La carga entra por la API con la cuenta del organizador: pasa por las mismas reglas que la web y no toca la base de ningún servicio.
- Va en un perfil aparte para no publicar eventos falsos sin querer. Además, `docker compose up --wait` puede fallar si un contenedor termina, aunque termine bien.
- Publicar es el último paso: un borrador indica una carga a medias, y la siguiente la retoma.

**Límite conocido**
- Reconoce los eventos por su nombre: si el organizador de demo crea uno vigente que se llame igual, no se carga el de ejemplo.

## 01-01-2027: volver al evento tras confirmar la cuenta

**Qué se hizo**
- Quien se registra a mitad de una compra vuelve a su evento después de confirmar e ingresar.

**Decisiones**
- El destino se guarda en el navegador y no en el enlace del correo, para no pasar la ruta por cuatro servicios.
- Se borra al usarlo, y se valida que sea una ruta interna.

**Límite conocido**
- Si el enlace se abre en otro equipo o navegador, se vuelve a la portada.
