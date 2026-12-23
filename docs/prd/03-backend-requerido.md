# 03 — Backend requerido

---

## 1. ¿Ya existe un backend en applogistica?

**No.** No hay carpeta de servidor, ni dependencias de servidor en `package.json` (solo `react`, `react-dom`, `papaparse`), ni cliente HTTP, ni variables de entorno de API.

Lo único que cumple ese papel es `src/services/db.js`, 19 líneas sobre `localStorage`, declarado explícitamente como sustituto (`src/services/db.js:1`). `src/services/auth.js:1` dice lo mismo de la autenticación.

**Se construye desde cero.** El contrato a satisfacer está en `01 §1`.

## 2. Motor: MongoDB Atlas

Verificado contra el clúster de producción el 2026-10-21: **replica set de 3 miembros, MongoDB 8.0.34, transacciones probadas**.

Se usa el mismo motor que ya opera el equipo. Los datos de applogistica son genuinamente documentales (`fechas{}`, `items[]`, `bom[]`), las transacciones multi-documento están disponibles sin trabajo adicional, y la migración cuesta lo mismo contra cualquier motor porque el modelo nuevo no se parece al viejo: cada documento se reescribe igual.

> **Base separada.** El backend nuevo usa su propia base dentro del clúster (`rizos_ops`), **no** `DatabaseInvetary`. Ver `08 §C4` para el aislamiento y sus mitigaciones.

### 2.1 Requisitos no negociables

Mongo no frena por sí solo las fallas de `distribuidores` (`02 §5`). **Estos cinco puntos son obligatorios:**

**a) Validadores JSON Schema en todas las colecciones**, `validationLevel: "strict"`, `validationAction: "error"`. Cierra `02 §5.5` (`estado` con tres grafías, `stock` a veces string y a veces int).

**b) `Decimal128` en todo monto. Nunca `double`.** Es la falla `02 §5.2`. Reglas de redondeo en `04 §B3`.

**c) Transacciones explícitas** donde hay dinero o stock: crear pedido, despachar, recibir traslado, liberar lote, confirmar abono.

**d) Integridad referencial en la aplicación.** Toda escritura que referencia otra colección verifica que exista, dentro de la transacción. Un trabajo nocturno busca huérfanos y avisa.

**e) Índices parciales, nunca `sparse` + `unique`.**

> ⚠️ En MongoDB, un índice `sparse` **sí indexa los documentos cuyo campo está presente con valor `null`**; solo omite los que no tienen el campo. Con `unique`, el segundo documento con `null` explícito falla con error de clave duplicada. Como los procesos de migración y los formularios escriben `null` con frecuencia, hay que usar índices parciales:

```js
db.clientes.createIndex({ nit: 1 },
  { unique: true, partialFilterExpression: { nit: { $type: "string" } } });
db.clientes.createIndex({ siigoTerceroId: 1 },
  { unique: true, partialFilterExpression: { siigoTerceroId: { $type: "string" } } });
db.usuarios.createIndex({ email: 1 }, { unique: true });          // siempre presente
db.movimientos.createIndex({ idempotencyKey: 1 },
  { unique: true, partialFilterExpression: { idempotencyKey: { $type: "string" } } });
```

El mismo patrón aplica a `facturas.siigoId`, `facturas.idempotencyKey`, `abonos.idempotencyKey` y `productos.codigoSiigo`.

### 2.2 Lo que cuesta disciplina

| Lo que un motor relacional daba gratis | Cómo se cubre acá |
|---|---|
| Llaves foráneas | Verificación en aplicación + auditoría nocturna de huérfanos |
| Restricción contra vigencias solapadas | Índice único + validación en transacción (`04 §B2`) |
| Revocar actualización para append-only | Rol de Atlas sin `update`/`delete` sobre `movimientos` |
| Decimal exacto por omisión | `Decimal128` exigido por validador |

## 3. Enums canónicos

**Estos valores son los únicos válidos en todo el PRD.** Cualquier otro documento que difiera está equivocado.

```js
// pedidos.estado — eje logístico
"recibido" | "preparacion" | "despachado" | "entregado" | "cancelado"

// pedidos.estadoPago — eje de facturación y cobro
"sin_facturar" | "facturado" | "parcial" | "pagado" | "anulado" | "legado"

// traslados.estado
"pendiente" | "en_transito" | "recibido" | "cancelado"

// devoluciones.estado
"solicitada" | "aprobada" | "recibida" | "cerrada" | "rechazada"

// producciones.estado
"planeada" | "en_proceso" | "por_liberar" | "liberada" | "rechazada" | "cancelada"

// movimientos.tipo
"carga_inicial" | "ajuste_manual" | "ajuste_conteo" | "despacho_pedido" |
"traslado_salida" | "traslado_entrada" | "devolucion" | "produccion_entrada" |
"consumo_insumos" | "entrada_insumos" | "venta_web"
```

Notas:
- `facturado` **sale** del eje logístico: era el último paso en `src/lib/constants.js:6` y ahora vive en `estadoPago`.
- `entregado` es nuevo, para cerrar el ciclo logístico después del despacho.
- `legado` marca lo migrado desde `distribuidores`, que no tiene cartera conocida (`05 §3.1`).
- El alias `asignado` (`src/lib/constants.js:4`) desaparece; se normaliza a `recibido` en la migración.

## 4. Modelo de datos

Nombres en español, **camelCase**, iguales a los del front cuando existen. `_id` textual donde el front ya genera ids (`01 §1`).

### 4.1 Núcleo

```js
// config — dos documentos de id fijo
{ _id: "general", bodegas: [{ id, nombre, tieneInsumos, activo }],
  bodegaPlanta, bodegaWeb, correoFacturacion, objetivoDias,
  monedas: { COP: { escala: 0 }, USD: { escala: 2 } } }     // A6
{ _id: "shopify", ultima }

// productos — _id = SKU
{ _id: "RF-001", nombre, linea, presentacion,
  pvp: Decimal128, activo: true, legado: false,
  stockMin: { bog: 10 }, bom: [{ insumo, cant: Decimal128 }],
  ivaPct: Decimal128("19"),          // el IVA es del PRODUCTO (A5)
  unidad, codigoSiigo, pesoNetoG, pesoBrutoG,
  creadoEn, actualizadoEn }

// insumos
{ _id, nombre, unidad, stockMin: Decimal128 }

// clientes
{ _id, nombre, tipo, nit, ciudad, direccion, contacto, telefono, email,
  bodegaId,                          // obligatoria (01 §4.4)
  descuentoPct: Decimal128, pedidoMinimo: Decimal128,
  moneda: "COP",
  aplicaIva: true,                   // A5 — exportación y exentos van en false
  regimenIva,                        // texto libre o código DIAN
  siigoTerceroId, tipoDocumento, digitoVerificacion,
  razonSocial, emailFacturacion, responsabilidadFiscal, pais,
  activo: true, creadoEn, idLegado }
```

### 4.2 Pedidos

```js
{ _id: "OC-261020-A1B2", clienteId, bodegaId,
  estado: "recibido", estadoPago: "sin_facturar",
  moneda: "COP",
  subtotal: Decimal128, impuestos: Decimal128, total: Decimal128,
  items: [{ sku, nombreSnapshot, cant: 12,
            precio: Decimal128,        // congelado, sin IVA
            ivaPct: Decimal128("19"),  // congelado (A5)
            ivaUnitario: Decimal128,
            listaPrecioId, origenPrecio }],
  despacho: [{ clase: "pt", sku, lote, cant }],   // 01 §4.7, artefacto original
  nota, direccionEntrega,
  creadoPor, actuandoComo,            // suplantación auditada
  fechas: { recibido, preparacion, despachado, entregado, cancelado },
  creadoEn }
```

`items` embebido: siempre se leen con el pedido y son pocos.

### 4.3 Inventario y reservas

Tres colecciones. **La separación es deliberada**: los saldos se llevan por lote para FIFO y trazabilidad, pero la reserva se hace por SKU, que es como el front pregunta la disponibilidad (`src/lib/inventory.js:36`).

```js
// movimientos — APPEND ONLY
{ _id, tipo, bodegaId, ref, nota, usuarioId, fecha, idempotencyKey,
  lineas: [{ clase: "pt"|"in", item, lote: "-", cant: Decimal128 }] }
  // cant negativa = salida

// saldos — por LOTE, para FIFO y trazabilidad
{ _id: "bog|pt|RF-001|L-2601",
  bodegaId, clase, item, lote, cant: Decimal128, desde }

// disponible — por SKU, para reservar
{ _id: "bog|pt|RF-001",
  bodegaId, clase, item,
  enStock: Decimal128,      // Σ saldos del item en esa bodega
  reservado: Decimal128,    // Σ reservas activas
  disponible: Decimal128 }  // enStock − reservado, MANTENIDO, no calculado

// reservas — una por origen, para poder liberarla
{ _id, tipo: "pedido"|"traslado", refId,
  bodegaId, clase, item, cant: Decimal128,
  estado: "activa"|"liberada", creadaEn, liberadaEn }
```

`disponible` se guarda materializado en vez de calcularse: permite la condición atómica de §5.3 sin `$expr`, que es lo que hace la reserva segura.

**Invariantes de la máquina de inventario:**

| Evento | `enStock` | `reservado` | `disponible` | Movimiento |
|---|---|---|---|---|
| Crear pedido | — | `+q` | `−q` | ninguno |
| Despachar pedido | `−q` | `−q` | — | `despacho_pedido` |
| Cancelar pedido activo | — | `−q` | `+q` | ninguno |
| Crear traslado | — | `+q` | `−q` | ninguno |
| Despachar traslado | `−q` | `−q` | — | `traslado_salida` |
| Recibir traslado (destino) | `+q` | — | `+q` | `traslado_entrada` |
| Cancelar traslado pendiente | — | `−q` | `+q` | ninguno |
| Devolución recibida (vendible) | `+q` | — | `+q` | `devolucion` |
| Lote liberado por calidad | `+q` | — | `+q` | `produccion_entrada` |
| Lote rechazado | — | — | — | ninguno |
| Consumo de empaque | `−q` | — | `−q` | `consumo_insumos` |
| Venta web importada | `−q` | — | `−q` | `venta_web` |
| Ajuste de conteo | `±q` | — | `±q` | `ajuste_conteo` |

> **Corrige una falla del diseño anterior**: no existía el campo `reservado`, la condición comparaba solo cantidad contra lo solicitado, los saldos eran por lote mientras la reserva es por SKU, y no había liberación al despachar, cancelar o rechazar. `01 §5.2` ya decía que los traslados pendientes también reservan; ahora está modelado.

### 4.4 Política de negativos

> **Antes no estaba definida** y era incompatible con la condición de reserva.

| Clase | Política | Motivo |
|---|---|---|
| `pt` producto terminado | **Nunca negativo.** La operación se rechaza | Es lo que se vende; un negativo es stock inventado |
| `in` insumo / empaque | **Negativo permitido con aviso** | Hoy ya ocurre (`src/modules/produccion/OrdenDetalle.jsx:24-26`): la planta produce antes de registrar la entrada de empaque. Bloquearlo detendría la producción |
| Venta web (Shopify) | **DECISIÓN PENDIENTE** | Ver abajo |

**DECISIÓN PENDIENTE N1 — ventas web sin stock.** Hoy `src/modules/shopify/shopify.js:38` inventa un lote `SIN-LOTE` con saldo negativo cuando falta inventario.

| Opción | Consecuencia |
|---|---|
| **A (recomendada)** Importar lo que alcance y **reportar lo faltante** sin crear negativo | La venta ya ocurrió en Shopify; el faltante es un problema de conteo que hay que ver, no esconder |
| B Mantener el lote negativo | Conserva el comportamiento actual, pero rompe "pt nunca negativo" y ensucia el kardex |
| C Bloquear toda la importación | Una sola discrepancia detiene el cierre del día |

*Decide: Operaciones.* Costo de A: una pantalla de faltantes.

### 4.5 Traslados, devoluciones, producciones

Traducción directa de `01 §4.9–4.11`, con los enums de §3 validados por JSON Schema. Producción incluye `cantidad`, `cantidadReal`, `cantidadLiberada`, `lote`, `liberadoPor`, `motivoRechazo`: **el modelo entra desde ahora**, porque los módulos ya existen y funcionan.

### 4.6 Importaciones web

```js
// pedidosWebImportados — _id = Name de Shopify
{ _id: "#1001", fecha, movimientoId }
```

Índice único sobre `_id`: idempotencia exacta y sin techo, frente al arreglo recortado a 8000 de hoy (`src/modules/shopify/shopify.js:44`).

### 4.7 Usuarios, permisos y precios → `04`. Siigo → `07`.

## 5. API

### 5.1 Alcance del adaptador

> **Corrige una afirmación anterior.** El PRD decía que el adaptador dejaba los 82 archivos del front sin tocar. **No es cierto** para los flujos operativos.

El adaptador reescribe `src/services/db.js` manteniendo `collection().onSnapshot` y `doc().set/update/delete`, y **eso basta para los maestros**: catálogo, insumos, clientes, usuarios, configuración, listas de precio.

**No basta** para lo operativo, por dos razones:

1. **Las escrituras pasan a endpoints de negocio** (§5.2): despachar, recibir traslado, aprobar devolución, liberar lote, facturar. Hoy el front llama a `addMov()` directamente (`src/lib/inventory.js:47`).
2. **Algunos campos se renombran.**

**Cambios de front requeridos, por archivo:**

| Archivo | Cambio |
|---|---|
| `src/services/db.js` | Reescritura completa contra el backend |
| `src/services/auth.js` | Login real; desaparecen las cuentas en duro |
| `src/lib/inventory.js:47` `addMov` | Pasa a llamar endpoints, no a escribir `movimientos` |
| `src/lib/inventory.js:7-37` | `stockMap`/`stock`/`reservado`/`dispB` leen `disponible` del servidor |
| `src/lib/inventory.js:61` `precioCliente` | El precio lo resuelve el servidor |
| `src/modules/traslados/TrasladoDetalle.jsx:18,22` | `despachar`/`recibir` → endpoints |
| `src/modules/devoluciones/DevolucionDetalle.jsx:18,43,60` | Aprobar / recibir / nota crédito → endpoints |
| `src/modules/produccion/OrdenDetalle.jsx:25,45,50` | Terminar / liberar / rechazar → endpoints |
| `src/modules/shopify/shopify.js:41-45` | Importación → endpoint |
| `src/modules/catalogo/importCatalogo.js:27-32` | Importación → endpoint |
| `src/lib/constants.js:4-7` | Enums nuevos: `facturado` sale del eje logístico |
| `src/modules/pedidos/Pedidos.jsx:11-17` | Filtros contra los dos ejes |
| *(nuevas)* `nuevo`, `pedido`, `preparar` | No existen (`01 §0`) |

**Nombres: se conservan los del front.** `bodega`, `descuento`, `creado`, `precios{}` se mantienen tal cual para no tocar archivos sin necesidad. Solo se renombra donde hay razón fuerte:

| Front hoy | Nuevo | Por qué |
|---|---|---|
| `lineasDespacho[{clase,item,lote,cant}]` | `despacho[{clase,sku,lote,cant}]` | `item` es ambiguo con insumos; el resto del modelo usa `sku` para producto terminado |
| `pedido.estado = "facturado"` | `estado` + `estadoPago` | Dos ejes (`§3`) |

`clientes.precios{}` **se conserva** como campo de lectura: lo llena el servidor desde las listas vigentes, para que `src/modules/clientes/Cliente.jsx:48-51` siga funcionando sin cambios mientras se construye la pantalla de listas.

### 5.2 Endpoints y escritura protegida

> **Corrige dos fallas**: antes se exponía `POST/PUT/PATCH` sobre cualquier colección, y `POST /pedidos` aparecía dos veces con significados distintos.

**Colecciones con escritura genérica** (CRUD por el adaptador, con permiso):

```
config  productos  insumos  clientes  usuarios  listasPrecio
clienteListas  solicitudes
```

**Colecciones de escritura exclusiva por endpoint de negocio** — el CRUD genérico las rechaza con `403`:

```
pedidos  movimientos  saldos  disponible  reservas
traslados  devoluciones  producciones
facturas  abonos  siigoCola  auditoria  precioCambios
```

**Campos protegidos** aunque su colección acepte escritura genérica:

| Colección | Campo | Quién puede |
|---|---|---|
| `usuarios` | `esSuperadmin` | Otro superadmin (`04 §A4`) |
| `usuarios` | `permisosExtra`, `permisosNegados` | `usuarios.permisos` |
| `clientes` | `precios` | Nadie: lo deriva el servidor de las listas |
| `clientes` | `siigoTerceroId` | Solo el proceso de sincronización |
| `productos` | `codigoSiigo` | Solo el proceso de sincronización |
| `productos` | `_id` (SKU) | Inmutable tras crearse (`ProductoForm.jsx:18`) |

**Endpoints:**

```
POST   /auth/login · /auth/refresh · /auth/recuperar · /auth/restablecer
GET    /auth/me                    → usuario + permisos efectivos
POST   /auth/invitaciones          → alta por invitación (08 §C1)

GET    /snapshot                   → colecciones permitidas, filtradas por alcance
WS     /stream                     → push (Change Streams)

GET    /:coleccion                 → lectura, filtrada por alcance
POST   /:coleccion                 → solo colecciones de escritura genérica
PUT    /:coleccion/:id             → ≡ doc().set
PATCH  /:coleccion/:id             → ≡ doc().update ($set con rutas de punto)
DELETE /:coleccion/:id

POST   /pedidos                            crear (valida precio, mínimo, disponibilidad; reserva)
POST   /pedidos/:id/despachar              asigna lotes FIFO, genera movimiento, libera reserva
POST   /pedidos/:id/entregar
POST   /pedidos/:id/cancelar               libera reserva
POST   /traslados · /:id/despachar · /:id/recibir · /:id/cancelar
POST   /devoluciones · /:id/aprobar · /:id/recibir · /:id/nota-credito
POST   /producciones · /:id/iniciar · /:id/terminar · /:id/liberar · /:id/rechazar
POST   /inventario/ajuste                  ajuste_manual | ajuste_conteo
POST   /inventario/entrada-insumos
POST   /importar/shopify · /importar/catalogo
POST   /facturas · /facturas/:id/anular    (S2: solo escribe, no llama a Siigo)
POST   /abonos · /abonos/:id/confirmar     (S2: solo escribe)
```

### 5.3 La transacción que no puede faltar

```python
with client.start_session() as s:
    with s.start_transaction():
        # 1. el precio SIEMPRE lo resuelve el servidor (lección 02 §5.1)
        precio, ivaPct, listaId = precio_vigente(cliente, sku, hoy)

        # 2. mínimo de compra sobre el subtotal (01 §5.4, artefacto original)
        if subtotal < cliente["pedidoMinimo"]:
            raise PedidoMinimo()

        # 3. reserva atómica: disponible ya descuenta lo reservado por otros
        d = db.disponible.find_one_and_update(
            {"_id": f"{bodega}|pt|{sku}", "disponible": {"$gte": cant}},
            {"$inc": {"reservado": cant, "disponible": -cant}},
            session=s, return_document=AFTER)
        if d is None:
            raise StockInsuficiente(sku)

        db.reservas.insert_one(
            {"tipo": "pedido", "refId": pedidoId, "bodegaId": bodega,
             "clase": "pt", "item": sku, "cant": cant, "estado": "activa"}, session=s)

        db.pedidos.insert_one(pedido, session=s)   # precio e ivaPct congelados
```

Al despachar, la misma transacción descuenta `enStock`, baja `reservado`, marca la reserva `liberada`, elige lotes FIFO e inserta el movimiento. Al cancelar, solo libera la reserva.

**Reintentar ante `TransientTransactionError` es obligatorio**: Mongo aborta transacciones en conflicto de escritura y el cliente debe reintentar.

### 5.4 Tiempo real

**Change Streams** sobre el replica set alimentan un WebSocket con canales por entidad. Cada cliente recibe solo lo que puede ver: el filtro de alcance (`04 §A3`) se aplica también al push.

### 5.5 Errores

`invalid_argument` se conserva para permiso denegado (`src/lib/ui.js:8` ya lo traduce). Se agregan `stock_insuficiente`, `pedido_minimo`, `not_found`, `conflicto_version`, `coleccion_protegida`.

## 6. Autenticación

- **argon2id** para contraseñas nuevas. Los hashes migrados son bcrypt `$2b$` (`09 D5`): se aceptan y se re-hashean a argon2id en el primer ingreso exitoso.
- JWT corto (15 min) + refresh rotatorio en cookie `HttpOnly`.
- Varios superadmin por campo en documento (`04 §A4`).
- Suplantación con `actuandoComo` en el token; toda escritura registra ambos.
- Colección `auditoria` para precios, permisos, estados de pedido y ajustes de inventario.

Alta de usuarios, recuperación de contraseña y `solicitudes`: `08 §C1`.

## 7. Escala

- `disponible` y `saldos` mantenidos en transacción vuelven la consulta O(1) en vez de O(movimientos).
- Índices: `movimientos{"lineas.item":1}`, `movimientos{bodegaId:1,fecha:-1}`, `pedidos{clienteId:1,estado:1}`, `pedidos{bodegaId:1,estado:1}`, `reservas{refId:1,estado:1}`, `disponible{bodegaId:1,item:1}`.
- El `/snapshot` completo deja de ser viable cuando `movimientos` pase de unas decenas de miles. Diseñar el adaptador para que ese cambio sea local a `db.js`.

## 8. Fases

Estimación y supuestos en `08 §C3`.

| Fase | Contenido |
|---|---|
| 1 | Colecciones + validadores, auth, `/snapshot`, adaptador, CRUD de maestros |
| 2 | Pedidos transaccionales + reservas + despacho por lote + **portar `nuevo`, `pedido`, `preparar`** |
| 3 | Change Streams → WebSocket; permisos granulares; listas de precio con vigencia |
| 4 | Panel de administración completo |
| 5 | Migración desde `distribuidores` (`06`) |
| 6 | Traslados, devoluciones, importaciones |
| 7 | **Siigo friendly**: campos fiscales, `facturas`, `abonos`, `siigoCola` creadas y escribibles, **sin llamar a la API** (S1+S2 de `07 §6`) |
| 8 | Producción y calidad |
| — | *Automatizaciones de Siigo: aparcadas en `10`* |
