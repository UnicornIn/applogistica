# 05 — Mapeo campo a campo

Leyenda: **≡** equivalente directo · **⇄** transformar · **✖** sin equivalente en applogistica · **🗑** no se migra

Regla rectora: **applogistica manda.** Lo que exista en `distribuidores` y no tenga lugar en el modelo nuevo **no se agrega**: se anota como decisión pendiente.

Todos los conteos de este documento salen de consultas de solo lectura contra producción, 2026-10-21 (`09`, Parte D).

---

## 1. `distribuidores` → `clientes` + `usuarios`

Un documento se parte en dos (`02 §5.6`).

### → `clientes`

| Antiguo | Nuevo | | Nota |
|---|---|---|---|
| `nombre` | `clientes.nombre` | ≡ | |
| `correo_electronico` | `clientes.email` | ≡ | También va al usuario |
| `phone` | `clientes.telefono` | ≡ | |
| `pais` | `clientes.pais` | ⇄ | Texto libre → ISO-3166 alfa-2 |
| `cdi` | `clientes.bodegaId` | ⇄ | `medellin`/`guarne` → ids de bodega nuevos |
| `minimo_compra` | `clientes.pedidoMinimo` | ≡ | Solo 1 de 35 lo tiene |
| `estado` | `clientes.activo` | ⇄ | `activo`/`Activo`→`true`, `inactivo`→`false` |
| `tipo_precio` | `clientes.moneda` + `aplicaIva` + lista | ⇄ | Ver §1.1 |
| `unidades_individuales` | — | ✖ | **DECISIÓN PENDIENTE N2** |
| `lista_precio_especial` | `clienteListas` | ⇄ | Bandera del parche → asignación real |
| `id` (`U0xx`) | `clientes.idLegado` | ⇄ | Se conserva para trazar |
| `admin_id` | — | 🗑 | Multi-tenancy que nunca se usó |
| `hashed_password` | `usuarios.passwordHash` | ⇄ | Al usuario, no al cliente |
| `fecha_ultimo_acceso` | `usuarios.ultimoAcceso` | ⇄ | Idem |
| — | `clientes.tipo` | ✖ | **DECISIÓN PENDIENTE N3** |
| — | `clientes.nit` | ✖ | **No existe.** Bloquea Siigo |
| — | `clientes.ciudad`, `direccion`, `contacto` | ✖ | La dirección vive en el pedido |
| — | `clientes.descuentoPct` | ✖ | El modelo antiguo no tiene descuento sobre PVP |

#### 1.1 `tipo_precio` se disuelve — corregido con datos reales

> **Corrige el PRD v1**, que decía que `con_iva` significaba "IVA incluido". **Es al revés**, y además los nombres de las columnas del catálogo están invertidos.

Evidencia (`09` D1, D1b, D1c):

```
P002: precios.con_iva_colombia = 35.750     ← precio BASE, sin IVA
      precios.sin_iva_colombia = 42.543     ← 35.750 × 1.19, es el precio CON IVA

La inversión se cumple en 9 productos. En los otros 14 ambas columnas son
IGUALES (p. ej. P016 = 103.000 en las dos), así que no distinguen nada.

Líneas de pedido con tipo_precio="con_iva" e iva_unitario > 0: 2.495 de 2.524
Líneas con tipo_precio="sin_iva" o "sin_iva_internacional" con IVA:  0
Primer pedido con IVA aplicado: OC-20250903015240, 2025-09-03
```

Lectura: **`tipo_precio: "con_iva"` significa "a este cliente se le SUMA el 19%"**, y el backend lo suma sobre `precios.con_iva_colombia`, que pese a su nombre es la base sin IVA (`distribuidores/Backend/app/orders/routes.py:112-118`). Antes del 2025-09-03 no se sumaba nada.

| `tipo_precio` | n | `moneda` | `aplicaIva` | Lista |
|---|---|---|---|---|
| `con_iva` | 23 | COP | `true` | `LP-NACIONAL` |
| `sin_iva` | 1 | COP | `false` | `LP-NACIONAL` |
| `sin_iva_internacional` | 11 | USD | `false` | `LP-INTERNACIONAL` |

**El IVA pasa a ser atributo del producto** (`productos.ivaPct`, `03 §4.1`), y `clientes.aplicaIva` decide si se cobra. Eso cubre exportación y el cliente exento, que en el modelo v1 se quedaban sin forma de expresarse.

**N4 — de dónde sale `productos.pvp` — resuelta por el cambio de alcance.** Sin Shopify no hay precio de la web que traer.

`pvp` solo se usa como **respaldo** cuando el cliente no tiene lista de precios (`04 §B3`, paso 2). Como la migración asigna lista a **todos** los clientes (§1.1), ese respaldo nunca se dispara.

→ Se migra `pvp = precios.sin_iva_colombia` (el valor de distribuidor con IVA, el más cercano a un precio de referencia) y se deja `descuentoPct = 0`. Cuando entre la tienda web, el PVP real llega con el catálogo de Shopify.

#### 1.2 `clientes.tipo` — DECISIÓN PENDIENTE N3

applogistica exige uno de: Distribuidor, Peluquería o salón, Centro de experiencia, Tienda (`src/lib/constants.js:8`). El modelo antiguo solo distingue nacional/internacional, que es **geografía, no tipo de negocio**.

| Opción | Consecuencia |
|---|---|
| **A (recomendada)** Migrar todos como `Distribuidor` y que Operaciones corrija | 12 clientes activos a revisar; el resto está inactivo y puede esperar |
| B Bloquear la migración hasta tener la clasificación | Retrasa el corte por un dato cosmético |

*Decide: Operaciones.*

#### 1.3 `unidades_individuales` — DECISIÓN PENDIENTE N2

Regla de múltiplos: 6 para categoría MEN, 12 para SPECIAL (`distribuidores/Frontend/src/pages/distribuidor/nuevo-pedido.tsx:153-158`). Hoy se valida **solo en el navegador** y applogistica no tiene nada equivalente.

| Opción | Consecuencia |
|---|---|
| **A (recomendada)** Conservarla como `clientes.multiplosPorLinea: {MEN: 6, SPECIAL: 12}`, validada en el servidor al crear el pedido | Campo nuevo fuera del modelo de applogistica; hay que justificarlo |
| B Descartarla | 32 de 35 distribuidores la tienen activa; probablemente responde a cómo viene empacado el producto |

*Decide: Operaciones.* Si se conserva, es el único campo que se agrega a applogistica por venir del modelo viejo.

### → `usuarios`

| Antiguo | Nuevo | | Nota |
|---|---|---|---|
| `correo_electronico` | `usuarios.email` | ≡ | Clave de identidad |
| `hashed_password` | `usuarios.passwordHash` | ≡ | **bcrypt `$2b$` en los 45 documentos** (`09` D5): se aceptan tal cual y se re-hashean a argon2id en el primer ingreso (`03 §6`) |
| `nombre` | `usuarios.nombre` | ≡ | |
| `rol` | `usuarios.rolId` | ⇄ | Ver §1.4 |
| `cdi` | `usuarios.alcance.bodegas[]` | ⇄ | |
| — | `usuarios.alcance.clientes[]` | ⇄ | El cliente recién creado |
| `estado` | `usuarios.activo` | ⇄ | Igual que arriba |

#### 1.4 Roles

| Antiguo | n | Nuevo |
|---|---|---|
| `distribuidor_nacional` | 22 | `distribuidor` |
| `distribuidor_internacional` | 11 | `distribuidor` |
| `distribuidor` (legado) | 2 | `distribuidor` |
| `bodega` | 2 | `bodega` |
| `produccion` | 3 | `planta` |
| `facturacion` | 2 | `facturacion` |
| `Admin` | 3 | `admin` + `esSuperadmin: true` |
| — | — | `calidad` ✖ no existe en el modelo antiguo |

## 2. `productos` → `productos`

| Antiguo | Nuevo | | Nota |
|---|---|---|---|
| `id` (`P0xx`) | `productos._id` (= SKU) | ≡ | Directo: la tienda web sale del MVP (§2.1) |
| `nombre` | `productos.nombre` | ≡ | |
| `categoria` | `productos.linea` | ⇄ | USO SALON / SPECIAL / MEN / ACCESORIOS |
| `precios.con_iva_colombia` | `listasPrecio["LP-NACIONAL"].items[].precio` | ⇄ | Es la base **sin** IVA (§1.1) |
| `precios.sin_iva_colombia` | — | 🗑 | Derivable: base × 1.19 |
| `precios.internacional` | `listasPrecio["LP-INTERNACIONAL"]` | ⇄ | Moneda USD |
| `precios.fecha_actualizacion` | `listasPrecio.vigenteDesde` | ⇄ | |
| `stock.{medellin,guarne}` | `movimientos` `carga_inicial` | ⇄ | Saldo → asiento (`06 §4`) |
| `activo` | `productos.activo` | ≡ | |
| `precios.sin_iva_colombia` | `productos.pvp` | ⇄ | Solo como referencia: nunca se usa de respaldo (§1.1) |
| — | `productos.ivaPct` | ✖ | Nuevo: 19 por omisión, revisar exentos |
| `margenes.descuento` | — | ✖ | **DECISIÓN PENDIENTE N5** |
| `margenes.tipo_codigo` | — | ✖ | Significado desconocido. Idem N5 |
| `precio_internacional` (suelto) | — | 🗑 | Duplica `precios.internacional` |
| `admin_id` | — | 🗑 | |
| — | `productos.presentacion` | ✖ | Está dentro del nombre ("250 ML"); extraer con revisión manual |
| — | `productos.bom`, `stockMin` | ✖ | Carga manual de Planta |
| — | `pesoNetoG`, `pesoBrutoG`, `codigoSiigo`, `unidad` | ✖ | Bloquean Siigo (`07`) |

### 2.1 El SKU y los productos huérfanos

> **Cambio de alcance (2026-10-21): la tienda web sale del MVP.** Eso simplifica mucho esta sección.

El SKU debía coincidir con el de Shopify (`src/modules/catalogo/ProductoForm.jsx:18`). Verificado: **ese requisito solo existe por Shopify.** Los únicos puntos que dependen del formato son `src/modules/catalogo/importCatalogo.js:12,16` (exige la columna `Variant SKU`) y la etiqueta del formulario. Todo lo demás —`src/lib/inventory.js:32-33`, `DevolucionDetalle.jsx`, `Catalogo.jsx`— trata el SKU como **clave opaca** y solo compara igualdad.

→ **Los ids actuales `P0xx` pasan a ser los SKU.** `safeId("P002")` devuelve `"P002"`, así que son válidos tal cual.

Esto elimina de un golpe:
- El CSV de Shopify como prerrequisito bloqueante.
- La tabla puente `productoLegado`: ya no hace falta traducir nada.
- La decisión N4 sobre el origen del `pvp`.

**Cuando Shopify entre, más adelante**: no se renombra `_id` (es inmutable en Mongo; habría que borrar e insertar). Se agrega un campo **`skuShopify`** indexado aparte, y la importación cruza por ahí. Es más limpio que renombrar y no toca el histórico.

Datos reales (`09` D4):

```
productos en catálogo actual      : 23
ids distintos usados en pedidos   : 32
HUÉRFANOS (usados, ya no existen) : 10
```

| id | usos | ¿en el respaldo? | último uso | nombre |
|---|---|---|---|---|
| P006 | 203 | sí | 2026-08-10 | ACEITE 30 ML |
| P035 | 98 | **no** | 2026-10-05 | Detangler |
| P015 | 67 | sí | 2026-08-07 | GORRO DE UN LADO SATIN GRANDE |
| P014 | 39 | sí | 2026-08-04 | GORRO TOALLA DE MICROFIBRA |
| P020 | 39 | sí | 2026-10-05 | FRAGANCIA |
| P011 | 22 | sí | 2025-12-03 | RIZOPROTECTORES |
| P027 | 12 | sí | 2025-12-03 | CEPILLO CURLY MASTER |
| P012 | 7 | sí | 2025-12-03 | KIT VIAJERO |
| P036 | 6 | **no** | 2026-08-08 | Rizo Protector |
| P013 | 1 | **no** | 2025-04-02 | GORRO DE UN LADO SATIN PEQUEÑO |

> El respaldo `productos_backup_stock_antes_update` (29 documentos) cubre 7 de los 10. Los otros 3 existen **solo** dentro de las líneas de pedido, que sí llevan `nombre`.

**Plan simplificado**:

1. Migrar los 23 productos del catálogo tal cual, con `_id` = `P0xx`.
2. Para los 10 huérfanos, crear productos con `activo: false, legado: true` y el mismo `_id`, con `nombre` del respaldo o, si no está, de la línea de pedido más reciente. No llevan precio ni stock mínimo: existen para que el histórico resuelva.

```js
{ _id: "P006", nombre: "ACEITE 30 ML", activo: false, legado: true,
  pvp: Decimal128("0"), ivaPct: Decimal128("19") }
```

Sin el paso 2, 494 líneas de pedido histórico quedarían sin producto. **Ya no hace falta tabla puente**: el id del pedido histórico y el del producto son el mismo.

## 3. `purchase_orders` + `pedidos` → `pedidos`

Dos colecciones, una sola entidad (`02 §5.4`).

> **Corrige los conteos del PRD v1**, que no sumaban. Cifras reales (`09` D2, D2b):

```
purchase_orders : 254   = 234 "Pedido creado" + 20 "Orden de compra creada"
pedidos         : 329   = 153 "facturado" + 131 "Pedido creado" + 45 "Procesando"
ids en común    : 234
solo en pedidos :  95   (ids con prefijo PED-, anteriores a purchase_orders)
PEDIDOS ÚNICOS  : 349
```

### Campos

| Antiguo | Nuevo | | Nota |
|---|---|---|---|
| `id` | `pedidos._id` | ≡ | `OC-…` o `PED-…`, ya únicos |
| `distribuidor_id` | `pedidos.clienteId` | ⇄ | Por la tabla puente de §1 |
| `distribuidor_nombre`, `_phone` | — | 🗑 | Denormalización |
| `estado` | `pedidos.estado` + `estadoPago` | ⇄ | Ver §3.1 |
| `fecha` | `pedidos.fechas.recibido` | ⇄ | |
| `fecha_procesado` | `pedidos.fechas.despachado` | ⇄ | |
| `direccion` | `pedidos.direccionEntrega` | ≡ | |
| `notas` | `pedidos.nota` | ≡ | |
| `notas_procesamiento` | `pedidos.notaDespacho` | ≡ | |
| `subtotal`, `iva`, `total` | ≡ | ⚠️ | Ver §3.2 |
| `tipo_precio` | `pedidos.moneda` | ⇄ | `sin_iva_internacional` → USD; resto COP |
| `bodega_procesadora` | `pedidos.bodegaId` | ⇄ | |
| `procesado_por` | `pedidos.despachadoPor` | ⇄ | |
| `productos[].id` | `pedidos.items[].sku` | ≡ | Mismo id, sin traducción (§2.1) |
| `productos[].cantidad` | `items[].cant` | ≡ | |
| `productos[].cantidad_solicitada` | `items[].cantSolicitada` | ≡ | |
| `productos[].precio` | `items[].precio` | ≡ | Congelado tal cual quedó |
| `productos[].iva_unitario` | `items[].ivaUnitario` | ≡ | **Se conserva**: es la única prueba del IVA realmente cobrado |
| — | `items[].ivaPct` | ⇄ | Derivado: `iva_unitario / precio_sin_iva × 100`, redondeado; 0 si no hubo IVA |
| `productos[].nombre` | `items[].nombreSnapshot` | ≡ | |
| `productos[].precio_sin_iva`, `total` | — | 🗑 | Derivables |
| `lista_precio_especial`, `moneda` | `items[].listaPrecioId` | ⇄ | Del parche |
| — | `pedidos.despacho[]` (lotes) | ✖ | **No hay lotes** en el histórico |

### 3.1 Estados — corregido con datos reales

> **Corrige el PRD v1**, que mandaba "Pedido creado" y "Procesando" a `preparacion`. Eso habría puesto ~175 pedidos en la cola de bodega **y habría reservado stock que ya se descontó.**

Evidencia (`09` D3):

```
purchase_orders "Pedido creado"           234 → los 234 con procesado_por, fecha_procesado y bodega_procesadora
purchase_orders "Orden de compra creada"   20 → NINGUNO tiene datos de procesamiento
pedidos "Pedido creado"                   131 → los 131 procesados
pedidos "facturado"                       153 → solo 103 procesados; 50 sin datos (abr–ago 2025)
pedidos "Procesando"                       45 → NINGUNO procesado
```

**"Procesando" no significa "en preparación": significa que nunca pasó por bodega.** Son pedidos antiguos que quedaron a medias.

**Regla de oro: ningún pedido migrado puede quedar en estado activo.** Un pedido en `recibido` o `preparacion` reserva stock (`03 §4.3`), y el saldo inicial del `carga_inicial` ya refleja el resultado de toda la operación histórica. Dejarlos activos descontaría dos veces.

| Antiguo | n | `estado` | `estadoPago` |
|---|---|---|---|
| `facturado` | 153 | `entregado` | `legado` |
| `Pedido creado` (con datos de despacho) | 234 + 131 | `entregado` | `legado` |
| `Procesando` (sin datos de despacho) | 45 | **DECISIÓN PENDIENTE N6** | `legado` |
| `Orden de compra creada` | 20 | **DECISIÓN PENDIENTE N6** | `legado` |

`estadoPago: "legado"` significa **"no se conoce la cartera de este pedido"**. Es indispensable porque:

- `pedidos` **no tiene ningún campo de factura**: ni `factura`, ni `numero_factura`, ni `saldo` (`09` D3b). Los 153 "facturado" no traen número ni saldo.
- Mandarlos a `facturado` los metería en la cartera con saldo desconocido y contaminaría cualquier informe de cobro.

Los pedidos `legado` quedan fuera de las colas de facturación y de los informes de cartera hasta que alguien los concilie a mano.

**DECISIÓN PENDIENTE N6 — los 65 pedidos sin despachar** (45 "Procesando" + 20 "Orden de compra creada").

| Opción | Consecuencia |
|---|---|
| **A (recomendada)** Resolverlos en la plataforma vieja antes del corte: despachar o cancelar | Entran como `entregado` o `cancelado`, limpios. Trabajo de Operaciones, un rato |
| B Migrarlos como `cancelado` + `legado` | Rápido, pero cancela pedidos que quizá siguen vivos |
| C Migrarlos como `recibido` | **Reservarían stock que no existe** y aparecerían en la cola de bodega |

*Decide: Operaciones.* La opción C es la del PRD v1 y es la que hay que evitar.

### 3.2 Totales — conciliación corregida

> **Corrige el PRD v1**, que recalculaba `Σ(precio × cant)` y lo comparaba contra el total guardado. Eso compara peras con manzanas: el total antiguo **sí incluye IVA** cuando el cliente es `con_iva` (176 de 329 pedidos tienen `iva > 0`).

Comparación correcta, por pedido:

```
subtotalCalc = Σ( precio × cant )                      ← sin IVA
ivaCalc      = Σ( iva_unitario × cant )
totalCalc    = subtotalCalc + ivaCalc

se comparan por separado contra subtotal, iva y total guardados
```

Diferencias esperadas y aceptables:

- **Redondeo del front**: el navegador enviaba `Math.round(precio)` (`02 §5.2`), así que hay centavos perdidos.
- **Pedidos anteriores al 2025-09-03**: `tipo_precio: "con_iva"` pero `iva = 0`, porque la función aún no sumaba IVA (`09` D1d). **No es un error de migración**: es lo que pasó.

El informe del paso 6 los lista en tres cubos: *cuadra*, *difiere por redondeo* (< 1 unidad de moneda por línea) y *difiere por otra razón*. Solo el tercero se revisa a mano.

## 4. Lo que no se migra

| Qué | Por qué |
|---|---|
| `productos_backup_stock_antes_update` | Respaldo manual abandonado; se usa solo para recuperar nombres de huérfanos (§2.1) |
| `admin_id` en todas las colecciones | Multi-tenancy sin uso |
| `margenes.*` | **DECISIÓN PENDIENTE N5**: sin equivalente y sin semántica conocida |
| `precio_internacional` suelto | Duplicado |
| `precios.sin_iva_colombia` | Derivable: base × 1.19 |
| `productos[].precio_sin_iva`, `total` | Derivables |
| `distribuidor_nombre`, `distribuidor_phone` | Denormalización |
| Todo el **código** de `distribuidores` | Se reescribe |
| Plantillas HTML de correo | Se rehacen |

## 5. Lo que applogistica necesita y el modelo antiguo no tiene

| Campo | Para qué | Cómo se obtiene |
|---|---|---|
| `productos.pvp` real | Precio al público | Llega con la tienda web; en el MVP se usa `sin_iva_colombia` |
| `productos.skuShopify` | Cruce con la tienda web | Llega con la tienda web (N11) |
| `clientes.nit` | Facturar en Siigo | Carga manual |
| `clientes.tipo` | Obligatorio en la ficha | Revisión manual (N3) |
| `clientes.direccion`, `ciudad`, `contacto` | Despacho y factura | Del último pedido, o carga manual |
| `productos.bom`, `stockMin` | Producción y alertas | Carga manual de Planta |
| Lotes | Trazabilidad | Imposible retroactivo: `L-INICIAL` (`06 §4`) |
| `insumos` | Empaque | Carga manual |
| `pesoNetoG`, `pesoBrutoG`, `ivaPct`, `codigoSiigo` | Siigo | Carga manual (`07`) |
| Rol `calidad` | Liberación de lotes | Nuevo |

**Ninguno se resuelve migrando.** Es el camino crítico real del proyecto.
