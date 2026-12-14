# 03 — Backend requerido

---

## 1. ¿Ya existe un backend en applogistica?

**No.** Revisado: no hay carpeta de servidor, ni dependencias de servidor en `package.json` (solo `react`, `react-dom`, `papaparse`), ni cliente HTTP, ni variables de entorno de API.

Lo único que cumple ese papel es `src/services/db.js`, 19 líneas sobre `localStorage`, declarado explícitamente como sustituto (`src/services/db.js:1`). `src/services/auth.js:1` dice lo mismo de la autenticación.

**Se construye desde cero.** El contrato a satisfacer está en `01-contrato-applogistica.md §1`.

## 2. Motor de base de datos: **MongoDB**

### 2.1 La decisión

**MongoDB Atlas**, el mismo motor que ya usa la operación.

Verificado contra el clúster de producción el 2026-10-21:

```
tipo de despliegue : replica set — atlas-ydrjmo-shard-0, 3 miembros
versión            : MongoDB 8.0.34
transacciones      : disponibles (probada una sesión real)
```

> **Corrección a una versión anterior de este documento.** Recomendaba PostgreSQL. El argumento principal era que reservar stock sin venderlo dos veces exige transacciones multi-documento y que en Mongo eso obligaba a montar una réplica. **Era falso**: Atlas ya es replica set y las transacciones están disponibles hoy, sin trabajo adicional. Caído ese punto, la recomendación cambia.

### 2.2 Por qué Mongo

1. **Las transacciones ya están.** El requisito central —reservar stock de forma segura— se resuelve con `start_session()` + `start_transaction()` sobre el clúster actual.
2. **Los datos de applogistica son genuinamente documentales.** `fechas{}`, `precios{sku}`, `items[]`, `bom[]`, `lineas[]`, `recepcion{}` son documentos anidados en el front (`01 §4`). En SQL serían tablas puente; en Mongo son el documento tal cual.
3. **El equipo ya lo opera.** Atlas está andando, con respaldos y monitoreo. Cambiar de motor añade riesgo de operación a un proyecto que ya tiene bastante.
4. **La migración cuesta lo mismo en cualquier motor** (ver §2.4), así que no es un argumento a favor de ninguno.

### 2.3 Lo que Mongo no da gratis — requisitos no negociables

Las fallas de `distribuidores` (`02 §5`) no son culpa de Mongo, pero Mongo tampoco las frena. En SQL son imposibles por construcción; acá dependen de disciplina. **Estas tres no son opcionales:**

**a) Validadores JSON Schema en todas las colecciones.**

```js
db.createCollection("clientes", {
  validator: { $jsonSchema: {
    bsonType: "object",
    required: ["nombre", "bodegaId", "activo", "moneda"],
    properties: {
      nombre:  { bsonType: "string", minLength: 1 },
      activo:  { bsonType: "bool" },              // nunca "activo"/"Activo"
      moneda:  { enum: ["COP", "USD"] },
      descuentoPct: { bsonType: "decimal", minimum: 0, maximum: 100 },
      pedidoMinimo: { bsonType: ["decimal", "null"], minimum: 0 }
    }}},
  validationLevel: "strict", validationAction: "error"
});
```

Esto cierra `02 §5.5` (`estado` con tres grafías, `stock` a veces string y a veces int).

**b) `Decimal128` en todo monto. Nunca `double`.**

Es la falla `02 §5.2`: el backend viejo guarda precios en coma flotante y aceptó 18 donde el catálogo decía 17.9. Todo campo de dinero va `bsonType: "decimal"` y el validador lo exige.

**c) Transacciones explícitas donde hay dinero o stock.**

Crear pedido, despachar, recibir traslado, liberar lote. Detalle en §4.3.

**d) Integridad referencial en la aplicación.** Mongo no tiene llaves foráneas. Toda escritura que referencia otra colección verifica que exista, dentro de la transacción. Un trabajo nocturno busca huérfanos y avisa.

**e) Índices únicos donde SQL pondría una restricción:**

```
clientes      { nit: 1 }                    unique, sparse
usuarios      { email: 1 }                  unique
pedidos       { id: 1 }                     unique
movimientos   { idempotencyKey: 1 }         unique, sparse
facturas      { pedidoId: 1 }               unique
facturas      { idempotencyKey: 1 }          unique
clienteListas { clienteId:1, desde:1, prioridad:1 }   unique
```

### 2.4 Nota sobre la migración

**No es un argumento para ningún motor.** El modelo de applogistica no se parece al de `distribuidores`: un documento de `distribuidores` se parte en `clientes` + `usuarios`; `stock:{medellin,guarne}` se convierte en un libro de `movimientos` con lotes; `purchase_orders` y `pedidos` se funden en uno. Cada transformación de `05-mapeo-migracion.md` es **independiente del destino**: se lee con pymongo y se escribe con `insert_one` o con `INSERT`, da igual. Son 35 clientes y ~580 pedidos.

Lo que sí se simplifica al quedarnos en Mongo: **un solo motor que operar**, un solo respaldo, un solo juego de credenciales.

### 2.5 Lo que se pierde frente a PostgreSQL

Para que quede dicho, no para reabrirlo:

| Lo que SQL daba gratis | Cómo se cubre acá |
|---|---|
| Llaves foráneas | Verificación en aplicación + auditoría de huérfanos |
| `EXCLUDE USING gist` contra vigencias solapadas | Índice único + validación al asignar lista (`04 §B2`) |
| `REVOKE UPDATE/DELETE` para append-only | Usuario de aplicación sin permiso de update/delete sobre `movimientos` |
| `NUMERIC` exacto por defecto | `Decimal128` exigido por validador |
| Vistas materializadas para saldos | Colección `saldos` mantenida dentro de la transacción |

Ninguna es bloqueante. Todas cuestan disciplina sostenida: conviene revisarlas en cada code review.

## 3. Modelo de datos

Nombres en español, iguales a los del front. `_id` textual donde el front ya genera ids (`01 §1`), así `doc('pedidos/OC-123')` mapea directo.

### 3.1 Colecciones núcleo

```js
// config  — dos documentos de id fijo (01 §4.1)
{ _id: "general", bodegas: [{id, nombre, tieneInsumos, activo}],
  bodegaPlanta, bodegaWeb, correoFacturacion, objetivoDias }
{ _id: "shopify", ultima }     // 'importados' sale de acá: ver §3.5

// productos  — _id = SKU
{ _id: "RF-001", nombre, linea, presentacion,
  pvp: Decimal128, activo: true,
  stockMin: { bog: 10 },                    // por bodega
  bom: [{ insumo, cant: Decimal128 }],
  ivaPct: Decimal128, unidad, codigoSiigo,  // Siigo (07)
  pesoNetoG, pesoBrutoG,
  creadoEn, actualizadoEn }

// insumos
{ _id, nombre, unidad, stockMin: Decimal128 }

// clientes
{ _id, nombre, tipo, nit, ciudad, direccion, contacto, telefono, email,
  bodegaId,                                 // obligatoria (01 §4.4)
  descuentoPct: Decimal128, pedidoMinimo: Decimal128,
  moneda: "COP",                            // lección de 02 §5.3
  siigoTerceroId, tipoDocumento, pais,
  activo: true, creadoEn, idLegado }
```

`bodegas` sigue embebido en `config/general` porque el front lo lee así (`src/lib/data.js:5`). Es la brecha 12 de `01 §7`: aceptable mientras sean pocas, con `activo` para no borrar nunca una bodega referenciada por movimientos históricos.

### 3.2 Pedidos

```js
{ _id: "OC-261020-A1B2", clienteId, bodegaId,
  estado: "recibido",            // recibido|preparacion|despachado|cancelado
  estadoPago: "sin_facturar",    // segundo eje (07 §2)
  moneda: "COP",
  subtotal: Decimal128, impuestos: Decimal128, total: Decimal128,
  items: [{ sku, nombreSnapshot, cant: 12,
            precio: Decimal128,          // CONGELADO (01 §4.7)
            listaPrecioId, origenPrecio }],
  despacho: [{ sku, lote, cant }],       // ex lineasDespacho
  nota, direccionEntrega,
  creadoPor, actuandoComo,               // suplantación auditada (01 §6)
  fechas: { recibido, preparacion, despachado, facturado },
  creadoEn }
```

`items` embebido: siempre se leen con el pedido y son pocos. Es el caso de uso donde Mongo gana.

El alias histórico `asignado` (`src/lib/constants.js:4`) se normaliza en la migración.

### 3.3 Inventario

```js
// movimientos  — APPEND ONLY
{ _id, tipo, bodegaId, ref, nota, usuarioId, fecha,
  idempotencyKey,                        // único, evita doble aplicación
  lineas: [{ clase: "pt"|"in", item, lote: "-", cant: Decimal128 }] }
  // cant negativa = salida (01 §4.8)

// saldos  — derivada, mantenida DENTRO de la transacción
{ _id: "bog|pt|RF-001|L-INICIAL",
  bodegaId, clase, item, lote,
  cant: Decimal128, desde }
```

**`saldos` resuelve la brecha 6 de `01 §7`.** Hoy `stockMap()` recorre todos los movimientos en cada render (`src/lib/inventory.js:7-23`). Con una colección de saldos, consultar es O(1) y `findOneAndUpdate` dentro de la transacción da el bloqueo que hoy no existe.

**No se usa disparador** (Mongo no tiene): el saldo se actualiza en la misma transacción que inserta el movimiento. Nunca por separado.

Append-only: el usuario de aplicación recibe `insert` y `find` sobre `movimientos`, **sin `update` ni `delete`**. Se configura en el rol de Atlas, no por costumbre.

### 3.4 Traslados, devoluciones, producciones

Traducción directa de `01 §4.9–4.11`, con sus estados y `fechas{}`, validados por `enum` en el JSON Schema. Producción incluye `cantidad`, `cantidadReal`, `cantidadLiberada`, `lote`, `liberadoPor`, `motivoRechazo`: **el modelo entra desde ahora** aunque la fase se construya al final (requisito 4), porque los módulos ya existen y funcionan.

### 3.5 Importaciones web

`config/shopify.importados` es hoy un arreglo recortado a 8000 (`src/modules/shopify/shopify.js:44`) — frágil (brecha 13).

```js
// pedidosWebImportados
{ _id: "#1001", fecha, movimientoId }      // _id = Name de Shopify
```

Índice único sobre `_id` hace la idempotencia exacta y sin techo.

### 3.6 Usuarios, permisos y precios

En `04-permisos-y-precios.md`.

### 3.7 Siigo

En `07-preparacion-siigo.md`.

## 4. API

### 4.1 Forma

El front espera **colecciones completas y suscripción**, no REST paginado (`01 §1`). Dos opciones:

| Opción | Cómo | Cuándo |
|---|---|---|
| **A. Adaptador** (recomendada) | Se reescribe `src/services/db.js` contra el backend, manteniendo `collection().onSnapshot` y `doc().set/update/delete`. Ningún módulo cambia. | Ahora |
| B. Reescribir el acceso a datos | Hooks por entidad, paginación, consultas dirigidas | Cuando el volumen lo exija |

**A primero.** Es la ruta de menor riesgo: 82 archivos siguen funcionando sin tocarse. B se vuelve necesaria cuando `movimientos` crezca (§6).

El adaptador encaja especialmente bien acá: `update` con rutas de punto (`src/services/db.js:8`) es literalmente `$set: {"a.b.c": v}` de Mongo.

### 4.2 Endpoints

```
POST   /auth/login                 → {token, refresh}
POST   /auth/refresh
GET    /auth/me                    → usuario + permisos efectivos

GET    /snapshot                   → las 11 colecciones de una vez, filtradas por permiso
WS     /stream                     → push de cambios (reemplaza onSnapshot)

GET    /:coleccion
POST   /:coleccion                 → ≡ collection().add
PUT    /:coleccion/:id             → ≡ doc().set   (reemplaza)
PATCH  /:coleccion/:id             → ≡ doc().update ($set con rutas de punto)
DELETE /:coleccion/:id
```

Operaciones de negocio, que **no** son escrituras planas y necesitan transacción:

```
POST /pedidos                      → valida precio, mínimo y disponibilidad; reserva
POST /pedidos/:id/despachar        → asigna lotes FIFO, genera despacho_pedido
POST /pedidos/:id/facturar         → registra factura, encola Siigo
POST /traslados/:id/despachar | /recibir
POST /devoluciones/:id/aprobar | /recibir | /nota-credito
POST /producciones/:id/iniciar | /terminar | /liberar | /rechazar
POST /importar/shopify | /importar/catalogo
```

### 4.3 La regla que no puede faltar

```python
with client.start_session() as s:
    with s.start_transaction():
        # 1. precio SIEMPRE del servidor, nunca del body  (lección 02 §5.1)
        precio = precio_vigente(cliente, sku, hoy)        # Decimal128

        # 2. mínimo de compra sobre el subtotal
        if subtotal < cliente["pedidoMinimo"]:
            raise PedidoMinimo()

        # 3. reserva con bloqueo real sobre la fila de saldo
        saldo = db.saldos.find_one_and_update(
            {"_id": clave, "cant": {"$gte": cant}},
            {"$inc": {"reservado": cant}},
            session=s, return_document=AFTER)
        if saldo is None:
            raise StockInsuficiente()

        db.pedidos.insert_one(pedido, session=s)          # precio congelado
```

El `find_one_and_update` con la condición `cant >= cant` **dentro de la transacción** es lo que impide vender dos veces el mismo stock. Cierra las brechas 1, 2 y 11 de `01 §7` y las fallas 5.1, 5.2 y 5.8 de `02`.

Reintentar ante `TransientTransactionError` es obligatorio: Mongo aborta transacciones en conflicto de escritura y el cliente debe reintentar (a diferencia de SQL, que espera en el bloqueo).

### 4.4 Tiempo real

**Change Streams** sobre el replica set: ya disponibles, sin infraestructura extra. Alimentan un WebSocket con canales por entidad.

**Cada cliente recibe solo lo que puede ver** — el filtro de alcance (`04 §A3`) se aplica también al push, no solo a la consulta.

### 4.5 Errores

Mantener `invalid_argument` para permiso denegado: `src/lib/ui.js:8` ya lo traduce al usuario. Añadir `stock_insuficiente`, `pedido_minimo`, `not_found` (ya esperado, `src/services/db.js:16`), `conflicto_version`.

## 5. Autenticación

- Contraseña con **argon2id** (o bcrypt coste ≥12).
- JWT corto (15 min) + refresh rotatorio en cookie `HttpOnly`.
- **Varios superadmin**: campo en documento, nunca bandera en código (`04 §A4`).
- Suplantación: el token lleva `actuandoComo`; toda escritura registra ambos (`01 §6`).
- Colección `auditoria` para cambios de precio, permisos, estados de pedido y ajustes de inventario.

## 6. Escala

Con 35 clientes y ~580 pedidos históricos, cualquier diseño razonable funciona. Lo que crece sin techo es `movimientos`.

- `saldos` mantenida en transacción vuelve la consulta O(1) en vez de O(movimientos).
- Índices: `movimientos{"lineas.item":1,"lineas.clase":1}`, `movimientos{bodegaId:1,fecha:-1}`, `pedidos{clienteId:1,estado:1}`, `pedidos{bodegaId:1,estado:1}`, `saldos{bodegaId:1,item:1}`.
- Atlas escala vertical sin reconfigurar; sharding no hace falta en este horizonte.
- El `/snapshot` completo deja de ser viable cuando `movimientos` pase de unas decenas de miles: ahí entra la opción B de §4.1. **Diseñar el adaptador para que ese cambio sea local a `db.js`.**

## 7. Orden sugerido

| Fase | Contenido | Prioridad |
|---|---|---|
| 1 | Colecciones + validadores, auth, `/snapshot`, adaptador `db.js`, CRUD de maestros | P0 |
| 2 | Pedidos transaccionales + despacho por lote + **portar `nuevo`, `pedido`, `preparar`** | P0 |
| 3 | Change Streams → WebSocket; permisos granulares; listas de precio con vigencia | P0/P1 |
| 4 | Migración desde `distribuidores` (`06`) | P1 |
| 5 | Traslados, devoluciones, importaciones | P1 |
| 6 | Siigo (`07`) | P1 |
| 7 | Producción y calidad | P2 |

La fase 2 incluye trabajo de **frontend**: las tres vistas sin portar (`01 §0`). Sin ellas no hay pedido que validar.

> **Base separada, no la misma.** El backend nuevo usa su propia base dentro del mismo clúster Atlas (por ejemplo `rizos_ops`), **no** `DatabaseInvetary`. La vieja queda intacta y de solo lectura hasta apagarse (`06 §5`), lo que hace la reversa trivial.
