# 08 — Riesgos, huecos, decisiones y preguntas

---

## 1. Riesgos

### R1 — Tres vistas críticas no existen · P0 · L
`nuevo`, `pedido` y `preparar` no están portadas (`01 §0`). Son donde viven el carrito, el precio por cliente, el pedido mínimo, la validación de disponibilidad y el despacho por lote.
**Mitigación**: portarlas en la fase 2, junto al backend transaccional. El artefacto original ya aportó tres confirmaciones (`01 §4.7`, `§5.4`); conviene extraer el resto de ahí antes de que se pierda.

### R2 — Doble venta del mismo stock · P0 · M
La disponibilidad se calcula en el navegador sobre una copia en memoria (`01 §5.2`).
**Mitigación**: `03 §4.3` y `§5.3` — colección `disponible` con `reservado` materializado y `findOneAndUpdate` condicionado dentro de transacción. Verificado que el Atlas actual soporta transacciones.

### R3 — 10 productos huérfanos · P1 · S
**Degradado de P0 a P1 por el cambio de alcance.** Con la tienda web fuera del MVP, los ids `P0xx` pasan a ser los SKU y desaparece el problema de cruce (`05 §2.1`).

Queda lo demás: **10 ids usados en 494 líneas de pedido ya no existen en el catálogo**, y 3 tampoco en el respaldo.
**Mitigación**: crearlos como productos `activo: false, legado: true` con el mismo id, tomando el nombre del respaldo (7 de 10) o de la línea de pedido más reciente (los otros 3).

### R4 — Nadie tiene NIT · P0 · M
Ni el modelo antiguo ni applogistica lo guardan.
**Mitigación**: carga manual de los 12 clientes activos. No bloquea el corte; bloquea Siigo.

### R5 — 65 pedidos sin despachar en el origen · P0 · S
45 "Procesando" + 20 "Orden de compra creada", ninguno con datos de despacho (`09` D3).
**Mitigación**: resolverlos antes del corte (decisión N6). Migrarlos como activos reservaría stock inexistente.

### R6 — El inventario arranca sin pasado · P1 · M
El modelo antiguo no tiene lotes ni movimientos. El histórico es irreconstruible.
**Mitigación**: `carga_inicial` con lote `L-INICIAL` desde conteo físico (`06 §4`). Consecuencia asumida: las devoluciones sobre pedidos migrados no proponen lote.

### R7 — Totales que no van a cuadrar · P1 · S
El redondeo del front cobró 17.9 como 18, y antes del 2025-09-03 no se cobraba IVA pese a `tipo_precio: "con_iva"`.
**Mitigación**: conciliar subtotal, IVA y total por separado, en tres cubos (`06 §6`). No "corregir" el histórico.

### R8 — El tiempo real se perdió · P1 · M
`onSnapshot` es local (`01 §5.9`).
**Mitigación**: Change Streams → WebSocket, fase 3.

### R9 — `/snapshot` completo no escala · P1 · M
11 colecciones enteras en cada inicio de sesión. `movimientos` crece sin techo.
**Mitigación**: `disponible` y `saldos` materializados; paginación local a `db.js` cuando haga falta.

### R10 — Base nueva en el mismo clúster que producción · P1 · S
Ver `§4 C4`.

### R11 — Dos copias del código fuente · P2 · S
`applogistica/rizos-felices/src` es una copia parcial y desactualizada de `applogistica/src` (le faltan 10 módulos y `registry.jsx` difiere).
**Mitigación**: borrarla antes de que alguien edite la equivocada.

### R12 — Producción ya está construida · P2 · S
Plan, NuevaOrden, OrdenDetalle, Calidad, OpReq y helpers están portados y funcionando.
**Mitigación**: su modelo entra desde el inicio (`03 §4.5`), aunque la fase se ejecute al final.

---

## 2. Decisiones pendientes

Ninguna es técnica: todas son de negocio o de proceso. Formato: opciones · recomendación · quién decide.

| # | Decisión | Dónde | Decide |
|---|---|---|---|
| **N1** | Ventas web sin stock: ¿reportar faltante, lote negativo o bloquear? **Rec: reportar** | `03 §4.4` | Operaciones |
| **N2** | `unidades_individuales` (múltiplos 6/12): ¿se conserva? **Rec: sí, como `multiplosPorLinea`** | `05 §1.3` | Operaciones |
| **N3** | `clientes.tipo`: ¿todos como "Distribuidor" y se corrige a mano? **Rec: sí** | `05 §1.2` | Operaciones |
| ~~N4~~ | ~~Origen de `productos.pvp`~~ — **resuelta** por el cambio de alcance: se migra `sin_iva_colombia` y `descuentoPct = 0`, porque todos los clientes llevan lista | `05 §1.1` | — |
| **N5** | `margenes.descuento` y `margenes.tipo_codigo`: sin semántica conocida. **Rec: descartar** | `05 §4` | Operaciones |
| **N6** | Los 65 pedidos sin despachar: ¿resolver antes del corte, cancelar o migrar activos? **Rec: resolver antes** | `05 §3.1` | Operaciones |
| **N7** | Fuente de verdad del inventario: plataforma o Siigo. **Rec: plataforma** | `07 §5` | Contadora + Operaciones |
| **N8** | Dónde se guardan los comprobantes de pago. **Rec: S3 o equivalente** | `§4 C2` | Juan |
| **N9** | Proveedor de correo. **Rec: Resend o SES** | `§4 C2` | Juan |
| **N10** | Lenguaje y framework del backend. **Rec: Node + TypeScript + Fastify** | `§4 C2` | Juan |
| **N11** | Módulo "Tienda web" fuera del MVP: ¿se oculta del menú o se deja visible sin función? **Rec: ocultarlo** quitándolo de `NAV.admin` (`src/lib/access.js:21`), y dejar el código. `config.bodegaWeb` y el tipo `venta_web` quedan sin uso, pero no estorban | `§4 C6` | Juan |

---

## 3. Verificaciones con datos reales

Resultados completos en `09`, Parte D. Lo que cambió el diseño:

| Hallazgo | Consecuencia |
|---|---|
| Los nombres de las columnas de precio están invertidos; `con_iva_colombia` es la base | `05 §1.1`, `02 §4.2` |
| El IVA solo se cobra desde 2025-09-03 | La conciliación lo separa (`06 §6`) |
| "Procesando" (45) nunca pasó por bodega | Mapeo de estados corregido (`05 §3.1`) |
| `pedidos` no tiene ningún campo de factura | Nace `estadoPago: "legado"` |
| 349 pedidos únicos, no 583 | Conteos de `02`, `05`, `06` |
| 10 productos huérfanos, 494 líneas afectadas | Se crean como `legado: true` con el mismo id (`05 §2.1`) |
| Los 45 hashes son bcrypt `$2b$` estándar | Deja de ser bloqueante: se aceptan y re-hashean |

---

## 4. Huecos que entran ahora

### C1 — Alta de usuarios, recuperación y `solicitudes`

Hoy no existe nada: las cuentas están en duro (`src/services/auth.js:2-9`) y el alta consiste en que un admin asigne rol a alguien que ya existe (`src/modules/usuarios/UsuarioForm.jsx:24`).

**Alta por invitación:**

```js
// invitaciones
{ _id, email, rolId, alcance, token,         // token aleatorio, hash guardado
  invitadoPor, creadaEn, expiraEn,           // 7 días
  estado: "pendiente" }                      // pendiente|aceptada|expirada|revocada
```

Flujo: un usuario con `usuarios.invitar` crea la invitación → correo con enlace de un solo uso → la persona fija su contraseña → se crea `usuarios` con el rol y alcance de la invitación → la invitación pasa a `aceptada`. El token se guarda **hasheado**, nunca en claro.

**Recuperación de contraseña:** mismo patrón, con token de **1 hora**, de un solo uso, invalidado al usarse o al cambiar la contraseña. La respuesta del endpoint es **idéntica exista o no el correo**, para no filtrar qué cuentas hay.

**`solicitudes`:** en el artefacto, una persona sin acceso dejaba una solicitud que el admin veía (`src/modules/usuarios/Usuarios.jsx:11-12`). Con invitaciones ese flujo invertido deja de tener sentido: nadie llega sin ser invitado.

→ **La colección se conserva vacía y la pantalla se oculta.** No se migra nada (está vacía en el origen) y no se borra el código todavía, por si Operaciones prefiere mantener el flujo de solicitud. Si en 3 meses sigue vacía, se elimina.

### C2 — Decisiones de plataforma

> **N10 resuelta el 2026-12-14: Python + FastAPI**, por conocimiento del equipo. Detalle del stack en `requerimientos-backend.md §2`. Lo que sigue queda como registro del análisis.

**N10 — Lenguaje y framework.** Los ejemplos del PRD están en Python por herencia de `distribuidores`.

| Opción | A favor | En contra |
|---|---|---|
| **Node + TypeScript + Fastify** (rec.) | Mismo lenguaje que el front: tipos compartidos de las entidades, un solo `node_modules`, un solo perfil de contratación. Driver de Mongo de primera clase | El equipo viene de Python |
| Python + FastAPI | Es lo que ya conocen de `distribuidores` | Dos lenguajes, dos juegos de tipos, dos cadenas de despliegue |

*Recomiendo Node/TS* por los tipos compartidos: las 11 colecciones tienen formas que el front ya conoce, y mantenerlas sincronizadas a mano entre Python y TypeScript es trabajo recurrente. *Decide: Juan.*

**N8 — Almacenamiento de comprobantes.** Los distribuidores suben imágenes de pago (`07 §3.4`). Hoy no hay dónde.

| Opción | Nota |
|---|---|
| **S3 / Cloudflare R2** (rec.) | URL firmada de subida directa; el backend solo guarda la clave. Barato, estándar |
| GridFS en Mongo | Un servicio menos, pero infla el clúster con binarios y complica los respaldos |
| Disco del servidor | Se pierde en cada despliegue; descartado |

*Decide: Juan.*

**N9 — Proveedor de correo.** Hoy SMTP de Gmail con contraseña de aplicación (`distribuidores/Backend/app/orders/routes.py:24-25`), sin registro de envíos.

| Opción | Nota |
|---|---|
| **Resend o Amazon SES** (rec.) | API, webhooks de rebote y entrega, que alimentan la colección `correos` (`07 §3.6`) |
| SMTP de Gmail | Límites de envío, sin trazabilidad, y es el que filtró credenciales |

*Decide: Juan.*

### C3 — Estimación

**Supuestos explícitos**, sin los cuales el número no significa nada:

- Una persona dedicada al backend, a tiempo completo.
- Una persona de frontend para las tres vistas y los ajustes (puede ser la misma, en serie, sumando los plazos).
- Decisiones N1–N10 resueltas cuando toque cada fase.
- No incluye las automatizaciones de Siigo (`10`).
- Rangos, no compromisos: el PRD no es una cotización.

| Fase | Contenido | Backend | Frontend |
|---|---|---|---|
| 1 | Colecciones, validadores, auth, `/snapshot`, adaptador, CRUD de maestros | 2–3 sem | 1 sem (reescribir `db.js` y `auth.js`) |
| 2 | Pedidos transaccionales, reservas, despacho por lote | 2–3 sem | **3–4 sem** (`nuevo`, `pedido`, `preparar` desde cero) |
| 3 | WebSocket, permisos granulares, listas de precio | 2–3 sem | 1–2 sem |
| 4 | Panel de administración | 1 sem | 2–3 sem |
| 5 | Migración (`06`) | 1–2 sem | — |
| 6 | Traslados, devoluciones, importaciones | 1–2 sem | 1 sem (endpoints) |
| 7 | Siigo friendly S1+S2 | 1–2 sem | 1 sem |
| 8 | Producción y calidad | 1 sem | 0.5 sem |
| | **Total secuencial** | **11–17 sem** | **9.5–13.5 sem** |

Con dos personas en paralelo: **≈ 4 a 5 meses**. Con una sola: **≈ 5 a 7 meses**.

> **Los "~14 días" de `06 §5` son solo la ventana de la migración**, contada desde que arrancan la carga de SKU, los NIT y el conteo físico. No son el plazo del proyecto. El PRD v1 no lo decía y se podía leer mal.

**El camino crítico no es el código**: es el **conteo físico** por bodega y SKU, el tipo de cliente de los 12 activos y la fórmula de materiales de Planta. Ninguno depende de desarrollo y hoy no tienen responsable asignado.

### C4 — Seguridad

**a) Credenciales SMTP expuestas en los registros.** `distribuidores/Backend/app/orders/routes.py:22` imprime `EMAIL_PASSWORD` en claro al arrancar. Cualquiera con acceso a los logs del servidor las tiene.
→ **Rotar la contraseña de aplicación de Gmail** y quitar el `print`. Hacerlo **ya**, no esperar al corte. Al apagar la plataforma vieja, revocarla del todo.

**b) Los documentos del PRD contienen datos sensibles**: nombre de la base (`DatabaseInvetary`), del clúster (`atlas-ydrjmo-shard-0`), correos y razones sociales de clientes reales.
→ Antes de compartirlos fuera del equipo, generar una **versión redactada**: clúster y base como `<clúster>` y `<base>`, correos como `cliente-1@…`, nombres como "Cliente A". No se incluye aquí porque el PRD vive en un repositorio privado; se genera al momento de compartir.

**c) La base nueva vive en el mismo clúster que producción.** Un error de configuración o una consulta pesada pueden afectar a la plataforma que está facturando.

| Mitigación | Esfuerzo | Nota |
|---|---|---|
| **Usuario y rol propios** por base: el de `rizos_ops` no ve `DatabaseInvetary` y el de migración es **solo lectura** sobre el origen | S | **Obligatorio**, sea cual sea el resto |
| Alertas de Atlas por CPU, conexiones y memoria | S | Recomendado |
| Clúster aparte para el backend nuevo | M | Aísla de verdad; cuesta plata y duplica operación |

→ **Recomendación**: usuarios y roles separados ahora, clúster aparte solo si las pruebas de carga muestran interferencia. *Decide: Juan.*

### C6 — Alcance: la tienda web sale del MVP

Los módulos de Shopify **ya están construidos** en applogistica: `TiendaWeb.jsx`, `shopify.js` (importación de pedidos) e `importCatalogo.js` (importación de catálogo). Sacarlos del MVP no es borrarlos, es no conectarlos.

Consecuencias:

| Qué | Efecto |
|---|---|
| `src/modules/catalogo/importCatalogo.js` | Sin uso. El catálogo se migra de Mongo y se edita a mano |
| `src/modules/shopify/*` | Sin uso. La vista `shopify` sigue en `NAV.admin` (`src/lib/access.js:21`) → **decisión N11**: ocultarla |
| `config.bodegaWeb` | Sin uso; se conserva el campo |
| `movimientos.tipo = "venta_web"` | Se conserva en el enum: ya existe en el histórico y lo usa `consumoDiario` (`src/modules/produccion/helpers.js:10`) |
| `pedidosWebImportados` | No se crea todavía |
| El SKU deja de tener que coincidir con Shopify | **Los ids `P0xx` pasan a ser los SKU** (`05 §2.1`) |

**Cuando la tienda web entre**, no se renombra `_id` (es inmutable en Mongo). Se agrega **`productos.skuShopify`** indexado, y la importación cruza por ahí. Conviene ir llenándolo desde ya si la integración se prevé pronto (pregunta 10).

### C5 — Verificación de "Siigo friendly"

| Requisito | ¿Cumple? | Dónde |
|---|---|---|
| Refacturar tras una nota crédito | Sí — índice parcial sobre facturas no anuladas + clave de idempotencia con intento | `07 §3.3` |
| Un solo enum de estados en todo el PRD | Sí — `03 §3` es la única fuente | `03 §3` |
| IVA por cliente | Sí — `clientes.aplicaIva` + `productos.ivaPct` + `items[].ivaPct` congelado | `03 §4.1`, `§4.2` |
| `estadoPago` legado para lo migrado | Sí | `05 §3.1` |
| Campos fiscales de cliente y producto | Sí | `07 §3.1`, `§3.2` |
| Colecciones creadas sin llamar a la API | Sí — S1+S2; el trabajador de la cola queda en `10` | `07 §4` |
| Facturación parcial | **PENDIENTE** — depende de la pregunta 2 a la contadora | `07 §3.3` |

---

## 5. Preguntas, de la que más bloquea a la que menos

**1. ¿La plataforma o Siigo lleva el inventario? (N7)**
Hoy la contadora usa el de Siigo y la remisión mueve el stock. Si se queda así, los lotes y la liberación de calidad de applogistica pierden sentido. Es una decisión de proceso contable que condiciona el núcleo del sistema. **Es ahora el bloqueante número uno.**

**2. ¿Quién hace el conteo físico por bodega y SKU, y para cuándo?**
Es el único prerrequisito largo que queda, y el saldo inicial depende de él. No es trabajo de desarrollo.

**3. Los 65 pedidos sin despachar: ¿los resuelven antes del corte? (N6)**
45 "Procesando" y 20 "Orden de compra creada", ninguno pasó por bodega. Si se migran activos, reservan stock que no existe.

**4. ¿Se factura al montar el pedido o al despacharlo, y se factura parcialmente?**
Para la contadora. Define el índice de facturas y el modelo de cartera. Hoy bodega ya despacha cantidades distintas a las pedidas.

**5. ¿Existe todavía el artefacto original de claude.ai?**
Ya aportó tres confirmaciones valiosas. Las tres vistas faltantes son 3–4 semanas de frontend; reconstruirlas desde el artefacto en vez de inferirlas ahorra buena parte.

**6. Node/TypeScript o Python para el backend. (N10)**
Recomiendo Node/TS por los tipos compartidos con el front. Condiciona contratación y despliegue, así que conviene cerrarlo antes de la fase 1.

**7. ¿`unidades_individuales` se conserva? (N2)**
32 de 35 distribuidores la tienen activa. Si se descarta, alguien va a notar que puede pedir 7 unidades de un producto que viene de a 6.

**8. ¿Quiénes serán los superadmin?**
Los 3 `admin` actuales pasan a superadmin por omisión. ¿Es correcto, o alguno debería tener menos?

**9. ¿Hay alguien con rol de calidad?**
Existe en applogistica y no en el modelo antiguo. Si nadie libera lotes, la producción se traba en `por_liberar`.

**10. ¿Cuándo entra la tienda web? (N11)**
Sale del MVP, pero conviene saber si es "el trimestre que viene" o "algún día": si es pronto, al cargar el catálogo conviene ir anotando el `skuShopify` de cada producto y ahorrarse el cruce después.
