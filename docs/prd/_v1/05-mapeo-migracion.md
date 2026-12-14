# 05 — Mapeo campo a campo

Leyenda: **≡** equivalente directo · **⇄** transformar · **✖** sin equivalente en applogistica · **🗑** no se migra

Regla rectora: **applogistica manda.** Lo que exista en `distribuidores` y no tenga lugar en el modelo nuevo **no se agrega**: se anota como decisión pendiente en `08`.

---

## 1. `distribuidores` → `clientes` + `usuarios`

El cambio estructural más importante: un documento se parte en dos (`02 §5.6`).

### → `clientes`

| Antiguo | Nuevo | | Nota |
|---|---|---|---|
| `nombre` | `clientes.nombre` | ≡ | |
| `correo_electronico` | `clientes.email` | ≡ | También va al usuario |
| `phone` | `clientes.telefono` | ≡ | |
| `pais` | `clientes.pais` | ⇄ | Texto libre → ISO-3166 alfa-2 ("Venezuela"→VE) |
| `cdi` | `clientes.bodega_id` | ⇄ | `medellin`/`guarne` → ids de bodega nuevos |
| `minimo_compra` | `clientes.pedido_minimo` | ≡ | Solo 1 de 35 lo tiene |
| `estado` | `clientes.activo` | ⇄ | `activo`/`Activo`→`true`, `inactivo`→`false` (`02 §5.5`) |
| `tipo_precio` | — | ⇄ | **Se disuelve**: define moneda y si lleva IVA. Ver §1.1 |
| `unidades_individuales` | — | ✖ | Múltiplos de 6/12 por categoría. **Decisión D1** |
| `lista_precio_especial` | `cliente_listas` | ⇄ | Bandera del parche → asignación real |
| `id` (`U0xx`) | `clientes.id_legado` | ⇄ | Se conserva para trazar |
| `admin_id` | — | 🗑 | Multi-tenancy que nunca se usó (un solo admin real) |
| `hashed_password` | `usuarios.password_hash` | ⇄ | Va al usuario, no al cliente |
| `fecha_ultimo_acceso` | `usuarios.ultimo_acceso` | ⇄ | Idem |
| — | `clientes.tipo` | ✖ | **Nuevo, obligatorio.** No existe equivalente: ver §1.2 |
| — | `clientes.nit` | ✖ | **No existe en el modelo antiguo.** Bloquea Siigo (`07`) |
| — | `clientes.ciudad`, `direccion`, `contacto` | ✖ | La dirección vive en el pedido, no en el cliente |
| — | `clientes.descuento_pct` | ✖ | El modelo antiguo no tiene descuento sobre PVP |
| — | `clientes.moneda` | ⇄ | Derivada de `tipo_precio`: ver §1.1 |

#### 1.1 `tipo_precio` se disuelve en tres cosas

| `tipo_precio` | `moneda` | IVA | Lista de precio |
|---|---|---|---|
| `con_iva` (23) | COP | incluido | `LP-NACIONAL-CON-IVA` |
| `sin_iva` (1) | COP | excluido | `LP-NACIONAL-SIN-IVA` |
| `sin_iva_internacional` (11) | **USD** | excluido | `LP-INTERNACIONAL` |

En applogistica el IVA es atributo del **producto** (`productos.ivaPct`, `03 §3.1`), no del cliente. Lo que era una columna de precio pasa a ser una lista (`04 §B2`).

#### 1.2 `clientes.tipo` no se puede derivar

applogistica exige uno de: Distribuidor, Peluquería o salón, Centro de experiencia, Tienda (`src/lib/constants.js:8`). El modelo antiguo solo distingue nacional/internacional, que es **geografía, no tipo de negocio**.

→ Migrar todos como `Distribuidor` y que Operaciones corrija a mano. **Decisión D2.**

### → `usuarios`

| Antiguo | Nuevo | | Nota |
|---|---|---|---|
| `correo_electronico` | `usuarios.email` | ≡ | Clave de identidad |
| `hashed_password` | `usuarios.password_hash` | ⚠️ | **bcrypt de passlib.** Verificar compatibilidad antes de migrar; si no, forzar restablecimiento |
| `nombre` | `usuarios.nombre` | ≡ | |
| `rol` | `usuarios.rol_id` | ⇄ | Ver §1.3 |
| `cdi` | `usuario_alcance(bodega)` | ⇄ | |
| — | `usuarios.cliente_id` | ⇄ | Apunta al cliente recién creado |
| `estado` | `usuarios.activo` | ⇄ | Igual que arriba |

#### 1.3 Roles

| Antiguo | Nuevo | Nota |
|---|---|---|
| `distribuidor_nacional` (22) | `distribuidor` | La nacionalidad pasa a `pais` + lista |
| `distribuidor_internacional` (11) | `distribuidor` | Idem |
| `distribuidor` (2) | `distribuidor` | Rol legado fuera de la lista válida (`02 §5.5`) |
| `bodega` | `bodega` | ≡ |
| `produccion` | `planta` | ⇄ Renombrado |
| `facturacion` | `facturacion` | ≡ |
| `Admin` | `admin` + `es_superadmin` | Los 3 admin pasan a superadmin (`04 §A4`) |
| — | `calidad` | ✖ No existe en el modelo antiguo |

## 2. `productos` → `productos`

| Antiguo | Nuevo | | Nota |
|---|---|---|---|
| `id` (`P0xx`) | `productos.sku` | ⚠️ | **Conflicto.** Ver §2.1 |
| `nombre` | `productos.nombre` | ≡ | |
| `categoria` | `productos.linea` | ⇄ | USO SALON / SPECIAL / MEN / ACCESORIOS |
| `precios.con_iva_colombia` | `productos.pvp` | ⇄ | Es el precio al público |
| `precios.sin_iva_colombia` | `lista_precio_items` | ⇄ | → `LP-NACIONAL-SIN-IVA` |
| `precios.internacional` | `lista_precio_items` | ⇄ | → `LP-INTERNACIONAL`, moneda USD |
| `precios.fecha_actualizacion` | `listas_precio.vigente_desde` | ⇄ | |
| `stock.{medellin,guarne}` | `movimientos` `carga_inicial` | ⇄ | **Saldo → asiento.** Ver `06 §4` |
| `activo` | `productos.activo` | ≡ | |
| `margenes.descuento` | — | ✖ | **Decisión D3** |
| `margenes.tipo_codigo` | — | ✖ | Significado desconocido. **Decisión D3** |
| `precio_internacional` (suelto) | — | 🗑 | Duplica `precios.internacional` |
| `admin_id` | — | 🗑 | |
| `creado_en`, `actualizado_en` | ≡ | ≡ | |
| — | `productos.presentacion` | ✖ | Está dentro del nombre ("250 ML"). Extraer con revisión manual |
| — | `productos.bom` | ✖ | No hay fórmula de materiales |
| — | `productos.stock_min` | ✖ | No hay mínimos |
| — | `peso_neto_g`, `peso_bruto_g`, `codigo_siigo`, `iva_pct`, `unidad` | ✖ | **Bloquean Siigo** (`07`) |

#### 2.1 El SKU

applogistica exige que el SKU **sea igual al de Shopify** (`src/modules/catalogo/ProductoForm.jsx:18`) y es inmutable. Los ids antiguos son `P001…P034`, secuenciales internos, casi con seguridad distintos de los de Shopify.

→ **No migrar `P0xx` como SKU.** Importar el catálogo desde el CSV de Shopify (`src/modules/catalogo/importCatalogo.js`) y construir una tabla puente `P0xx → SKU real`, usada para traducir el histórico de pedidos. **Decisión D4, bloqueante para el paso 2 de `06`.**

## 3. `purchase_orders` + `pedidos` → `pedidos`

Dos colecciones, una tabla (`02 §5.4`).

| Antiguo | Nuevo | | Nota |
|---|---|---|---|
| `id` (`OC-…`) | `pedidos.id` | ≡ | Se conserva el identificador |
| `distribuidor_id` | `pedidos.cliente_id` | ⇄ | Por la tabla puente de §1 |
| `distribuidor_nombre`, `_phone` | — | 🗑 | Denormalización; sale del cliente |
| `estado` | `pedidos.estado` | ⇄ | Ver §3.1 |
| `fecha` | `pedidos.fechas.recibido` | ⇄ | |
| `fecha_procesado` | `pedidos.fechas.despachado` | ⇄ | |
| `direccion` | `pedidos.direccion_entrega` | ≡ | |
| `notas` | `pedidos.nota` | ≡ | |
| `notas_procesamiento` | `pedidos.nota_despacho` | ≡ | |
| `subtotal`, `iva`, `total` | ≡ | ⚠️ | **Recalcular y comparar**, no copiar a ciegas (`02 §5.2`) |
| `tipo_precio` | `pedidos.moneda` | ⇄ | `sin_iva_internacional` → USD; resto COP |
| `bodega_procesadora` | `pedidos.bodega_id` | ⇄ | |
| `procesado_por` | `pedidos.despachado_por` | ⇄ | |
| `productos[].id` | `pedido_items.sku` | ⚠️ | Vía tabla puente (§2.1) |
| `productos[].cantidad` | `pedido_items.cant` | ≡ | |
| `productos[].cantidad_solicitada` | `pedido_items.cant_solicitada` | ≡ | |
| `productos[].precio` | `pedido_items.precio` | ≡ | Congelado, tal cual quedó |
| `productos[].nombre` | `pedido_items.nombre_snapshot` | ≡ | |
| `productos[].precio_sin_iva`, `iva_unitario`, `total` | — | 🗑 | Derivables |
| `lista_precio_especial`, `moneda` | `pedido_items.lista_precio_id` | ⇄ | Del parche |
| — | `pedido_despacho` (lotes) | ✖ | **No hay lotes.** Histórico sin trazabilidad |

#### 3.1 Estados

| Antiguo | Nuevo |
|---|---|
| `Orden de compra creada` (24) | `recibido` |
| `Pedido creado` (130 en pedidos, 233 en OC) | `preparacion` |
| `Procesando` (45) | `preparacion` |
| `facturado` (153) | `facturado` |
| `en camino` | `despachado` |

**Las 24 órdenes nunca procesadas** entran como `recibido`. Son pedidos reales que el cliente no veía (`02 §4.1`). **Decisión D5**: ¿migrar como pendientes o cerrarlas antes del corte?

## 4. Lo que no se migra

| Qué | Por qué |
|---|---|
| `productos_backup_stock_antes_update` | Respaldo manual abandonado (`02 §5.11`) |
| `admin_id` en todas las colecciones | Multi-tenancy sin uso |
| `margenes.*` | Sin equivalente y sin semántica clara |
| `precio_internacional` suelto | Duplicado |
| `productos[].precio_sin_iva`, `iva_unitario`, `total` | Derivables del precio y la cantidad |
| `distribuidor_nombre`, `distribuidor_phone` en pedidos | Denormalización |
| Todo el **código** de `distribuidores` | Se reescribe |
| Plantillas HTML de correo | Se rehacen |
| `config/shopify.importados` | No existe en el modelo antiguo; arranca vacío |

## 5. Lo que applogistica necesita y el modelo antiguo no tiene

Ordenado por lo que más bloquea:

| Campo | Para qué | Cómo se obtiene |
|---|---|---|
| `productos.sku` real | Todo el catálogo | CSV de Shopify (**D4**) |
| `clientes.nit` | Facturar en Siigo | Carga manual de Operaciones |
| `clientes.tipo` | Obligatorio en la ficha | Revisión manual (**D2**) |
| `clientes.direccion`, `ciudad`, `contacto` | Despacho y factura | Del último pedido de cada cliente, **o** carga manual |
| `productos.bom` | Producción | Carga manual de Planta |
| `productos.stock_min` | Alertas y plan | Carga manual |
| Lotes | Trazabilidad | Imposible retroactivo: se arranca con `L-INICIAL` (`06 §4`) |
| `insumos` | Empaque | Carga manual |
| `peso_neto_g`, `peso_bruto_g`, `iva_pct`, `codigo_siigo` | Siigo | Carga manual (`07`) |
| Rol `calidad` | Liberación de lotes | Nuevo |

**Ninguno de estos se puede resolver migrando.** Todos requieren una carga de datos que alguien debe preparar — es el camino crítico real del proyecto, no el código.
