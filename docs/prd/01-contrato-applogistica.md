# 01 — Contrato que espera applogistica

Todas las rutas citadas son relativas a `applogistica/frontend/`. Lo que no esté respaldado por código se marca **[supuesto]** o **[no encontrado]**.

---

## 0. Hallazgo que condiciona todo lo demás

**La conversión a código está incompleta.** Tres vistas referenciadas por la navegación no tienen módulo registrado y caen en un marcador de "no portado":

```
src/modules/registry.jsx:21   const Pendiente = () => ... 'Este módulo todavía no está portado a React.'
src/modules/registry.jsx:23   MODULES = { inicio, pedidos, inventario, traslados, kardex, devoluciones,
                                           plan, produccion, calidad, facturacion, clientes, cliente,
                                           catalogo, shopify, usuarios, config }
```

Vistas declaradas en `NAV`/`EXTRA` (`src/lib/access.js:19-37`) sin módulo: **`nuevo`**, **`pedido`**, **`preparar`**.

Consecuencias:

| Vista faltante | Rol | Reglas que se perdieron |
|---|---|---|
| `nuevo` | distribuidor | Carrito, aplicación de precio por cliente, pedido mínimo, validación de disponibilidad, creación del pedido |
| `pedido` | todos | Detalle, cambios de estado, registro de factura |
| `preparar` | bodega | Alistamiento por lote, despacho, movimiento `despacho_pedido` |

`S.cart` y `S.cartNota` existen en el estado global (`src/lib/store.js:6`) pero **solo se reinician** (`src/components/Shell.jsx:10-11`, `src/modules/clientes/Cliente.jsx:60`); nada los llena. No hay UI de carrito.

**Por eso la entidad `pedidos` de esta sección está reconstruida desde quienes la consumen, no desde quien la escribe.** Cada campo lleva su evidencia.

---

## 1. Persistencia actual y contrato de datos

Hoy **no hay backend**. `src/services/db.js` es un adaptador sobre `localStorage` que imita la interfaz tipo Firestore que usaba el artefacto:

```
src/services/db.js:1    "Base de datos local (localStorage) con la misma interfaz que usaba la plataforma"
src/services/db.js:9    db.collection(c).onSnapshot(cb) / .add(doc)
src/services/db.js:15   db.doc('col/id').set(d) / .update(d) / .delete()
```

Detalles del contrato que el backend debe respetar:

- **Suscripción, no petición.** `onSnapshot` entrega la colección completa y vuelve a emitir en cada cambio (`src/services/db.js:11`). `useCollections` se suscribe a **las 11 colecciones a la vez** al iniciar sesión y no renderiza hasta que todas llegaron (`src/hooks/useCollections.js:12-22`).
- **Todo en memoria.** `S.D[coleccion]` guarda cada colección como arreglo y toda consulta es un `.filter()` en el cliente (`src/lib/data.js:2`).
- **`update` acepta rutas con punto.** `setPath` escribe `a.b.c` como anidado (`src/services/db.js:8`). El backend debe soportar actualización parcial por ruta.
- **`update` sobre inexistente lanza `not_found`** (`src/services/db.js:16`).
- **`set` reemplaza el documento completo**, no hace merge (`src/services/db.js:15`). Varios formularios releen el documento y lo reescriben entero para no perder campos (`src/modules/clientes/ClienteForm.jsx:13-14`).
- **IDs generados en el cliente**: `rid('D')`, `rid('T')`, `rid('OP')` → `PREFIJO-AAMMDD-XXXX` (`src/lib/format.js:10`); `safeId()` sanea IDs derivados de texto (`src/lib/format.js:11`).
- **El error `invalid_argument` se traduce como falta de permiso** (`src/lib/ui.js:8`), es decir, el front ya espera que el servidor rechace escrituras.

> **P0 / M.** Estas cinco propiedades (suscripción en vivo, colección completa, update por ruta, set destructivo, IDs del cliente) son el contrato mínimo. Ver `03-backend-requerido.md`.

## 2. Autenticación actual

`src/services/auth.js:1` — *"Login de demostración (solo frontend). Reemplazar por autenticación real cuando haya backend."*

Seis cuentas en duro, **contraseña `demo` en texto plano** (`src/services/auth.js:2-9`). La sesión es el id de cuenta en `localStorage` (`src/services/auth.js:11-12`).

La cuenta `u-admin` lleva `owner:true`; `S.isOwner` se deriva de ahí (`src/hooks/useCollections.js:13`) y `access()` devuelve `{rol:'admin'}` sin consultar la colección `usuarios` (`src/lib/access.js:5`). **Ese es el superadmin actual: uno solo, por bandera en código.**

Restos de la era artefacto, visibles en la interfaz:
- `src/modules/usuarios/Usuarios.jsx:10` — "Cada persona entra con su cuenta de Claude"
- `src/modules/usuarios/UsuarioForm.jsx:47` — "requieren que la persona también sea Editora del artifact en el menú Compartir"
- `src/modules/usuarios/Usuarios.jsx:23` — el usuario externo "debe abrir el enlace de la plataforma una vez" para generar una solicitud

> **P0 / M.** Autenticación real, hash de contraseñas, sesiones. El texto de la interfaz debe reescribirse.

## 3. Colecciones

`src/lib/constants.js:1`:

```
config, productos, insumos, clientes, usuarios, solicitudes,
pedidos, movimientos, traslados, devoluciones, producciones
```

Coincide con lo que se esperaba. Son 11.

## 4. Entidades

### 4.1 `config` — dos documentos de id fijo

`config/general` (`src/services/seed.js:9`, `src/modules/config/Configuracion.jsx:15`):

| Campo | Tipo | Nota |
|---|---|---|
| `bodegas[]` | `{id, nombre, tieneInsumos}` | Lista embebida, no colección propia |
| `bodegaPlanta` | id de bodega | Donde entra lo producido y se descuenta empaque |
| `bodegaWeb` | id de bodega | De donde se descuentan las ventas de Shopify |
| `correoFacturacion` | email | Avisos a tesorería |
| `objetivoDias` | número (def. 45) | Días de cobertura objetivo |

`config/shopify` (`src/modules/shopify/shopify.js:44`): `importados[]` (nombres de pedido ya importados, **recortado a los últimos 8000**), `ultima` (timestamp).

> **P1 / S.** `bodegas` embebido en un documento de configuración no escala ni permite integridad referencial. Candidato a tabla propia.
> **P1 / S.** `importados[].slice(-8000)` es un control de idempotencia frágil. En el backend va como tabla de pedidos web importados con índice único.

### 4.2 `productos` — id = SKU

`src/modules/catalogo/ProductoForm.jsx:13`:

`nombre`, `linea`, `presentacion`, `pvp` (COP), `activo`, `stockMin{bodegaId:n}`, `bom[{insumo, cant}]`

- El SKU es el id del documento y es **inmutable al editar** (`ProductoForm.jsx:18`, `readOnly={edit}`).
- Debe coincidir con el SKU de Shopify (`ProductoForm.jsx:18`).
- `bom` = fórmula de materiales por unidad, usada al cerrar producción.

### 4.3 `insumos`

`src/modules/catalogo/InsumoForm.jsx:11`: `nombre`, `unidad` (unidad/g/kg/ml/l/rollo/caja, línea 6), `stockMin` (solo planta).

### 4.4 `clientes`

`src/modules/clientes/ClienteForm.jsx:14`:

`nombre`, `tipo`, `nit`, `ciudad`, `direccion`, `contacto`, `telefono`, `email`, `bodegaId`, `descuento` (%), `pedidoMinimo` (COP), `activo`, `precios{sku:valor}`, `creado`

- `tipo` ∈ Distribuidor, Peluquería o salón, Centro de experiencia, Tienda (`src/lib/constants.js:8`).
- `bodegaId` es **obligatorio**: es la bodega que despacha sus pedidos (`ClienteForm.jsx:33`).
- `precios` solo se edita desde la ficha, y **solo por un admin real** (`src/modules/clientes/Cliente.jsx:63`).

### 4.5 `usuarios` — id = id de la cuenta

`src/modules/usuarios/UsuarioForm.jsx:24`:

`rol`, `bodegaId`, `clienteId`, `etiqueta`, `activo`, `asignadoPor`, `fecha`

- Reglas: rol `bodega` exige `bodegaId`; rol `distribuidor` exige `clienteId` (`UsuarioForm.jsx:20-21`).
- Al guardar un acceso se borra la solicitud correspondiente (`UsuarioForm.jsx:25`).
- **No hay campo de permisos.** El rol determina el menú completo.

### 4.6 `solicitudes`

`{id, fecha}`. Personas que abrieron la plataforma sin acceso asignado (`src/modules/usuarios/Usuarios.jsx:8,12`).

### 4.7 `pedidos` — **reconstruida desde los consumidores**

| Campo | Evidencia | Confianza |
|---|---|---|
| `id` | `src/modules/pedidos/PedidosTable.jsx:11` | Alta |
| `clienteId` | `src/modules/pedidos/Pedidos.jsx:22` | Alta |
| `bodega` | `src/lib/inventory.js:32`, `PedidosTable.jsx:14` | Alta |
| `estado` | `src/lib/constants.js:5` | Alta |
| `total` | `Pedidos.jsx:26`, `PedidosTable.jsx:13` | Alta |
| `items[]` = `{sku, cant, precio, nombre}` | `src/lib/inventory.js:32`; `src/modules/devoluciones/SolicitarDevolucion.jsx:19,33` | Alta |
| `fechas{recibido, despachado, facturado, …}` | `Pedidos.jsx:21`, `Facturacion.jsx:30-31` | Alta |
| `factura{numero, fecha}` | `Facturacion.jsx:31,42` | Alta |
| `lineasDespacho[{clase, item, lote, cant}]` | `src/modules/devoluciones/DevolucionDetalle.jsx:36` + **artefacto original, aportado por Juan** | Alta — el artefacto confirma las cuatro claves |
| `nota` | **artefacto original, aportado por Juan** | Alta |
| `creadoPor` | **artefacto original, aportado por Juan** | Alta |

**Estados** (`src/lib/constants.js:4-7`): `recibido` (y el alias histórico `asignado`) → `preparacion` → `despachado` → `facturado`; más `cancelado`. `ACTIVE = [recibido, asignado, preparacion]`. `flowIdx` normaliza `asignado` → `recibido`.

**El precio se congela en la línea**: `items[].precio` se reutiliza tal cual al calcular el valor de una devolución (`SolicitarDevolucion.jsx:19`, `DevolucionDetalle.jsx:15`). Confirma el requisito de guardar el precio al momento del pedido.

### 4.8 `movimientos` — el libro mayor del inventario

`src/lib/inventory.js:49`:

`{tipo, bodega, lineas[{clase, item, lote, cant}], ref, nota, fecha, usuario}`

- `clase` ∈ `pt` (producto terminado) | `in` (insumo).
- `cant` **negativa para salidas** (`src/modules/traslados/TrasladoDetalle.jsx:18`, `src/modules/shopify/shopify.js:37`).
- 12 tipos en `src/lib/constants.js:9`: `carga_inicial`, `ajuste_manual`, `ajuste_conteo`, `despacho_pedido`, `traslado_salida`, `traslado_entrada`, `devolucion`, `produccion_entrada`, `consumo_insumos`, `entrada_insumos`, `venta_web`.
- **Nunca se actualiza ni se borra**: solo `add` (`src/lib/inventory.js:49`). Es append-only por diseño.

### 4.9 `traslados`

`src/modules/traslados/NuevoTraslado.jsx:23`: `origen`, `destino`, `items[{sku,cant}]`, `nota`, `estado`, `fechas{}`, `creadoPor`; más `lineas[]` (lotes elegidos) al despachar (`TrasladoDetalle.jsx:18`).

Estados: `pendiente` → `en_transito` → `recibido`; más `cancelado` (`src/modules/traslados/constants.js:1`).

### 4.10 `devoluciones`

`src/modules/devoluciones/SolicitarDevolucion.jsx:22`: `clienteId`, `pedidoId`, `items[{sku,precio,cant}]`, `motivo`, `nota`, `estado`, `fechas{}`, `creadoPor`.

Se le agregan: `bodega` y `valor` al aprobar (`DevolucionDetalle.jsx:18`); `recepcion{lineas[], noVendible[], por}` al recibir (`:43`); `notaCredito{numero, fecha}` al cerrar (`:60`).

Flujo de 4 pasos con responsable explícito (`src/modules/devoluciones/constants.js:3-8`):

| Paso | Estado | Quién |
|---|---|---|
| 1 Solicitud | `solicitada` | Distribuidor |
| 2 Aprobación | `aprobada` | Super admin |
| 3 Recepción | `recibida` | Bodega |
| 4 Nota crédito | `cerrada` | Facturación |

Más `rechazada` con `motivoRechazo`.

### 4.11 `producciones`

`src/modules/produccion/NuevaOrden.jsx:17`: `sku`, `cantidad`, `lote`, `nota`, `estado`, `fechas{}`, `creadoPor`.
Se agregan `cantidadReal` al terminar (`OrdenDetalle.jsx:25`), `cantidadLiberada`, `observacion`, `liberadoPor` al liberar (`:45`), `motivoRechazo` al rechazar (`:50`).

Estados (`src/modules/produccion/helpers.js:4`): `planeada` → `en_proceso` → `por_liberar` → `liberada`; más `rechazada`, `cancelada`.

> **Corrección al brief**: producción **ya está portada** (Plan, NuevaOrden, OrdenDetalle, Calidad, OpReq, helpers). No es un módulo de fase final: su modelo de datos ya está ejercido por código real.

## 5. Reglas de negocio

### 5.1 Inventario calculado, nunca almacenado

`src/lib/inventory.js:7-23` — `stockMap()` recorre **todos** los movimientos y agrega por `bodega|clase|item|lote`. Guarda también `desde` (fecha del primer ingreso) para FIFO.

- `stock(b, clase, item)` suma todos los lotes (`:29`).
- `lotes(b, clase, item)` devuelve lotes con saldo ≠ 0, **ordenados por antigüedad** (`:26-27`).
- `pick(b, clase, item, qty)` asigna FIFO y reporta `faltante` (`:38-46`).

> **P0 / L.** Recalcular desde el cero histórico es O(movimientos) en cada render. Hay un caché de una sola entrada por identidad del arreglo (`:6,9,21`), que se invalida con cualquier cambio. Con 329 pedidos históricos aún funciona; no escala a años de operación. Ver `03`.

### 5.2 Disponible = stock − reservado

`src/lib/inventory.js:30-36`:

```
reservado(b, sku) = Σ pedidos ACTIVOS de esa bodega        (items[].cant)
                  + Σ traslados PENDIENTES desde esa bodega (items[].cant)
dispB = stock(b,'pt',sku) − reservado(b, sku)
```

El parámetro `exceptPedido` permite excluir el pedido que se está editando (`:30,32`).

> **P0 / L.** Esto se evalúa **en el navegador, sobre una copia en memoria**. Dos distribuidores pueden reservar el mismo stock a la vez. Requiere transacción en servidor.

### 5.3 Precio por cliente

`src/lib/inventory.js:61-66`:

```js
precioCliente(c, sku):
  si c.precios[sku] tiene valor (≠ undefined, null, '')  → ese valor
  si no                                                   → round(pvp × (1 − descuento/100))
```

La ficha del cliente muestra las tres columnas: PVP, con descuento general, y precio especial (`src/modules/clientes/Cliente.jsx:48-51`).

Al guardar, los precios de productos **inactivos se preservan** aunque no estén en el formulario (`Cliente.jsx:41`).

> **Satisface el requisito 2** (precio especial por distribuidor) **salvo la vigencia**: no hay fechas desde/hasta, ni historial, ni moneda. Ver `04`.

### 5.4 Pedido mínimo

`clientes.pedidoMinimo` existe y se muestra (`src/modules/clientes/Cliente.jsx:23`, `Clientes.jsx:17`). El código portado no lo valida en ninguna parte, porque su único punto de aplicación es la vista `nuevo`, que no existe (§0).

**Confirmado por el artefacto original, aportado por Juan**: la validación ocurre **al enviar el carrito** — si el total del pedido es menor que `pedidoMinimo`, el envío se bloquea. En el backend pasa a validarse sobre el subtotal, dentro de la misma transacción que crea el pedido (`03 §5.3`).

> Lo demás de las tres vistas faltantes sigue sin reconstruirse: no se inventa.

### 5.5 Alertas de stock

`src/lib/inventory.js:51-59`: compara `dispB` contra `producto.stockMin[bodega]`, y `stock` de insumos en planta contra `insumo.stockMin`.

### 5.6 Producción consume empaque

`src/modules/produccion/OrdenDetalle.jsx:23-26`: al terminar, genera `consumo_insumos` por `bom × unidades reales`. **Permite dejar el empaque en negativo** y solo avisa — no bloquea.

Al liberar, genera `produccion_entrada` con el lote hacia `bodegaPlanta` (`:45`). Si se rechaza, **no entra inventario** (`:50`).

`src/modules/produccion/Calidad.jsx:16` — *"Ningún lote se puede vender hasta que calidad lo libere."*

### 5.7 Planeación

`src/modules/produccion/helpers.js:7-17` — `consumoDiario(sku)`: unidades de `despacho_pedido` + `venta_web` en los últimos 90 días, dividido por días de historia, con piso de 14 y techo de 90 días.
`enProduccion(sku)` (`:18-20`) suma órdenes `planeada`/`en_proceso`/`por_liberar`.

### 5.8 Importaciones

**Catálogo CSV** (`src/modules/catalogo/importCatalogo.js`): exige columna `Variant SKU` (`:12`); compone nombre con `Option1 Value` (`:17-18`); si el producto existe **solo actualiza `nombre` y `pvp`** (`:29`), si no, lo crea activo (`:30`).

**Pedidos Shopify** (`src/modules/shopify/shopify.js`): exige `Name` y `Lineitem sku` (`:15`); omite cancelados/`refunded`/`voided` (`:19`); descarta ya importados (`:25`); agrupa por SKU y descuenta de `bodegaWeb` por FIFO, **creando lote `SIN-LOTE` si falta stock** (`:38`).

> **P1 / S.** `SIN-LOTE` con saldo negativo es un parche. Definir política en el backend.

### 5.9 Tiempo real

No hay WebSocket ni polling: `onSnapshot` se resuelve local y sincrónicamente (`src/services/db.js:11`). **Toda la sensación de tiempo real del artefacto se perdió en la conversión.** Las badges del menú (`src/lib/access.js:40-53`) y las colas de trabajo asumen datos frescos.

> **P0 / M.** El backend necesita push real (WebSocket o SSE). Ver `03`.

## 6. Roles y navegación

`src/lib/constants.js:3` — `admin`, `distribuidor`, `bodega`, `planta`, `calidad`, `facturacion`.

`NAV` (`src/lib/access.js:19-37`) es un **menú fijo por rol**, en código:

| Rol | Vistas |
|---|---|
| admin | inicio, pedidos, inventario, kardex, traslados, devoluciones, plan, produccion, calidad, facturacion, clientes, catalogo, shopify, usuarios, config |
| distribuidor | nuevo, pedidos, devoluciones |
| bodega | preparar, traslados, devoluciones, inventario, kardex |
| planta | plan, produccion, inventario, kardex |
| calidad | calidad, produccion |
| facturacion | facturacion, pedidos, devoluciones |

`EXTRA` añade vistas de detalle alcanzables sin estar en el menú (`:38`). `ensureView` reencauza si la vista actual no corresponde al rol (`src/App.jsx:13-16`).

**Alcance por fila**, evaluado en cliente:
- Distribuidor ve solo sus pedidos: `p.clienteId === c.clienteId` (`src/modules/pedidos/Pedidos.jsx:22`).
- Bodega actúa solo sobre su bodega: `c.bodegaId === t.origen` / `t.destino` (`src/modules/traslados/TrasladoDetalle.jsx:29-30`), `d.bodega` (`DevolucionDetalle.jsx:97`).

**Suplantación**: el admin puede "ver como" otro rol o cliente (`src/components/Shell.jsx:10`, `30-35`). `ctx()` devuelve el contexto suplantado y `isRealAdmin` distingue al admin verdadero para las acciones sensibles (`src/lib/access.js:10-14`). Hay un atajo "Hacer pedido para este cliente" (`src/modules/clientes/Cliente.jsx:60`).

> **P0 / M.** La suplantación debe quedar auditada en el servidor: quién actuó, como quién, sobre qué.

## 7. Resumen de brechas

| # | Brecha | Prioridad | Esfuerzo |
|---|---|---|---|
| 1 | Validación y permisos solo en el navegador | P0 | L |
| 2 | Sin transacciones: doble venta del mismo stock | P0 | M |
| 3 | Autenticación de demostración, contraseñas en claro | P0 | M |
| 4 | `nuevo`, `pedido`, `preparar` sin portar | P0 | L |
| 5 | Sin tiempo real tras la conversión | P0 | M |
| 6 | Inventario recalculado desde el origen en cada render | P0 | L |
| 7 | Permisos fijos por rol: no hay granularidad | P1 | M |
| 8 | Un solo superadmin, por bandera en código | P1 | S |
| 9 | Precios por cliente sin vigencia ni historial | P1 | M |
| 10 | Carga completa de 11 colecciones al iniciar | P1 | M |
| 11 | `pedidoMinimo` definido pero nunca validado | P1 | S |
| 12 | `bodegas` embebido en `config/general` | P1 | S |
| 13 | Idempotencia de Shopify por arreglo recortado a 8000 | P1 | S |
| 14 | Textos de la era artefacto en la interfaz | P2 | S |
| 15 | `SIN-LOTE` negativo al importar ventas web | P2 | S |
| 16 | Empaque puede quedar negativo sin bloqueo | P2 | S |
