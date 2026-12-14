# 10 — Apéndice: automatizaciones de Siigo, después del panel

**Esto no es parte del PRD en curso.** Queda aparcado hasta que exista el frontend del panel de administración.

Lo que **sí** entra ahora está en `07`: campos fiscales, colecciones `facturas`, `abonos`, `siigoCola`, `siigoLog` y `correos`, creadas y escribibles, **sin llamar a la API**.

El objetivo de este documento es que lo aparcado no se pierda, y sobre todo que **las restricciones de la API no se vuelvan a descubrir tarde**.

---

## 1. Restricciones de la API de Siigo

Aportadas por Juan. **Condicionan el modelo de datos**, por eso se escriben ahora aunque la integración venga después.

| # | Restricción | Qué implica en el diseño |
|---|---|---|
| **1** | **Un solo vencimiento por factura** | No se puede modelar un plan de cuotas dentro de una factura. Si hay que financiar en cuotas, son **varias facturas**. Afecta al índice parcial de `07 §3.3`, que hoy permite una sola factura vigente por pedido |
| **2** | **La fecha de una factura electrónica no puede ser anterior a hoy** | No se pueden cargar facturas retroactivas. Confirma que los pedidos migrados **no** deben facturarse en Siigo: por eso nacen con `estadoPago: "legado"` (`05 §3.1`) |
| **3** | **Un abono no puede superar el saldo de la cuota** | El sistema valida antes de encolar: `monto <= factura.saldo`. Con la restricción 1, saldo de factura = saldo de cuota |
| **4** | **100 peticiones por minuto** | El trabajador de la cola necesita limitador propio. Con 349 pedidos históricos y un volumen diario bajo no aprieta, pero una recarga masiva sí: hay que espaciarla |
| **5** | **Clave de idempotencia alfanumérica, máximo 32** | Ya recogido: `sha1(pedidoId + ":" + intento).hex[:32]` (`07 §3.3`). Hexadecimal es alfanumérico y mide exactamente 32 |

> La restricción 2 es la que más cambia el plan: **cierra la puerta a facturar el histórico**. Cualquier conciliación de cartera anterior al corte se hace por fuera.

## 2. Lo aparcado

### F1 — Trabajador de la cola de sincronización
Consume `siigoCola`, llama a la API, registra cada intento en `siigoLog`. Espera creciente: 1 min, 5, 25, 2 h, 10 h. Agotados los intentos, `estado: "error"` y aviso a tesorería. Limitador a 100 peticiones por minuto (restricción 4).

### F2 — Facturación automática
Al despachar (o al montar, según la pregunta 1 a la contadora), crea la factura en Siigo desde el pedido. Requiere que el cliente tenga `siigoTerceroId` y que los productos tengan `codigoSiigo`; si falta, la factura queda en `borrador` y se avisa.

### F3 — Recibos de caja
El distribuidor sube el comprobante; tesorería confirma; se crea el recibo en Siigo y baja el saldo. Necesita el almacenamiento de archivos de la decisión N8.

### F4 — Notas crédito automáticas
Al cerrar una devolución, emite la nota crédito y la liga a la factura. Una nota total pasa la factura a `anulada`, lo que libera el índice parcial y permite refacturar (`07 §3.3`).

### F5 — Regla del 50 %
*Aportada como requisito, sin detalle.*
**PENDIENTE**: falta definir sobre qué se calcula (¿anticipo del 50 % para despachar? ¿cupo de crédito?), en qué momento se evalúa y qué pasa si no se cumple. No se diseña sin eso.

### F6 — Recordatorios por correo
Avisos de factura próxima a vencer y de factura vencida, apoyados en `correos` (`07 §3.6`) y en los webhooks del proveedor (decisión N9).

### F7 — Borrador de factura de exportación
Para los clientes en USD. Requiere `partidaArancelaria`, `pesoNetoG`, `pesoBrutoG` y la TRM de la pregunta 5 a la contadora.

### F8 — Conciliación
Mensual: unidades facturadas contra unidades despachadas, y cartera del sistema contra cartera de Siigo. **Solo tiene sentido una vez resuelta la decisión N7** (fuente de verdad del inventario): si la respuesta fuera Siigo, este informe cambia de propósito.

## 3. Qué debe existir antes de empezar

| Prerrequisito | Dónde |
|---|---|
| Panel de administración funcionando | Fase 4 de `03 §8` |
| Decisión **N7** — fuente de verdad del inventario | `07 §5` |
| Decisión **N8** — almacenamiento de comprobantes | `08 §C2` |
| Decisión **N9** — proveedor de correo | `08 §C2` |
| Las 7 preguntas a la contadora respondidas | `07 §6` |
| NIT y datos fiscales de los clientes cargados | `06 §2` B3 |
| `codigoSiigo`, `ivaPct`, pesos y unidad por producto | `06 §3` paso 1 |
| Definición de la regla del 50 % | F5 |

## 4. Orden sugerido, cuando llegue el momento

| | Contenido |
|---|---|
| 1 | F1 trabajador de la cola, contra el entorno de pruebas de Siigo |
| 2 | Sincronización de terceros y productos (sin facturas): valida credenciales y mapeos con bajo riesgo |
| 3 | F2 facturación |
| 4 | F3 recibos de caja |
| 5 | F4 notas crédito |
| 6 | F6 recordatorios · F7 exportación · F8 conciliación |
| — | F5 regla del 50 %, cuando esté definida |

Empezar por terceros y productos no es un rodeo: es la forma de descubrir los problemas de credenciales, formatos y códigos **antes** de tocar documentos con valor fiscal.
