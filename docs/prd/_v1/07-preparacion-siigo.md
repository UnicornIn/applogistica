# 07 — Preparación para Siigo

**El flujo objetivo está pendiente de validar con la contadora.** Todo lo que sigue es diseño de modelo de datos para que la integración sea posible después, no una decisión contable tomada.

---

## 1. Qué hay hoy

applogistica **menciona** Siigo pero no se integra: los números se escriben a mano.

```
src/modules/facturacion/Facturacion.jsx:52   "...esperan nota crédito en Siigo"
src/modules/devoluciones/DevolucionDetalle.jsx:64  "Número de la nota crédito en Siigo"
src/modules/devoluciones/constants.js:7      "Facturación emite la nota crédito en Siigo y registra su número"
```

Hoy se guarda `pedidos.factura = {numero, fecha}` (`Facturacion.jsx:31,42`) y `devoluciones.notaCredito = {numero, fecha}` (`DevolucionDetalle.jsx:60`). Nada más.

En `distribuidores` no hay absolutamente nada: `grep -ri siigo` da cero. El rol se llama "facturacion" pero solo cambia un estado.

**Punto de partida: cero.** Lo bueno es que no hay integración mal hecha que deshacer.

## 2. Dos ejes de estado

Hoy `pedidos.estado` mezcla logística y facturación: `facturado` es el último paso del flujo logístico (`src/lib/constants.js:6`). Eso impide representar "despachado y facturado pero sin pagar", que es justo el caso del flujo objetivo (factura a crédito).

**Se separan:**

```
estado      recibido → preparacion → despachado → entregado    (+ cancelado)
estadoPago  sin_facturar → facturado → parcial → pagado       (+ anulado)
```

`facturado` sale del eje logístico. Migración del valor actual: `estado: "facturado"` → `estado: "despachado"` + `estadoPago: "facturado"`.

> **P0 / M.** Cambia `FLOW`, `EST` y `flowIdx` (`src/lib/constants.js:4-7`) y los filtros de `src/modules/pedidos/Pedidos.jsx:11-17`. Hacerlo **antes** de Siigo, no después.

## 3. Modelo de datos

### 3.1 Clientes como terceros

| Campo | Para qué | ¿Existe? |
|---|---|---|
| `siigo_tercero_id` | Identificador en Siigo | ✖ |
| `tipo_documento` | NIT, CC, CE, pasaporte | ✖ |
| `nit` | Identificación | ✖ en antiguo, ✖ en applogistica |
| `digito_verificacion` | NIT colombiano | ✖ |
| `razon_social` | Si difiere del nombre comercial | ✖ |
| `pais` (ISO-2), `ciudad`, `direccion` | Obligatorios para la DIAN | parcial |
| `email_facturacion` | Puede diferir del de contacto | ✖ |
| `moneda` | COP o USD | ✖ (`04 §B2` lo agrega) |
| `responsabilidad_fiscal` | Código DIAN | ✖ |

```js
// clientes  — campos que se agregan
{ siigoTerceroId, tipoDocumento, digitoVerificacion,
  razonSocial, emailFacturacion, responsabilidadFiscal }

db.clientes.createIndex({ siigoTerceroId: 1 }, { unique: true, sparse: true });
db.clientes.createIndex({ nit: 1 },            { unique: true, sparse: true });
```

> **Bloqueante**: ningún cliente tiene NIT hoy. Es B3 de `06 §2`.

### 3.2 Productos

| Campo | Nota |
|---|---|
| `codigo_siigo` | Puede diferir del SKU |
| `iva_pct` | 19, 5 o 0. Hoy el IVA es del **cliente**, no del producto (`02 §4.2`) — hay que invertirlo |
| `unidad` | Unidad de medida DIAN |
| `peso_neto_g`, `peso_bruto_g` | Para guías y exportación |
| `partida_arancelaria` | Solo exportación |

### 3.3 Facturas

```js
// facturas
{ _id, pedidoId,
  siigoId,                               // id interno de Siigo
  numero, prefijo,                       // consecutivo DIAN
  cufe,                                  // clave única DIAN
  estadoDian: "pendiente",               // pendiente|aceptada|rechazada
  fecha, fechaVencimiento,               // a crédito
  moneda: "COP", trm: Decimal128,
  subtotal: Decimal128, impuestos: Decimal128, total: Decimal128,
  saldo: Decimal128,                     // baja con cada abono
  idempotencyKey,                        // alfanumérica, máx 32
  pdfUrl, xmlUrl, creadaEn, sincronizadaEn }

db.facturas.createIndex({ pedidoId: 1 },       { unique: true });
db.facturas.createIndex({ idempotencyKey: 1 }, { unique: true });
db.facturas.createIndex({ siigoId: 1 },        { unique: true, sparse: true });
```

**La clave de idempotencia** es lo que impide facturar dos veces el mismo pedido ante un reintento. Alfanumérica, máximo 32: `hex(sha1(pedido_id))[:32]` cumple y es determinista — el mismo pedido genera siempre la misma clave.

### 3.4 Abonos

```js
// abonos
{ _id, facturaId,
  monto: Decimal128, moneda: "USD", trm: Decimal128,
  montoCop: Decimal128,                  // monto × trm, para conciliar
  fechaPago, metodo,
  comprobanteUrl, comprobanteSubidoPor,  // imagen que sube el cliente
  estado: "pendiente",                   // pendiente|confirmado|rechazado
  confirmadoPor, confirmadoEn, motivoRechazo,
  siigoReciboId, idempotencyKey, creadoEn }

db.abonos.createIndex({ idempotencyKey: 1 }, { unique: true });
db.abonos.createIndex({ facturaId: 1, estado: 1 });
```

El descuento de `factura.saldo` va **en la misma transacción** que confirma el abono: nunca en dos escrituras sueltas.

`factura.saldo` baja **solo con abonos confirmados**. Saldo cero → `estadoPago = "pagado"`.

El cliente sube el comprobante; tesorería confirma. Dos personas distintas, igual que el flujo de devoluciones que ya existe (`src/modules/devoluciones/constants.js:3-8`).

> **Requiere almacenamiento de archivos**, que hoy no existe en ninguna de las dos plataformas. **P1 / M.**

### 3.5 Cola de sincronización

```js
// siigoCola
{ _id, tipo,                             // factura|nota_credito|recibo|tercero|producto
  entidadId, operacion, payload,
  estado: "pendiente",                   // pendiente|enviando|ok|error|descartado
  intentos: 0, maxIntentos: 5,
  proximoIntento, ultimoError, codigoHttp, respuesta,
  idempotencyKey, creadoEn, actualizadoEn }

// siigoLog
{ _id, colaId, intento, request, response, codigoHttp, duracionMs, fecha }

db.siigoCola.createIndex({ estado: 1, proximoIntento: 1 });
db.siigoCola.createIndex({ tipo: 1, entidadId: 1 });
```

- **Patrón outbox**: el documento de la cola se inserta **en la misma transacción** que el hecho de negocio. Si la factura se crea, la sincronización está encolada; no hay forma de que una ocurra sin la otra. Es una de las razones por las que las transacciones de Atlas (`03 §2.1`) importan más allá del stock.
- Reintento con espera creciente: 1 min, 5, 25, 2 h, 10 h. Agotados los intentos → `error` y aviso a tesorería.
- `siigo_log` guarda cada intento: sin eso, depurar contra una API ajena es a ciegas.

### 3.6 Registro de correos

```js
// correos
{ _id, tipo, destinatario, asunto,
  entidadTipo, entidadId,
  estado: "pendiente",                   // pendiente|enviado|rebotado|fallido
  proveedorId, error, creadoEn, enviadoEn }
```

La plataforma antigua manda correos SMTP sin registrar nada (`distribuidores/Backend/app/orders/routes.py:27-38`): si uno no llega, no hay forma de saberlo. applogistica solo guarda el destinatario en configuración (`correoFacturacion`).

### 3.7 Notas crédito

La devolución ya llega hasta el número de nota crédito (`src/modules/devoluciones/DevolucionDetalle.jsx:60`). Se extiende igual que las facturas: `siigo_id`, `estado_dian`, `idempotency_key`, y se encola al cerrar la devolución.

## 4. Flujo objetivo

**Pendiente de validar con la contadora.** Tal como se describió:

```
1. Pedido armado        → factura electrónica a crédito en Siigo
                          estado_pago = facturado; saldo = total
2. El cliente abona     → sube comprobante; estado = pendiente
3. Tesorería confirma   → recibo de caja en Siigo; saldo -= monto
                          saldo > 0 → parcial;  saldo = 0 → pagado
4. Saldo cero           → cierre
```

Preguntas que **solo la contadora** puede responder (van en `08`):

- ¿Se factura al **montar** el pedido o al **despachar**? Facturar antes de despachar crea una cuenta por cobrar sobre mercancía que aún no sale.
- ¿Qué pasa si el pedido se cancela ya facturado? ¿Nota crédito total?
- ¿Y si bodega despacha **menos** de lo pedido? Hoy eso ocurre (`distribuidores` guarda `cantidad_solicitada` aparte de `cantidad`). ¿Se factura lo despachado, o se emite nota crédito por la diferencia?
- Exportación en USD: ¿qué TRM manda, la del día de la factura o la del abono?
- ¿Resolución de facturación y numeración propias, o las de Siigo?

## 5. Fuente de verdad del inventario

**Decisión explícita: la plataforma, no Siigo.**

Razón: applogistica ya lleva el inventario a nivel de **lote y bodega** (`01 §5.1`), con liberación de calidad (`src/modules/produccion/Calidad.jsx:16`) y trazabilidad por movimiento. Siigo no conoce ni lotes ni bodegas con ese detalle.

Consecuencia operativa, que hay que acordar con la contadora:

- Los productos se crean en Siigo **sin manejo de inventario**, o se concilian periódicamente sin descontar.
- El descuento de stock ocurre **una sola vez**, en el movimiento `despacho_pedido` de la plataforma.
- La factura de Siigo es un documento **contable**, no un movimiento de inventario.
- Un informe mensual compara unidades facturadas contra unidades despachadas. Diferencia ≠ 0 → algo se facturó sin despachar o al revés.

Si la contadora exige que Siigo lleve el inventario, hay **doble descuento** y habría que apagar el de la plataforma — lo que haría inútiles los lotes y la liberación de calidad. **Es una decisión de fondo, no un detalle de configuración.**

## 6. Orden sugerido

| Fase | Contenido | Prioridad |
|---|---|---|
| S0 | Separar los dos ejes de estado (`§2`) | **P0** — antes que todo lo demás |
| S1 | Campos fiscales en clientes y productos; carga de NIT | P1 / M |
| S2 | Tablas de facturas, abonos, cola y log (sin llamar a la API) | P1 / M |
| S3 | Facturación manual: número y PDF a mano, saldo controlado por el sistema | P1 / S |
| S4 | Cola + API REST de Siigo para facturas | P1 / L |
| S5 | Recibos de caja y comprobantes | P2 / M |
| S6 | Notas crédito automáticas | P2 / M |
| S7 | Conciliación de inventario y de cartera | P2 / M |

S3 da valor inmediato sin depender de la API: el sistema ya controla saldos y cartera aunque la factura se emita a mano en Siigo.
