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
