# PRD — Backend y base de datos de applogistica

**Versión 2 · 2026-10-21**

Documento único y autocontenido. Los documentos `00` a `10` lo desarrollan por partes; ante cualquier diferencia, **manda este**.

Análisis de solo lectura: no se modificó código ni datos de `applogistica` ni de `distribuidores`.

---

# 1. Resumen

**applogistica** es el frontend nuevo, convertido a código desde el artefacto "Rizos Felices — Operaciones Colombia". Define lo que el sistema debe hacer. **distribuidores** es la plataforma en producción que se reemplaza; solo aporta datos.

Hoy applogistica **no tiene backend**: persiste en `localStorage` mediante un adaptador que imita la interfaz del artefacto (`src/services/db.js:1`), y la autenticación son seis cuentas en duro con contraseña `demo` (`src/services/auth.js:2-9`). Ambos archivos se declaran a sí mismos como provisionales.

## 1.1 Alcance

**Entra**: backend base, base de datos, permisos, precios, migración y lo necesario para el panel de administración. **"Siigo friendly" solo como modelo de datos**: campos fiscales y colecciones de facturas, abonos y cola de sincronización creadas y escribibles, **sin llamar a la API**.

**Se aparca** hasta que exista el frontend del panel: facturación automática, recibos, notas crédito, regla del 50 %, recordatorios y borrador de exportación → `10`.

**Fuera del MVP: la tienda web** (importación de catálogo y de pedidos de Shopify). Los módulos ya están construidos pero no se conectan. Esto elimina el CSV de Shopify como prerrequisito y permite que los ids `P0xx` actuales sean los SKU (§7.2). Cuando entre, se agrega `productos.skuShopify` indexado en vez de renombrar `_id`, que en Mongo es inmutable.

## 1.2 Los cuatro hallazgos que condicionan el plan

**1. La conversión está incompleta.** Tres vistas referenciadas por la navegación no tienen módulo (`src/modules/registry.jsx:23`): `nuevo` (carrito y creación de pedido), `pedido` (detalle) y `preparar` (despacho de bodega). Son donde viven el precio por cliente, el pedido mínimo, la validación de disponibilidad y la asignación de lotes. `S.cart` existe pero solo se reinicia: no hay UI de carrito.

El modelo de `pedidos` de este PRD está **reconstruido desde quienes lo consumen**, más tres confirmaciones del artefacto original aportadas por Juan.

**2. Los nombres de las columnas de precio están invertidos.** Verificado contra producción: `precios.con_iva_colombia` es la base **sin** IVA y `sin_iva_colombia` es esa base × 1.19. El backend suma 19 % sobre la primera, así que el resultado es correcto pese al nombre. `tipo_precio: "con_iva"` significa "a este cliente se le suma IVA". **Antes del 2025-09-03 no se cobraba IVA a nadie.**

**3. El histórico está sucio.** 349 pedidos únicos (no 583: 234 ids duplicados entre dos colecciones). 65 pedidos nunca pasaron por bodega. 10 productos usados en 494 líneas ya no existen en el catálogo, 3 tampoco en el respaldo. Ningún pedido guarda número de factura ni saldo.

**4. Producción ya está construida.** Plan, Órdenes y Calidad están portados y funcionando. Su modelo entra desde el inicio.

---

# 2. Decisiones tomadas

| # | Decisión | Por qué |
|---|---|---|
| 1 | **MongoDB Atlas**, base `rizos_ops` separada de `DatabaseInvetary` | Verificado: replica set de 3 miembros, Mongo 8.0.34, transacciones probadas. Mismo motor que opera el equipo; los datos son documentales. La migración cuesta lo mismo en cualquier motor |
| 2 | **Reservas con `disponible` materializado** | Es la única forma de que dos distribuidores no comprometan el mismo stock |
| 3 | **`pt` nunca negativo**; insumos sí, con aviso | Un producto terminado negativo es stock inventado. El empaque negativo ya ocurre y bloquearlo detendría la planta |
| 4 | **IVA en el producto** (`ivaPct`) + `clientes.aplicaIva` | El modelo v1 no podía expresar "este cliente no paga IVA" (exportación y exentos) |
| 5 | **`Decimal128` con escala por moneda**, medio hacia arriba | COP a 0 decimales, USD a 2. Evita repetir el 17.9 → 18 |
| 6 | **Dos ejes de estado** con enums únicos | "Despachado y facturado pero sin pagar" no se podía representar |
| 7 | **Escritura protegida**: las colecciones operativas solo por endpoint de negocio | El CRUD genérico sobre `movimientos` o `pedidos` deja el inventario a merced del cliente |
| 8 | **Contraseñas bcrypt `$2b$` se aceptan** y se re-hashean a argon2id en el primer ingreso | Nadie pierde el acceso en el corte |
| 9 | **Alta por invitación**; `solicitudes` se conserva vacía y oculta | Con invitaciones, el flujo inverso del artefacto pierde sentido |
| 10 | **Adaptador solo para maestros**; lo operativo exige cambios de front | Afirmar lo contrario era falso y habría sorprendido a mitad de camino |

---

# 3. Decisiones pendientes

Ninguna es técnica. Todas con opciones, recomendación y responsable.

| # | Decisión | Opciones | Recomendación | Decide |
|---|---|---|---|---|
| **N1** | Ventas web sin stock | Reportar faltante · lote negativo · bloquear importación | **Reportar**: la venta ya ocurrió; el faltante es un problema de conteo que hay que ver | Operaciones |
| **N2** | `unidades_individuales` (múltiplos 6/12) | Conservar como `multiplosPorLinea` · descartar | **Conservar**: 32 de 35 la tienen activa; responde a cómo viene empacado | Operaciones |
| **N3** | `clientes.tipo` | Todos "Distribuidor" y corregir · bloquear migración | **Todos "Distribuidor"**: son 12 activos a revisar | Operaciones |
| ~~N4~~ | ~~Origen de `productos.pvp`~~ | — | **Resuelta** por el cambio de alcance: se migra `sin_iva_colombia` con `descuentoPct = 0`, porque todos los clientes llevan lista y el `pvp` nunca se usa como respaldo | — |
| **N5** | `margenes.descuento` y `tipo_codigo` | Descartar · conservar | **Descartar**: sin equivalente y sin semántica conocida | Operaciones |
| **N6** | 65 pedidos sin despachar | Resolver antes del corte · cancelar · migrar activos | **Resolver antes**: migrarlos activos reservaría stock inexistente | Operaciones |
| **N7** | **Fuente de verdad del inventario** | Plataforma · Siigo · ambos | **Plataforma**: applogistica lleva lotes y liberación de calidad, que Siigo no representa. Pero hoy la contadora usa el de Siigo | Contadora + Operaciones |
| **N8** | Almacenamiento de comprobantes | S3/R2 · GridFS · disco | **S3/R2** con URL firmada | Juan |
| **N9** | Proveedor de correo | Resend/SES · SMTP Gmail | **Resend o SES**: webhooks que alimenten `correos` | Juan |
| **N10** | Lenguaje del backend | Node+TS+Fastify · Python+FastAPI | **Resuelta 2026-12-14: Python + FastAPI** (ver `requerimientos-backend.md §2`) | Juan |
| **N11** | Módulo "Tienda web" fuera del MVP | Ocultar del menú · dejar visible sin función | **Ocultar**: quitarlo de `NAV.admin` (`src/lib/access.js:21`) y conservar el código | Juan |

---

# 4. Modelo de datos

MongoDB. Nombres en español, **camelCase**. `_id` textual donde el front ya genera ids.

## 4.1 Requisitos no negociables

Mongo no frena por sí solo las fallas de la plataforma anterior. **Cinco puntos obligatorios:**

**a) Validadores JSON Schema** en todas las colecciones, `validationLevel: "strict"`, `validationAction: "error"`.

**b) `Decimal128` en todo monto.** Nunca `double`.

**c) Transacciones explícitas** donde hay dinero o stock.

**d) Integridad referencial en la aplicación**, dentro de la transacción, más auditoría nocturna de huérfanos.

**e) Índices parciales, nunca `sparse` + `unique`.**

> En MongoDB, `sparse` omite el documento solo si el campo **falta**; un `null` explícito sí se indexa y rompe el `unique`. Como la migración y los formularios escriben `null` con frecuencia:
> ```js
> db.clientes.createIndex({ nit: 1 },
>   { unique: true, partialFilterExpression: { nit: { $type: "string" } } });
> ```
> Mismo patrón en `siigoTerceroId`, `facturas.siigoId`, `facturas.idempotencyKey`, `abonos.idempotencyKey`, `movimientos.idempotencyKey` y `productos.codigoSiigo`.

## 4.2 Enums canónicos

**Única fuente de verdad.** Cualquier documento que difiera está equivocado.

```js
pedidos.estado       "recibido" | "preparacion" | "despachado" | "entregado" | "cancelado"
pedidos.estadoPago   "sin_facturar" | "facturado" | "parcial" | "pagado" | "anulado" | "legado"
traslados.estado     "pendiente" | "en_transito" | "recibido" | "cancelado"
devoluciones.estado  "solicitada" | "aprobada" | "recibida" | "cerrada" | "rechazada"
producciones.estado  "planeada" | "en_proceso" | "por_liberar" | "liberada" | "rechazada" | "cancelada"
facturas.estado      "borrador" | "vigente" | "anulada"
abonos.estado        "pendiente" | "confirmado" | "rechazado"

movimientos.tipo     "carga_inicial" | "ajuste_manual" | "ajuste_conteo" | "despacho_pedido" |
                     "traslado_salida" | "traslado_entrada" | "devolucion" |
                     "produccion_entrada" | "consumo_insumos" | "entrada_insumos" | "venta_web"
```

- `facturado` **sale** del eje logístico: era el último paso en `src/lib/constants.js:6`.
- `entregado` cierra el ciclo logístico.
- `legado` marca lo migrado: cartera desconocida.
- El alias `asignado` desaparece; se normaliza a `recibido`.

## 4.3 Colecciones

```js
// config
{ _id: "general", bodegas: [{ id, nombre, tieneInsumos, activo }],
  bodegaPlanta, bodegaWeb, correoFacturacion, objetivoDias,
  monedas: { COP: { escala: 0 }, USD: { escala: 2 } } }
{ _id: "shopify", ultima }

// productos — _id = SKU de Shopify, inmutable
{ _id: "RF-001", nombre, linea, presentacion,
  pvp: Decimal128, activo: true, legado: false,
  stockMin: { bog: 10 }, bom: [{ insumo, cant: Decimal128 }],
  ivaPct: Decimal128("19"),
  unidad, codigoSiigo, pesoNetoG, pesoBrutoG, partidaArancelaria,
  creadoEn, actualizadoEn }

// insumos
{ _id, nombre, unidad, stockMin: Decimal128 }

// clientes
{ _id, nombre, tipo, nit, ciudad, direccion, contacto, telefono, email,
  bodegaId, descuentoPct: Decimal128, pedidoMinimo: Decimal128,
  moneda: "COP", aplicaIva: true, regimenIva,
  siigoTerceroId, tipoDocumento, digitoVerificacion,
  razonSocial, emailFacturacion, responsabilidadFiscal, pais,
  multiplosPorLinea: { MEN: 6, SPECIAL: 12 },        // si N2 = conservar
  activo: true, creadoEn, idLegado }

// usuarios
{ _id, email, passwordHash, nombre, rolId, etiqueta,
  esSuperadmin: false,
  permisosExtra:   [{ permiso, motivo, venceEn, otorgadoPor }],
  permisosNegados: [{ permiso, motivo, venceEn, otorgadoPor }],
  alcance: { bodegas: [], clientes: [] },
  activo: true, asignadoPor, creadoEn, ultimoAcceso, debeRehashear }

// roles · permisos · invitaciones · solicitudes (vacía)

// pedidos
{ _id: "OC-261020-A1B2", clienteId, bodegaId,
  estado: "recibido", estadoPago: "sin_facturar", moneda: "COP",
  subtotal: Decimal128, impuestos: Decimal128, total: Decimal128,
  items: [{ sku, nombreSnapshot, cant,
            precio: Decimal128, ivaPct: Decimal128, ivaUnitario: Decimal128,
            listaPrecioId, origenPrecio, cantSolicitada }],
  despacho: [{ clase: "pt", sku, lote, cant }],
  nota, notaDespacho, direccionEntrega,
  creadoPor, actuandoComo, despachadoPor,
  fechas: { recibido, preparacion, despachado, entregado, cancelado },
  creadoEn }

// movimientos — APPEND ONLY
{ _id, tipo, bodegaId, ref, nota, usuarioId, fecha, idempotencyKey,
  lineas: [{ clase: "pt"|"in", item, lote, cant: Decimal128 }] }

// saldos — por LOTE, para FIFO
{ _id: "bog|pt|RF-001|L-2601", bodegaId, clase, item, lote, cant: Decimal128, desde }

// disponible — por SKU, para reservar
{ _id: "bog|pt|RF-001", bodegaId, clase, item,
  enStock: Decimal128, reservado: Decimal128, disponible: Decimal128 }

// reservas
{ _id, tipo: "pedido"|"traslado", refId, bodegaId, clase, item,
  cant: Decimal128, estado: "activa"|"liberada", creadaEn, liberadaEn }

// traslados · devoluciones · producciones    (01 §4.9–4.11, enums de §4.2)
// listasPrecio · clienteListas · precioCambios   (§6)
// facturas · abonos · siigoCola · siigoLog · correos   (§8)
// pedidosWebImportados (cuando entre la tienda web) · auditoria
```

## 4.4 Inventario y reservas

La separación entre `saldos` (por lote) y `disponible` (por SKU) es deliberada: los lotes son para FIFO y trazabilidad, pero la reserva se hace por SKU, que es como el front pregunta la disponibilidad (`src/lib/inventory.js:36`). `disponible` se guarda materializado para permitir la condición atómica de §5.3 sin `$expr`.

**Invariantes.** Toda operación que toque inventario respeta esta tabla:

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
| Lote liberado | `+q` | — | `+q` | `produccion_entrada` |
| Lote rechazado | — | — | — | ninguno |
| Consumo de empaque | `−q` | — | `−q` | `consumo_insumos` |
| Venta web | `−q` | — | `−q` | `venta_web` |
| Ajuste de conteo | `±q` | — | `±q` | `ajuste_conteo` |

**Política de negativos:**

| Clase | Política |
|---|---|
| `pt` producto terminado | **Nunca negativo.** La operación se rechaza |
| `in` insumo / empaque | Negativo permitido con aviso — la planta produce antes de registrar la entrada |
| Venta web | **Decisión N1** |

---

# 5. API

## 5.1 Alcance del adaptador

El adaptador reescribe `src/services/db.js` manteniendo `collection().onSnapshot` y `doc().set/update/delete`. **Eso basta para los maestros**: catálogo, insumos, clientes, usuarios, configuración, listas de precio.

**No basta para lo operativo.** Las escrituras de inventario pasan a endpoints de negocio, y el front hoy llama a `addMov()` directamente (`src/lib/inventory.js:47`).

**Cambios de front requeridos:**

| Archivo | Cambio |
|---|---|
| `src/services/db.js` | Reescritura completa |
| `src/services/auth.js` | Login real; desaparecen las cuentas en duro |
| `src/lib/inventory.js:47` | `addMov` → endpoints |
| `src/lib/inventory.js:7-37` | `stock`/`reservado`/`dispB` leen `disponible` del servidor |
| `src/lib/inventory.js:61` | El precio lo resuelve el servidor |
| `src/modules/traslados/TrasladoDetalle.jsx:18,22` | Despachar / recibir → endpoints |
| `src/modules/devoluciones/DevolucionDetalle.jsx:18,43,60` | Aprobar / recibir / nota crédito → endpoints |
| `src/modules/produccion/OrdenDetalle.jsx:25,45,50` | Terminar / liberar / rechazar → endpoints |
| `src/modules/shopify/shopify.js:41-45` | Importación → endpoint |
| `src/modules/catalogo/importCatalogo.js:27-32` | Importación → endpoint |
| `src/lib/constants.js:4-7` | Enums nuevos |
| `src/modules/pedidos/Pedidos.jsx:11-17` | Filtros contra los dos ejes |
| *(nuevas)* `nuevo`, `pedido`, `preparar` | No existen |

**Se conservan los nombres del front** (`bodega`, `descuento`, `creado`, `precios{}`) salvo dos casos con razón fuerte: `lineasDespacho` → `despacho` (`item` → `sku`, porque `item` es ambiguo con insumos) y el doble eje de estado.

`clientes.precios{}` se conserva como campo de **lectura**, llenado por el servidor desde las listas vigentes, para que `src/modules/clientes/Cliente.jsx:48-51` siga funcionando mientras se construye la pantalla de listas.

## 5.2 Escritura protegida

**Escritura genérica permitida** (CRUD por el adaptador, con permiso):

```
config  productos  insumos  clientes  usuarios  listasPrecio  clienteListas  solicitudes
```

**Solo por endpoint de negocio** — el CRUD genérico responde `403 coleccion_protegida`:

```
pedidos  movimientos  saldos  disponible  reservas
traslados  devoluciones  producciones
facturas  abonos  siigoCola  auditoria  precioCambios
```

**Campos protegidos** aun en colecciones abiertas:

| Colección | Campo | Quién |
|---|---|---|
| `usuarios` | `esSuperadmin` | Otro superadmin |
| `usuarios` | `permisosExtra`, `permisosNegados` | `usuarios.permisos` |
| `clientes` | `precios` | Nadie: lo deriva el servidor |
| `clientes` | `siigoTerceroId` | Solo sincronización |
| `productos` | `codigoSiigo` | Solo sincronización |
| `productos` | `_id` | Inmutable tras crearse |

## 5.3 Endpoints

```
POST /auth/login · /refresh · /recuperar · /restablecer · /invitaciones
GET  /auth/me                      → usuario + permisos efectivos
GET  /snapshot                     → colecciones permitidas, filtradas por alcance
WS   /stream                       → push (Change Streams)

GET/POST/PUT/PATCH/DELETE /:coleccion[/:id]     → solo colecciones abiertas

POST /pedidos                      crear: valida precio, mínimo y disponibilidad; reserva
POST /pedidos/:id/despachar · /entregar · /cancelar
POST /traslados · /:id/despachar · /:id/recibir · /:id/cancelar
POST /devoluciones · /:id/aprobar · /:id/recibir · /:id/nota-credito
POST /producciones · /:id/iniciar · /terminar · /liberar · /rechazar
POST /inventario/ajuste · /inventario/entrada-insumos
POST /importar/shopify · /importar/catalogo
POST /facturas · /facturas/:id/anular · /abonos · /abonos/:id/confirmar
```

## 5.4 La transacción que no puede faltar

```python
with client.start_session() as s:
    with s.start_transaction():
        precio, ivaPct, listaId = precio_vigente(cliente, sku, hoy)   # SIEMPRE del servidor

        if subtotal < cliente["pedidoMinimo"]:                        # artefacto original
            raise PedidoMinimo()

        d = db.disponible.find_one_and_update(
            {"_id": f"{bodega}|pt|{sku}", "disponible": {"$gte": cant}},
            {"$inc": {"reservado": cant, "disponible": -cant}},
            session=s, return_document=AFTER)
        if d is None:
            raise StockInsuficiente(sku)

        db.reservas.insert_one({...,"estado": "activa"}, session=s)
        db.pedidos.insert_one(pedido, session=s)     # precio e ivaPct congelados
```

Al despachar, la misma transacción descuenta `enStock`, baja `reservado`, marca la reserva `liberada`, elige lotes FIFO e inserta el movimiento. Al cancelar, solo libera la reserva.

**Reintentar ante `TransientTransactionError` es obligatorio.**

## 5.5 Tiempo real y errores

Change Streams → WebSocket por entidad, con el filtro de alcance aplicado también al push.

Errores: `invalid_argument` (permiso, ya traducido en `src/lib/ui.js:8`), `stock_insuficiente`, `pedido_minimo`, `not_found`, `conflicto_version`, `coleccion_protegida`.

---

# 6. Permisos y precios

## 6.1 Permisos

```
permiso efectivo = (permisos del rol) ∪ permisosExtra − permisosNegados
```

Roles como plantillas, permisos como datos. Dar o quitar un poder es **un `$push`**, sin desplegar. El rol se lee en vivo; nunca se copian sus permisos al usuario.

**Catálogo cerrado** — todo permiso citado en el PRD está aquí y todo lo de aquí se usa:

```
pedidos.ver crear despachar entregar cancelar
inventario.ver ajustar entrada_insumos
traslados.ver crear despachar recibir cancelar
devoluciones.ver solicitar aprobar recibir nota_credito
produccion.ver crear iniciar terminar cancelar · calidad.liberar
clientes.ver editar precios · catalogo.ver editar importar · insumos.ver editar
shopify.importar
facturas.ver crear anular · abonos.ver registrar confirmar
usuarios.ver asignar permisos invitar suplantar · config.editar
kardex.ver · plan.ver · inicio.ver
```

**Alcance por documento**, aplicado en el servidor en consultas y en el push: distribuidor ve `clienteId ∈ alcance.clientes`; bodega, `bodegaId ∈ alcance.bodegas`; planta, la bodega de planta. Son **arreglos**: una persona puede cubrir varias bodegas.

**Varios superadmin** (`esSuperadmin: Boolean`), con reglas verificadas en aplicación dentro de transacción: solo un superadmin nombra a otro; nunca puede quedar cero; nadie se quita el propio; todo cambio a `auditoria`.

**Suplantación**: requiere `usuarios.suplantar`; el token lleva `actuandoComo`; las escrituras registran ambos; los permisos efectivos son la **intersección** de suplantador y suplantado.

## 6.2 Precios

```js
// listasPrecio
{ _id: "LP-EXPORT-VE", nombre, moneda: "USD",
  vigenteDesde, vigenteHasta: null, activa: true,
  items: [{ sku, precio: Decimal128, cantMinima: 1 }] }

// clienteListas
{ _id, clienteId, listaId, prioridad: 0, desde, hasta }

db.clienteListas.createIndex({ clienteId: 1, prioridad: 1, desde: 1 }, { unique: true });
```

Contra el solape de vigencias, además del índice: verificar en transacción que no exista otra del mismo cliente y prioridad cuyo rango `[desde, hasta)` se cruce. Merece prueba automatizada propia.

**Resolución:**

```
1. lista del cliente vigente en la fecha, mayor prioridad,
   con renglón para el sku y la mayor cantMinima ≤ cant   → ese precio
2. si no hay  → pvp × (1 − descuentoPct/100)
3. moneda = la de la lista, o la del cliente
4. ivaPct  = producto.ivaPct si cliente.aplicaIva, si no 0
```

**Redondeo**: `Decimal128`, escala de la moneda (COP 0, USD 2), medio hacia arriba, declarado una sola vez en una utilidad compartida. Se redondea al calcular el precio unitario y al totalizar cada línea; los acumulados suman valores ya redondeados.

El precio se evalúa **solo en el servidor** y se congela en la línea junto con `ivaPct`, `listaPrecioId` y `origenPrecio`.

**Historial** (`precioCambios`) escrito en la misma transacción que modifica la lista.

---

# 7. Migración

**Volúmenes reales**, 2026-10-21:

```
distribuidores   35 (12 activos)      productos  23 (+10 huérfanos)
purchase_orders 254 = 234 + 20        pedidos   329 = 153 + 131 + 45
PEDIDOS ÚNICOS  349                   usuarios internos 10
```

## 7.1 Prerrequisitos bloqueantes

| # | Qué | Quién | Bloquea |
|---|---|---|---|
| B1 | **Conteo físico** por bodega y SKU | Bodegas | Saldo inicial |
| B2 | Resolver los 65 pedidos sin despachar (N6) | Operaciones | Corte |
| B3 | Tipo por cliente (12 activos) — N3 | Operaciones | Clientes |
| B4 | Decidir N2 y N5 | Operaciones | Pasos 1 y 3 |
| B5 | NIT y datos fiscales | Operaciones | **Solo Siigo**, no el corte |

Tres prerrequisitos del plan v1 **desaparecieron**: el CSV de Shopify y la tabla puente (la tienda web sale del MVP) y el hash de contraseñas (son bcrypt `$2b$` estándar). **El conteo físico es el único bloqueante largo que queda.**

## 7.2 Transformaciones clave

**`distribuidores` → `clientes` + `usuarios`.** `tipo_precio` se disuelve en `moneda` + `aplicaIva` + lista:

| `tipo_precio` | n | moneda | `aplicaIva` | lista |
|---|---|---|---|---|
| `con_iva` | 23 | COP | `true` | `LP-NACIONAL` |
| `sin_iva` | 1 | COP | `false` | `LP-NACIONAL` |
| `sin_iva_internacional` | 11 | USD | `false` | `LP-INTERNACIONAL` |

Son **cuatro** listas con las dos del parche de exportación, no cinco: la diferencia entre `sin_iva` y `con_iva` no era de precio sino de si se cobra IVA.

**Productos.** Con la tienda web fuera del MVP, **los ids `P0xx` pasan a ser los SKU**: se migran directo, sin CSV ni tabla puente. Los 10 huérfanos se crean con el mismo id y `activo: false, legado: true`, con nombre del respaldo o de la línea de pedido más reciente. Sin eso, 494 líneas quedarían sin producto.

**Pedidos.** Dos colecciones, una entidad. 234 ids aparecen en ambas: gana el de `pedidos`, que trae cantidades reales.

> **Regla de oro: ningún pedido migrado queda activo.** Un pedido en `recibido` o `preparacion` reserva stock, y el `carga_inicial` ya refleja el resultado de toda la operación histórica.

| Antiguo | n | `estado` | `estadoPago` |
|---|---|---|---|
| `facturado` | 153 | `entregado` | `legado` |
| `Pedido creado` (con datos de despacho) | 365 | `entregado` | `legado` |
| `Procesando` (sin datos) | 45 | **N6** | `legado` |
| `Orden de compra creada` | 20 | **N6** | `legado` |

`estadoPago: "legado"` significa "cartera desconocida": `pedidos` no tiene ningún campo de factura ni saldo. Quedan fuera de las colas de facturación y de los informes de cartera.

**Inventario.** Un `carga_inicial` por bodega con lote `L-INICIAL`, **desde el conteo físico, no desde Mongo**: el saldo antiguo se escribe como cadena, se descuenta sin transacción y la validación de stock está comentada. Se usa solo como contraste. Después se recalculan `saldos` y `disponible` con `reservado: 0`.

**Totales.** Se comparan **subtotal, IVA y total por separado**. Diferencias esperadas: el redondeo del navegador, y los pedidos anteriores al 2025-09-03 con `tipo_precio: "con_iva"` e `iva = 0`, que **no son error**. Informe en tres cubos: cuadra · difiere por redondeo · difiere por otra razón.

## 7.3 Corte y reversa

```
D-14  B1, B3, B4 arrancan.          D-7  Ensayo contra copia; informe revisado.
D-2   Congelar maestros.            D-1  Resolver los 65 pedidos abiertos.
D     Origen en solo lectura → conteo final → migrar --commit → conciliar →
      3 clientes verifican precios e historial → producción, o reversa.
D+1   La antigua consultable, sin escritura, 30 días.
D+30  Respaldo final, apagado y rotación de credenciales SMTP.
```

Reversa barata: nunca se escribe en el origen y el destino es una base aparte. `rizos_ops` se descarta y el script la reconstruye.

---

# 8. Siigo friendly — solo modelo de datos

Entra **S1** (campos fiscales en clientes y productos) y **S2** (colecciones creadas y escribibles). **No se llama a la API.**

```js
// facturas
{ _id, pedidoId, intento: 1,
  siigoId, numero, prefijo, cufe,
  estado: "borrador", estadoDian: "pendiente",
  fecha, fechaVencimiento, moneda, trm: Decimal128,
  subtotal, impuestos, total, saldo,          // todos Decimal128
  idempotencyKey, pdfUrl, xmlUrl, creadaEn, sincronizadaEn }

// solo UNA factura no anulada por pedido
db.facturas.createIndex({ pedidoId: 1 },
  { unique: true, partialFilterExpression: { estado: { $in: ["borrador","vigente"] } } });
```

**La clave de idempotencia incluye el intento**: `sha1(pedidoId + ":" + intento).hex[:32]`. Determinista (un reintento por caída de red no duplica) y distinta por intento (**refacturar tras una nota crédito sí crea una factura nueva**). El índice único sobre `pedidoId` sin filtro lo habría impedido.

`abonos` baja `facturas.saldo` **solo al confirmarse**, en la misma transacción. `siigoCola` se escribe con **patrón outbox**: el documento de la cola se inserta en la misma transacción que el hecho de negocio, así que no puede ocurrir uno sin el otro. Nadie la consume todavía.

**Restricciones de la API** que ya condicionan el diseño (detalle en `10`): un solo vencimiento por factura · la fecha no puede ser anterior a hoy, **lo que cierra la puerta a facturar el histórico** · un abono no puede superar el saldo · 100 peticiones por minuto · clave alfanumérica de 32.

**Facturación parcial: PENDIENTE** de la contadora.

---

# 9. Plan por fases y estimación

**Supuestos**: una persona de backend y una de frontend a tiempo completo; decisiones resueltas cuando toque cada fase; sin las automatizaciones de `10`. Son rangos, no una cotización.

| Fase | Contenido | Backend | Frontend |
|---|---|---|---|
| 1 | Colecciones, validadores, auth, `/snapshot`, adaptador, CRUD de maestros | 2–3 sem | 1 sem |
| 2 | Pedidos transaccionales, reservas, despacho por lote | 2–3 sem | **3–4 sem** (tres vistas desde cero) |
| 3 | WebSocket, permisos granulares, listas de precio | 2–3 sem | 1–2 sem |
| 4 | Panel de administración | 1 sem | 2–3 sem |
| 5 | Migración | 1–2 sem | — |
| 6 | Traslados, devoluciones, importaciones | 1–2 sem | 1 sem |
| 7 | Siigo friendly S1+S2 | 1–2 sem | 1 sem |
| 8 | Producción y calidad | 1 sem | 0.5 sem |

**≈ 4 a 5 meses** con dos personas en paralelo; **5 a 7** con una sola.

> Los "~14 días" del plan de migración son **solo la ventana del corte**, no el plazo del proyecto.

**El camino crítico no es el código**: es el **conteo físico** por bodega y SKU, el tipo de cliente de los 12 activos y la fórmula de materiales de Planta. Ninguno depende de desarrollo y hoy no tienen responsable.

---

# 10. Riesgos

| # | Riesgo | P | Mitigación |
|---|---|---|---|
| R1 | Tres vistas críticas no existen | P0 | Fase 2; extraer del artefacto original antes de que se pierda |
| R2 | Doble venta del mismo stock | P0 | `disponible` + transacción (§5.4) |
| R3 | 10 huérfanos en 494 líneas | P1 | Se crean como `legado: true` con el mismo id |
| R4 | Nadie tiene NIT | P0 | Carga manual; bloquea Siigo |
| R5 | 65 pedidos sin despachar | P0 | Resolver antes del corte (N6) |
| R6 | El inventario arranca sin pasado | P1 | `L-INICIAL` desde conteo físico |
| R7 | Totales que no cuadran | P1 | Conciliar en tres cubos; no corregir el histórico |
| R8 | Tiempo real perdido en la conversión | P1 | Change Streams, fase 3 |
| R9 | `/snapshot` completo no escala | P1 | Materializados; paginación local a `db.js` |
| R10 | Base nueva en el clúster de producción | P1 | Usuario y rol propios **obligatorios**; clúster aparte si hay interferencia |
| R11 | Copia desactualizada del código (`rizos-felices/src`) | P2 | Borrarla |
| R12 | Producción ya construida y no estaba en el plan | P2 | Su modelo entra desde el inicio |

## Seguridad inmediata

**Rotar la contraseña SMTP ya.** `distribuidores/Backend/app/orders/routes.py:22` la imprime en claro al arrancar: cualquiera con acceso a los registros la tiene. No esperar al corte.

Antes de compartir estos documentos fuera del equipo, generar **versión redactada**: nombre de clúster y base, correos y razones sociales de clientes reales.

---

# 11. Apéndice

Las automatizaciones de Siigo —trabajador de la cola, facturación automática, recibos, notas crédito, regla del 50 %, recordatorios, borrador de exportación y conciliación— están en **`10-apendice-siigo-despues-del-panel.md`**, junto con las cinco restricciones de la API y los prerrequisitos para empezar.

---

# 12. Las diez preguntas

Ordenadas por cuánto bloquean. Desarrollo en `08 §5`.

1. **¿La plataforma o Siigo lleva el inventario? (N7)** Hoy la contadora usa el de Siigo. Si se queda así, los lotes y la liberación de calidad pierden sentido. Es el bloqueante número uno.
2. **¿Quién hace el conteo físico por bodega y SKU, y para cuándo?** Único prerrequisito largo que queda; el saldo inicial depende de él.
3. **Los 65 pedidos sin despachar: ¿se resuelven antes del corte? (N6)**
4. **¿Se factura al montar o al despachar, y se factura parcialmente?** Para la contadora. Define el índice de facturas y el modelo de cartera.
5. **¿Existe todavía el artefacto original?** Las tres vistas son 3–4 semanas; reconstruirlas desde ahí ahorra buena parte.
6. **¿Node/TypeScript o Python? (N10)** Condiciona contratación y despliegue.
7. **¿`unidades_individuales` se conserva? (N2)** 32 de 35 distribuidores la tienen activa.
8. **¿Quiénes serán los superadmin?** Los 3 admin actuales lo serían por omisión.
9. **¿Hay alguien con rol de calidad?** Si nadie libera lotes, la producción se traba en `por_liberar`.
10. **¿Cuándo entra la tienda web? (N11)** Si es pronto, conviene ir anotando el `skuShopify` al cargar el catálogo y ahorrarse el cruce después.
