# 09 — Registro de cambios

Revisión cruzada del PRD v1. Una fila por punto. Originales en `_v1/`.

Verificaciones de datos: solo lectura contra `DatabaseInvetary`, 2026-10-21.

---

## Parte D — Verificaciones con datos reales

*Se hicieron primero porque sus resultados cambian A5, A7, A9 y B6.*

| # | ¿Confirmado? | Evidencia | Decisión | Archivos |
|---|---|---|---|---|
| **D1** | **Sí, y peor de lo esperado** | `precios.sin_iva_colombia` = `con_iva_colombia` × 1.19 en 9 productos (P002: 35.750 → 42.543). En los otros 14 ambas columnas son **iguales**. 2.495 de 2.524 líneas `con_iva` llevan `iva_unitario > 0`; 0 en `sin_iva` y `sin_iva_internacional`. Primer pedido con IVA: `OC-20250903015240`, **2025-09-03** | **Los nombres están invertidos**: `con_iva_colombia` es la base sin IVA. `tipo_precio: "con_iva"` significa "se le suma IVA". Antes de sept-2025 no se cobraba a nadie | `02`, `05`, `06` |
| **D2** | **Sí** | `purchase_orders` 254 = 234 + 20. `pedidos` 329 = 153 + 131 + 45. Ningún documento sin `estado` | Conteos corregidos en todo el PRD | `02`, `05`, `06`, `08` |
| **D3** | **Sí, revelador** | "Pedido creado" (234 y 131): **todos** con `procesado_por`, `fecha_procesado`, `bodega_procesadora`. "Orden de compra creada" (20) y **"Procesando" (45): ninguno**. "facturado" (153): solo 103 | **"Procesando" significa que nunca pasó por bodega.** Son 65 pedidos sin despachar | `02`, `05` |
| **D3b** | **Sí** | La colección `pedidos` no tiene `factura`, `numero_factura`, `factura_numero`, `saldo` ni `abonos` | Nace `estadoPago: "legado"`: lo migrado no entra a la cartera | `05`, `07` |
| **D4** | **Sí** | 23 productos en catálogo, 32 ids usados en pedidos, **10 huérfanos** (494 líneas). P006 "ACEITE 30 ML" 203 usos; P035 "Detangler" 98 usos hasta 2026-10-05. El respaldo cubre 7 de 10; P013, P035 y P036 solo existen en las líneas | `productoLegado` + productos `legado: true` reconstruidos del respaldo o de la línea más reciente | `05`, `06`, `08` |
| **D5** | **Sí** | Los 45 hashes empiezan en `$2b$` (bcrypt estándar) | **Deja de ser bloqueante**: se aceptan tal cual y se re-hashean a argon2id en el primer ingreso | `03`, `05`, `06` |
| **D2b** | *(extra)* | 234 ids aparecen en ambas colecciones; 20 solo en `purchase_orders`; 95 solo en `pedidos` (prefijo `PED-`) | **349 pedidos únicos**, no 583 | `02`, `05`, `06` |

---

## Parte A — Fallas de diseño

| # | ¿Confirmado? | Evidencia | Decisión | Archivos |
|---|---|---|---|---|
| **A1** | **Sí, los cuatro puntos** | `_v1/03 §3.3`: el esquema de `saldos` no tenía campo `reservado`; `§4.3` hacía `$inc: {reservado}` sobre un campo inexistente y condicionaba con `cant >= cant`, ignorando lo ya reservado; `saldos` era por lote y la reserva por SKU; no había liberación en ningún evento. `01 §5.2` ya decía que los traslados pendientes reservan | Rediseño: `saldos` por lote (FIFO) + **`disponible` por SKU** con `enStock`, `reservado` y `disponible` materializado + colección `reservas` liberables. Tabla de invariantes con 13 eventos y pseudocódigo corregido | `03 §4.3`, `§5.3` |
| **A2** | **Sí** | `01 §5.6` (empaque negativo solo avisa, `OrdenDetalle.jsx:24-26`) y `§5.8` (`SIN-LOTE` negativo, `shopify.js:38`). Incompatible con la condición `disponible >= cant` | Política por clase: `pt` **nunca** negativo · insumos sí, con aviso · ventas web → **DECISIÓN PENDIENTE N1** | `03 §4.4` |
| **A3** | **Sí** | `_v1/07 §3.3`: `pedido_id FK UNIQUE` y `idempotency_key = hex(sha1(pedido_id))[:32]` | Índice **parcial** único solo sobre facturas `borrador`/`vigente`; clave con `intento`. Facturación parcial queda **PENDIENTE** de la contadora | `07 §3.3` |
| **A4** | **Sí** | En MongoDB, `sparse` omite el documento solo si el campo **falta**; un `null` explícito sí se indexa y rompe el `unique` | Todos los `sparse+unique` → índices parciales con `$type: "string"`. Revisados `nit`, `siigoTerceroId`, `siigoId`, `idempotencyKey` (facturas, abonos, movimientos), `codigoSiigo` | `03 §2.1e`, `07 §3.1`, `§3.3`, `§3.4` |
| **A5** | **Sí, las tres partes** | (a) Contradicción real, resuelta por D1: manda `02 §4.2`, el código suma 19%. (b) `_v1/06` paso 5 comparaba `Σ(precio×cant)` contra un total que sí trae IVA en 176 de 329 pedidos. (c) El modelo v1 no tenía forma de expresar "este cliente no paga IVA" ni guardaba el porcentaje en la línea | `productos.ivaPct` + `clientes.aplicaIva` + `items[].ivaPct` e `ivaUnitario` congelados. Conciliación separa subtotal, IVA y total, con cubo aparte para lo anterior a sept-2025 | `03 §4.1`, `§4.2`, `05 §1.1`, `§3.2`, `06 §6` |
| **A6** | **Sí** | `_v1/04 §B3` conservaba `round()` a entero, heredado de `inventory.js:65`. En USD convierte 17.9 en 18: la falla `02 §5.2` reproducida | `config.monedas = {COP:{escala:0}, USD:{escala:2}}`, `Decimal128`, medio hacia arriba, redondeo en precio unitario y en total de línea | `04 §B3`, `03 §4.1` |
| **A7** | **Sí, y el dato lo agrava** | `_v1/05 §3.1` mandaba "Pedido creado" y "Procesando" a `preparacion`: ~175 pedidos en la cola de bodega reservando stock ya descontado. D3 muestra además que los 45 "Procesando" **nunca pasaron por bodega**, y D3b que no hay número de factura | **Ningún pedido migrado queda activo**: todo a `entregado` o `cancelado`, con `estadoPago: "legado"`. Los 65 sin despachar → **DECISIÓN PENDIENTE N6** | `05 §3.1`, `06 §5` |
| **A8** | **Sí, ambos** | `_v1/03 §4.2` exponía `POST/PUT/PATCH /:coleccion` sin restricción **y** definía `POST /pedidos` dos veces | Lista explícita de colecciones con escritura genérica vs. solo por endpoint de negocio, más tabla de campos protegidos. `addMov` del front (`inventory.js:47`) pasa a endpoint con permiso | `03 §5.2` |
| **A9** | **Sí** | D4: 10 huérfanos, 494 líneas, 3 sin respaldo | Puente `productoLegado` para los 32 ids + productos `legado: true` para los 10, con nombre del respaldo o de la línea más reciente | `05 §2.1`, `06 §3` |

---

## Parte B — Contradicciones entre documentos

| # | ¿Confirmado? | Evidencia | Decisión | Archivos |
|---|---|---|---|---|
| **B1** | **Sí** | `_v1/04` A3 `usuario_alcance` y A4 "CHECK por disparador"; `_v1/05` `pedido_items`, `lista_precio_items`, `cliente_listas`, `bodega_id`; `_v1/06` `SELECT count`, `INSERT … ON CONFLICT`, `origen_id` | Todo a camelCase y sintaxis Mongo. `origen_id` → `idLegado`. Eliminada la nota "Corrección a una versión anterior" de `03 §2.1` | `03`, `04`, `05`, `06` |
| **B2** | **Sí** | `_v1/03 §3.2` `estado` sin `facturado`; `_v1/05 §3.1` mapeaba a `facturado` en el eje logístico; `_v1/07 §2` agregaba `entregado` y más valores | **`03 §3` es la única fuente.** Seis enums canónicos, repetidos en ningún lado | `03 §3` y todos |
| **B3** | **Sí** | `_v1/00` y `§4.1` decían "los 82 archivos sin tocarse"; `§4.2` movía despachar/recibir/facturar a endpoints y `§3` renombraba `bodega`, `descuento`, `lineasDespacho`, `creado`, `precios{}` | §5.1 reescrita: **el adaptador sirve para maestros**; lo operativo exige cambios de front. Tabla con 13 archivos afectados. **Se conservan los nombres del front** salvo `lineasDespacho`→`despacho` (`item`→`sku`) y el doble eje de estado | `00`, `03 §5.1` |
| **B4** | **Sí** | `_v1/07 §5` "Decisión explícita" vs. `_v1/08` R9 y pregunta 5, que lo dejaban abierto | Convertido en **DECISIÓN PENDIENTE N7**, con tres opciones y el dato nuevo de que **hoy la contadora usa el inventario de Siigo**. Recomendación: la plataforma. Decide: contadora + Operaciones | `07 §5`, `08 §2` |
| **B5** | **Sí** | `_v1/04 §A5` citaba `usuarios.suplantar`, que no estaba en el catálogo. Tampoco había permisos de facturas ni abonos | Catálogo completo y cerrado: se agregaron `usuarios.suplantar`, `usuarios.invitar`, `pedidos.entregar`, `traslados.cancelar`, `produccion.cancelar`, `inventario.entrada_insumos`, `insumos.*`, `facturas.*`, `abonos.*`. Verificado en ambos sentidos | `04 §A2` |
| **B6** | **Sí** | D2: los conteos de `_v1/02` (233+24, 130) no coincidían con producción | Cifras reales propagadas: 234/20, 153/131/45, **349 únicos** | `02`, `05`, `06`, `08` |
| **B7** | **Sí, los cuatro** | `_v1/00` saltaba del 3 al 5; `_v1/03 §2.3` decía "estas tres" y enumeraba cinco (a–e); `_v1/04 §A3` repetía el párrafo de `alcance` de A2; el índice de `clienteListas` difería entre `03` y `04` | Numeración corregida; "estos cinco puntos"; párrafo duplicado eliminado; orden canónico `{clienteId, prioridad, desde}` declarado en `04 §B2` y usado en todas partes | `00`, `03`, `04` |
| **B8** | **Sí** | Dato aportado por Juan, no está en el repo | `01 §4.7` y `§5.4` actualizados citando **"artefacto original, aportado por Juan"**: el mínimo se valida al enviar el carrito; el pedido guarda `nota` y `creadoPor`; `lineasDespacho` lleva `clase`, `item`, `lote`, `cant`. **El resto de las tres vistas no se inventa** | `01` |

---

## Parte C — Huecos que entran ahora

| # | Estado | Decisión | Archivos |
|---|---|---|---|
| **C1** | Resuelto | Alta por **invitación** con token hasheado y vencimiento de 7 días; recuperación con token de 1 hora y respuesta idéntica exista o no el correo; **`solicitudes` se conserva vacía y la pantalla se oculta** (está vacía en el origen; si sigue así en 3 meses, se elimina) | `08 §C1`, `03 §5.2` |
| **C2** | **3 DECISIONES PENDIENTES** | **N10** lenguaje: rec. Node + TypeScript + Fastify, por tipos compartidos con el front. **N8** comprobantes: rec. S3/R2 con URL firmada. **N9** correo: rec. Resend o SES, con webhooks que alimenten `correos`. *Decide Juan en los tres* | `08 §C2` |
| **C3** | Resuelto | Estimación por fase con supuestos explícitos: **4–5 meses** con dos personas, 5–7 con una. **Dicho explícitamente que los "~14 días" son solo la ventana de migración** | `08 §C3`, `00`, `06` |
| **C4** | Resuelto | (a) **Rotar ya** la contraseña SMTP: se imprime en claro (`orders/routes.py:22`). (b) Versión redactada a generar al compartir: clúster, base, correos y razones sociales. (c) Mismo clúster: **usuario y rol propios obligatorios**, alertas de Atlas, clúster aparte solo si hay interferencia | `08 §C4`, `06 §1` |
| **C5** | Verificado | Seis de siete requisitos cumplen. **Facturación parcial queda PENDIENTE** de la contadora | `08 §C5` |

---

## Cambio de alcance posterior a la revisión

**2026-10-21 — la tienda web sale del MVP** (indicado por Juan).

| Verificación | Resultado |
|---|---|
| ¿Qué depende del formato del SKU? | Solo Shopify: `importCatalogo.js:12,16` exige la columna `Variant SKU`, y `ProductoForm.jsx:18` lo dice en una etiqueta. `inventory.js:32-33`, `DevolucionDetalle.jsx` y `Catalogo.jsx` tratan el SKU como **clave opaca** y solo comparan igualdad |
| ¿`P0xx` sirve como SKU? | Sí: `safeId("P002")` devuelve `"P002"` |

**Efecto en el plan:**

| Antes | Ahora |
|---|---|
| CSV de Shopify = bloqueante nº 1 de todo el proyecto | **Eliminado** |
| Tabla puente `productoLegado` para 32 ids | **Eliminada**: el id del pedido y el del producto son el mismo |
| Decisión N4 (origen del `pvp`) | **Resuelta**: `sin_iva_colombia` con `descuentoPct = 0`; el `pvp` nunca se usa como respaldo porque todos los clientes llevan lista |
| R3 "el SKU no cruza" · P0 | Degradado a **P1**: quedan solo los 10 huérfanos |
| 6 prerrequisitos de migración | **5**, y el único largo es el conteo físico |
| Pregunta nº 1: el CSV | Ahora es **N7**, la fuente de verdad del inventario |

**Nueva decisión N11**: ¿se oculta el módulo "Tienda web" del menú? Recomendación: sí, quitándolo de `NAV.admin` (`src/lib/access.js:21`) y conservando el código.

**Nota de arquitectura**: cuando la tienda web entre, **no se renombra `_id`** (es inmutable en Mongo: habría que borrar e insertar). Se agrega `productos.skuShopify` indexado y la importación cruza por ahí. Es más limpio que renombrar y no toca el histórico.

Documentos afectados: `00`, `05`, `06`, `08`, `PRD-consolidado`.

---

## Resumen

| | |
|---|---|
| Puntos revisados | 27 (A1–A9, B1–B8, C1–C5, D1–D5) |
| Confirmados | **27** |
| No se sostienen | 0 |
| Decisiones pendientes abiertas | 10 (N1–N10) |
| Documentos modificados | `00`, `01`, `02`, `03`, `04`, `05`, `06`, `07`, `08` |
| Documentos nuevos | `09`, `10`, `PRD-consolidado.md` |

**Ningún punto resultó infundado.** Los de mayor impacto fueron A1 (la reserva de stock no funcionaba), A5+D1 (el IVA estaba mal entendido) y A7+D3 (175 pedidos habrían entrado a la cola de bodega reservando stock inexistente).

### Criterios de cierre

| Criterio | Estado |
|---|---|
| Sin SQL, disparadores, snake_case ni `sparse`+`unique` | ✅ — las únicas menciones que quedan son la **prohibición** en `03 §2.1e` y `07 §3.1`, y este registro |
| Enums idénticos en todos los documentos | ✅ — fuente única en `03 §3` |
| Todo permiso citado existe en el catálogo | ✅ — verificado en ambos sentidos |
| Cada decisión pendiente tiene opciones, recomendación y responsable | ✅ — N1 a N10 en `08 §2` |
| Máximo 10 preguntas, ordenadas por bloqueo | ✅ — `08 §5` |
