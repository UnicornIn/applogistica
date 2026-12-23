# 07 — Siigo friendly: modelo de datos

**Alcance de este documento**: solo el **modelo de datos**. Campos fiscales, colecciones de facturas, abonos y cola de sincronización, creadas y escribibles **sin llamar a la API de Siigo**.

Las automatizaciones —facturar, emitir recibos, notas crédito automáticas, regla del 50%, recordatorios por correo, borrador de exportación— están **aparcadas hasta que exista el frontend del panel** y viven en `10-apendice-siigo-despues-del-panel.md`.

**El flujo contable sigue pendiente de validar con la contadora.** Nada de aquí es una decisión contable tomada.

---

## 1. Qué hay hoy

applogistica **menciona** Siigo pero no se integra: los números se escriben a mano.

```
src/modules/facturacion/Facturacion.jsx:52        "...esperan nota crédito en Siigo"
src/modules/devoluciones/DevolucionDetalle.jsx:64 "Número de la nota crédito en Siigo"
src/modules/devoluciones/constants.js:7           "Facturación emite la nota crédito en Siigo"
```

Guarda `pedidos.factura = {numero, fecha}` (`Facturacion.jsx:31,42`) y `devoluciones.notaCredito = {numero, fecha}` (`DevolucionDetalle.jsx:60`). Nada más.

En `distribuidores` no hay nada: `grep -ri siigo` da cero, y la colección `pedidos` **no tiene ningún campo de factura ni de saldo** (`09` D3b). El rol "facturacion" solo cambia un estado.

**Punto de partida: cero.** Lo bueno es que no hay integración mal hecha que deshacer.

## 2. Dos ejes de estado

`pedidos.estado` mezclaba logística y facturación: `facturado` era el último paso del flujo (`src/lib/constants.js:6`). Eso impide representar "despachado y facturado pero sin pagar", que es el caso del flujo a crédito.

Los enums canónicos están en **`03 §3`** y son los únicos válidos:

```
estado      recibido | preparacion | despachado | entregado | cancelado
estadoPago  sin_facturar | facturado | parcial | pagado | anulado | legado
```

Migración del valor actual: `estado: "facturado"` → `estado: "entregado"` + `estadoPago: "legado"` (`05 §3.1`).

> **P0.** Cambia `FLOW`, `EST` y `flowIdx` (`src/lib/constants.js:4-7`) y los filtros de `src/modules/pedidos/Pedidos.jsx:11-17`. Hacerlo **antes** de cualquier trabajo de facturación.

## 3. Modelo de datos

### 3.1 Clientes como terceros

| Campo | Para qué | ¿Existe hoy? |
|---|---|---|
| `siigoTerceroId` | Identificador en Siigo | ✖ |
| `tipoDocumento` | NIT, CC, CE, pasaporte | ✖ |
| `nit` | Identificación | ✖ en ambas plataformas |
| `digitoVerificacion` | NIT colombiano | ✖ |
| `razonSocial` | Si difiere del nombre comercial | ✖ |
| `pais` (ISO-2), `ciudad`, `direccion` | Obligatorios para la DIAN | parcial |
| `emailFacturacion` | Puede diferir del de contacto | ✖ |
| `moneda`, `aplicaIva`, `regimenIva` | Exportación y exentos | ✖ (`03 §4.1`) |
| `responsabilidadFiscal` | Código DIAN | ✖ |

```js
db.clientes.createIndex({ nit: 1 },
  { unique: true, partialFilterExpression: { nit: { $type: "string" } } });
db.clientes.createIndex({ siigoTerceroId: 1 },
  { unique: true, partialFilterExpression: { siigoTerceroId: { $type: "string" } } });
```

> Índices **parciales**, no `sparse` + `unique`: con `sparse`, un `null` explícito sí entra al índice y el segundo documento falla (`03 §2.1e`).

> **Bloqueante**: ningún cliente tiene NIT hoy. Es B3 de `06 §2`.

### 3.2 Productos

`codigoSiigo`, `ivaPct`, `unidad`, `pesoNetoG`, `pesoBrutoG`, `partidaArancelaria` (solo exportación). Ya en `03 §4.1`.

El IVA es atributo del **producto**, no del cliente; `clientes.aplicaIva` decide si se cobra (`05 §1.1`).

### 3.3 Facturas

```js
{ _id, pedidoId,
  intento: 1,                            // 1ª factura, 2ª tras nota crédito, …
  siigoId, numero, prefijo, cufe,
  estado: "borrador",                    // borrador|vigente|anulada
  estadoDian: "pendiente",               // pendiente|aceptada|rechazada
  fecha, fechaVencimiento,
  moneda: "COP", trm: Decimal128,
  subtotal: Decimal128, impuestos: Decimal128, total: Decimal128,
  saldo: Decimal128,
  idempotencyKey,                        // alfanumérica, máx 32
  pdfUrl, xmlUrl, creadaEn, sincronizadaEn }
```

> **Corrige una falla del diseño v1.** Tenía índice único sobre `pedidoId` y una clave de idempotencia derivada **solo** del pedido. Eso impide **volver a facturar tras una nota crédito** y impide **facturar parcialmente**: el segundo intento chocaría contra el índice y reusaría la clave, que Siigo rechazaría como duplicado.

```js
// solo UNA factura no anulada por pedido; las anuladas conviven
db.facturas.createIndex({ pedidoId: 1 },
  { unique: true, partialFilterExpression: { estado: { $in: ["borrador", "vigente"] } } });

db.facturas.createIndex({ idempotencyKey: 1 },
  { unique: true, partialFilterExpression: { idempotencyKey: { $type: "string" } } });

db.facturas.createIndex({ siigoId: 1 },
  { unique: true, partialFilterExpression: { siigoId: { $type: "string" } } });
```

**La clave de idempotencia incluye el intento**, para que refacturar genere una clave nueva y determinista:

```
idempotencyKey = sha1(pedidoId + ":" + intento).hex[:32]      // alfanumérica, 32
```

Determinista: un reintento por caída de red reusa la misma clave y Siigo no duplica. Distinta por intento: refacturar tras anular sí crea una factura nueva.

**Facturación parcial**: varias facturas con `estado: "vigente"` sobre un mismo pedido chocarían contra el índice parcial. Si se necesita, se amplía el filtro para permitirlo y se controla que la suma facturada no supere el total del pedido. **PENDIENTE**: hace falta que la contadora confirme si se factura parcialmente (`§5`, pregunta 2).

### 3.4 Abonos

```js
{ _id, facturaId,
  monto: Decimal128, moneda: "USD", trm: Decimal128,
  montoCop: Decimal128,
  fechaPago, metodo,
  comprobanteUrl, comprobanteSubidoPor,
  estado: "pendiente",                   // pendiente|confirmado|rechazado
  confirmadoPor, confirmadoEn, motivoRechazo,
  siigoReciboId, idempotencyKey, creadoEn }

db.abonos.createIndex({ idempotencyKey: 1 },
  { unique: true, partialFilterExpression: { idempotencyKey: { $type: "string" } } });
db.abonos.createIndex({ facturaId: 1, estado: 1 });
```

`facturas.saldo` baja **solo con abonos confirmados**, y el descuento va **en la misma transacción** que confirma el abono. Saldo cero → `estadoPago = "pagado"`; saldo parcial → `"parcial"`.

El cliente sube el comprobante; tesorería confirma. Dos personas distintas, igual que el flujo de devoluciones.

> **Requiere almacenamiento de archivos**, que hoy no existe. Es la decisión **N8** de `08 §C2`.

### 3.5 Cola de sincronización

Se crea **ahora**, vacía y sin trabajador que la consuma. La escriben los endpoints; nadie la procesa hasta la fase de `10`.

```js
// siigoCola
{ _id, tipo,                             // factura|nota_credito|recibo|tercero|producto
  entidadId, operacion, payload,
  estado: "pendiente",                   // pendiente|enviando|ok|error|descartado
  intentos: 0, maxIntentos: 5,
  proximoIntento, ultimoError, codigoHttp, respuesta,
  idempotencyKey, creadoEn, actualizadoEn }

// siigoLog — un documento por intento
{ _id, colaId, intento, request, response, codigoHttp, duracionMs, fecha }

db.siigoCola.createIndex({ estado: 1, proximoIntento: 1 });
db.siigoCola.createIndex({ tipo: 1, entidadId: 1 });
```

**Patrón outbox**: el documento de la cola se inserta **en la misma transacción** que el hecho de negocio. Si la factura se crea, la sincronización queda encolada; no hay forma de que una ocurra sin la otra. Es otra razón por la que las transacciones de Atlas importan más allá del stock.

### 3.6 Registro de correos

```js
{ _id, tipo, destinatario, asunto, entidadTipo, entidadId,
  estado: "pendiente",                   // pendiente|enviado|rebotado|fallido
  proveedorId, error, creadoEn, enviadoEn }
```

La plataforma antigua manda correos SMTP sin registrar nada (`distribuidores/Backend/app/orders/routes.py:27-38`): si uno no llega, no hay forma de saberlo. Proveedor: decisión **N9** de `08 §C2`.

### 3.7 Notas crédito

La devolución ya llega hasta el número de nota crédito (`src/modules/devoluciones/DevolucionDetalle.jsx:60`). Se extiende igual que las facturas: `siigoId`, `estadoDian`, `idempotencyKey` con intento, y se encola al cerrar la devolución.

Una nota crédito total sobre una factura la pasa a `estado: "anulada"`, lo que **libera el índice parcial** y permite refacturar.

## 4. Qué entra ahora y qué no

| Fase | Contenido | ¿Ahora? |
|---|---|---|
| S1 | Campos fiscales en clientes y productos; carga de NIT | **Sí** |
| S2 | Colecciones `facturas`, `abonos`, `siigoCola`, `siigoLog`, `correos`; endpoints de escritura; saldos controlados por el sistema | **Sí** |
| S3+ | Trabajador de la cola, API REST de Siigo, recibos, notas crédito automáticas, correos, borrador de exportación | **No** → `10` |

Con S1+S2 el sistema ya controla cartera y saldos aunque la factura se emita a mano en Siigo y su número se escriba en la pantalla. Eso da valor sin depender de la API.

## 5. DECISIÓN PENDIENTE N7 — fuente de verdad del inventario

> **Corrige el PRD v1**, que lo declaraba "decisión explícita: la plataforma" en este documento mientras `08` lo dejaba abierto como riesgo y pregunta. Era una contradicción interna. **No está decidido.**

Dato nuevo aportado por Juan: **hoy la contadora usa el inventario de Siigo, y la remisión es la que mueve el stock.**

| Opción | Consecuencia |
|---|---|
| **A** La plataforma es la fuente de verdad. Los productos se crean en Siigo **sin** manejo de inventario | Se conservan lotes, bodegas y liberación de calidad. La contadora cambia su forma de trabajar. Requiere conciliación mensual de unidades facturadas contra despachadas |
| **B** Siigo es la fuente de verdad | Lotes y liberación de calidad pierden sentido: Siigo no los conoce. Habría que apagar el descuento de la plataforma, que es el núcleo de applogistica |
| **C** Ambos, con conciliación | **Doble descuento garantizado** si no se separa qué documento mueve qué. Es la opción que hay que evitar |

**Mi recomendación: A**, porque applogistica ya lleva el inventario a nivel de lote y bodega (`01 §5.1`) con liberación de calidad (`src/modules/produccion/Calidad.jsx:16`), y eso es precisamente lo que Siigo no puede representar. Pero es una decisión de proceso contable, no técnica.

*Decide: la contadora, con Operaciones.* **Hasta que se decida, no se escribe ningún código que descuente inventario en Siigo.**

## 6. Preguntas para la contadora

Van también en `08`. Solo ella puede responderlas:

1. ¿Se factura al **montar** el pedido o al **despachar**? Facturar antes de despachar crea una cuenta por cobrar sobre mercancía que no ha salido.
2. ¿Se factura **parcialmente**? Define el índice de `§3.3`.
3. ¿Qué pasa si bodega despacha **menos** de lo pedido? Hoy ya ocurre: `distribuidores` guarda `cantidad_solicitada` aparte de `cantidad`. ¿Se factura lo despachado, o nota crédito por la diferencia?
4. ¿Y si el pedido se cancela ya facturado? ¿Nota crédito total?
5. Exportación en USD: ¿qué TRM manda, la del día de la factura o la del abono?
6. ¿Resolución de facturación y numeración propias, o las de Siigo?
7. **N7**: ¿la plataforma o Siigo lleva el inventario?
