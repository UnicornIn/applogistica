# Plan por fases del backend — core primero

Orden de construcción a partir de [`requerimientos-backend.md`](requerimientos-backend.md), priorizando que **pedidos e inventario** queden utilizables lo antes posible. Lo que no es core se aplaza sin cerrarle la puerta: las colecciones y enums se crean desde el día uno aunque sus endpoints lleguen después.

## Decisiones fijas

| | |
|---|---|
| **Stack** | Python + FastAPI, PyMongo asíncrono, Pydantic v2 |
| **Base** | MongoDB Atlas, base `rizos_ops`, separada de la de producción actual |
| **Arquitectura** | Monolito modular en `backend/`, frontend en `frontend/`. Un proceso API y un proceso worker sobre el mismo paquete |
| **Dinero** | `Decimal` en Python, `Decimal128` en Mongo, nunca `float`. Redondeo único en `app/core/money.py` |
| **Autoridad** | El servidor resuelve precio, impuesto, disponibilidad, permiso y totales. El navegador solo previsualiza |
| **Escritura** | Donde hay dinero o stock, siempre dentro de `mongo.en_transaccion()` |

Convención de módulos (detalle en [`backend/README.md`](../backend/README.md)): cada dominio en `app/modules/<dominio>/` con `router.py`, `service.py`, `repository.py` y `schemas.py`. **Un módulo no lee las colecciones de otro**: lo pide a su servicio.

Cada fase cierra con pruebas automatizadas en verde, `ruff` y `mypy --strict` sin errores, y los criterios de aceptación de `requerimientos-backend.md §12` que le correspondan.

## Mapa

```
Fase 0  Cimientos ─┬─► Fase 1  Inventario ─┐
                   └─► Fase 2  Precio/IVA ─┴─► Fase 3  Pedidos ─► Fase 4  Migración ─► SALIDA A PRODUCCIÓN
                                                                                         │
                         Fase 5  Permisos y tiempo real ◄────────────────────────────────┘
                         Fase 6  Traslados, devoluciones, importaciones
                         Fase 7  Cartera
```

Fases 0 a 3 terminadas. **Las fases 0 a 4 son el camino crítico**: con ellas un distribuidor pide, bodega despacha, el inventario cuadra y el histórico está disponible. Qué falta exactamente para apagar la plataforma anterior está en *Ruta mínima para reemplazar la plataforma anterior*, más abajo.

---

## Fase 0 — Cimientos

**Objetivo**: que exista un servidor real con usuarios reales, del que el frontend lea los maestros.

Hecho:

- [x] Repositorio separado en `frontend/` y `backend/`.
- [x] Proyecto FastAPI con `uv`, `ruff`, `mypy --strict`, `pytest`.
- [x] Configuración por entorno (`app/core/config.py`), sin secretos en el código.
- [x] Cliente Mongo con códec `Decimal` ↔ `Decimal128` y `en_transaccion()` con reintento (`app/core/db.py`).
- [x] Utilidad de dinero con las igualdades de §5.3 y redondeo por escala (`app/core/money.py`).
- [x] Catálogo de errores de §6.5 con respuesta única `{error: {codigo, mensaje, datos}}` (`app/core/errors.py`).
- [x] Enums canónicos de §4.1 (`app/shared/enums.py`) e ids `OC-AAMMDD-XXXX` sin colisión.
- [x] Registro JSON con identificador de petición; `/salud` y `/salud/listo`.

- [x] **Esquema de la base** (`app/db/esquema.py`): 30 colecciones con validadores JSON Schema (`strict` / `error`) e índices, incluidos los parciales y los TTL; también las de fases posteriores, vacías. Se aplica con `python -m app.db esquema` y es idempotente. Los cambios de datos irán en migraciones aparte cuando hagan falta.
- [x] **Semilla** (`semilla/*.json` + `python -m app.db semilla`): `config/general`, catálogo de 48 permisos y 6 roles de sistema. El primer superadmin con `python -m app.db superadmin`.
- [x] **Módulo `auth`**: login, refresh rotatorio con detección de reúso, logout, `/auth/me`. argon2id con aceptación y re-hash de bcrypt `$2b$`. Límite de intentos por cuenta y por IP.
- [x] **Alcance en el servidor**: `Contexto` por petición con permisos efectivos (rol ∪ extras − negados, con vencimiento) y alcance; los roles marcan con `restringeClientes` / `restringeBodegas` si limitan.
- [x] **Idempotencia**: `Idempotency-Key` por usuario, registrada en la misma transacción que la creación.
- [x] **Maestros**: CRUD de `config`, `productos`, `insumos`, `clientes`, `usuarios`, `roles` con versión (`If-Match` → `conflicto_version`), referencias verificadas, campos del servidor protegidos y sin escalar privilegios al asignar roles. `GET /snapshot`. Las colecciones de negocio responden `coleccion_protegida`.
- [x] **Auditoría**: toda escritura de maestros queda en `auditoria`, en la misma transacción.
- [x] **Frontend**: `services/db.js` y `auth.js` eligen adaptador según `VITE_API_URL`: con ella hablan con el servidor (`dbServidor.js`, `authServidor.js`, `api.js`); sin ella siguen en modo demostración. Token de acceso solo en memoria, renovación por cookie `HttpOnly`, sesión recuperada al recargar. Los maestros se refrescan cada 30 s y tras cada escritura; las colecciones de operación se entregan vacías hasta su fase y escribir en ellas avisa. El adaptador traduce la forma vieja de `usuarios` y `clientes` mientras se rehacen esos formularios (§3.5).

Queda para después, a propósito: alta por invitación y recuperación de contraseña (necesitan el envío de correos de la Fase 5; mientras tanto `python -m app.db clave`).

**Pruebas**: login correcto e incorrecto, re-hash de bcrypt, expiración del token, un distribuidor que pide datos de otro cliente recibe vacío, idempotencia, validador de Mongo rechazando un estado inválido.

**Hecho cuando**: se inicia sesión con un usuario real, el frontend carga los maestros desde el servidor y no hay forma de escribir `pedidos` ni `movimientos` por CRUD genérico.

---

## Fase 1 — Inventario

**Objetivo**: saldos confiables por bodega, SKU y lote. Va antes que pedidos porque un pedido reserva stock: sin saldos no hay qué reservar.

Módulo `app/modules/inventario/`:

- [x] Colecciones `movimientos` (append-only), `saldos` por lote, `disponible` por SKU materializado y `reservas`, con índices para FIFO y kardex.
- [ ] Usuario de base de la aplicación **sin `update` ni `delete` sobre `movimientos`**, configurado en Atlas (instrucciones en `backend/README.md`). En el código ya lo vigila una prueba.
- [x] Servicio con las operaciones que usarán las demás fases: `reservar` (atómica sobre `disponible`), `liberar`, `despachar_fifo` (lotes más antiguos primero, consume la reserva y libera la diferencia del despacho parcial), todas dentro de la transacción del llamador.
- [x] `POST /inventario/carga-inicial` (lote `L-INICIAL` por defecto), `POST /inventario/ajuste` (conteo o manual, motivo obligatorio, auditado) y `POST /inventario/entrada-insumos` (solo bodegas con insumos). Idempotentes.
- [x] Lecturas: `GET /inventario/disponible`, `/saldos`, `/movimientos` (cursor) y `/kardex` (saldo inicial y saldo corrido calculados en el servidor), todas con alcance de bodega.
- [x] Negativos: producto terminado nunca, ni por lote ni por debajo de lo reservado (`negativo_no_permitido` con el dato); insumo permitido con aviso.

Worker `app/worker/`:

- [x] `python -m app.worker`: conciliación nocturna de `saldos`, `disponible` y `reservas` contra el libro, guardada en `conciliaciones`. `python -m app.worker conciliar` la corre una vez.

**Frontend**: [x] `lib/inventory.js` lee saldos y reservas del servidor y registra cargas, ajustes y entradas por sus endpoints; el kardex se pide calculado al servidor. En modo demostración todo sigue local.

**Pruebas**: [x] carga inicial, idempotencia, ajuste de conteo, negativo rechazado sin dejar nada a medias, ajuste que invadiría lo reservado, insumo negativo con aviso, alcance de bodega, reservar y cancelar, **dos pedidos por la última unidad**, despacho FIFO parcial, kardex, paginación, conciliación que detecta una escritura por fuera, y append-only en el código.

**Hecho cuando**: se carga el inventario inicial, se ajusta, el kardex lo muestra y la reconciliación da cero diferencias.

---

## Fase 2 — Precio e impuesto

**Objetivo**: que el servidor sepa, para cualquier cliente, producto, fecha y cantidad, qué precio y qué IVA aplican.

Módulo `app/modules/precios/`:

- [x] `listasPrecio` con renglones embebidos, `clienteListas` con vigencia y prioridad, `precioCambios`.
- [x] Asignación de lista con verificación de solape **dentro de la transacción** (`vigencia_solapada`), serializada con un candado (`app/core/candado.py`) para que dos asignaciones simultáneas no pasen las dos. Una lista solo se asigna a clientes de su misma moneda: un pedido nunca mezcla monedas.
- [x] Todo cambio de precio escribe `precioCambios` en la misma transacción, con autor y motivo; cambiar o retirar un precio sin motivo se rechaza.
- [x] Resolución: lista vigente de mayor prioridad con la mayor `cantMinima ≤ cant` → precio especial del cliente → `pvp × (1 − descuentoPct/100)`. Devuelve precio, `ivaPct`, moneda, `listaPrecioId` y `origenPrecio`. `PreciosService.cotizar_en()` es lo que usará pedidos dentro de su transacción.
- [x] `POST /precios/cotizar` (carrito completo con `subtotal`, `impuestos` y `total`) y `GET /precios/resolver` (un renglón).
- [x] `productos.ivaPct` y `clientes.aplicaIva`; IVA de la línea = `aplicaIva ? ivaPct : 0`, en cero cuando no aplica. Prueba automática de que el 19 no aparece en el código.

Decisiones tomadas al construirla:

- **El precio especial es una lista propia del cliente** (`LP-CLI-<cliente>`, campo `propiaDe`). Así tiene el mismo historial, la misma validación y el mismo redondeo que cualquier lista, sin una estructura aparte. `clientes.precios{}` queda sin uso: la pestaña de precios lee `GET /precios/clientes/{id}`.
- **`listasPrecio` y `clienteListas` se escriben por endpoint, no por CRUD genérico** (a diferencia de §6.1): el historial y el solape tienen que ir en la misma transacción que el cambio.
- **`config.monedaPvp`** dice en qué moneda está el PVP. Sin lista ni precio especial, un cliente que compra en otra moneda **no tiene precio** (error con el SKU), en vez de convertir.
- Permisos nuevos: `precios.ver` y `precios.editar` (listas); `clientes.precios` (especiales y asignaciones de un cliente).

**Frontend**: [x] pantalla *Listas de precio* en Maestros (crear, editar, duplicar, ver clientes y cambios); [x] pestaña de precios del cliente con lista aplicada, asignar/terminar listas, precio especial, **precio efectivo con su origen** e historial; [x] `ivaPct` en producto y `aplicaIva` / `moneda` en cliente; [x] `money()` con la escala de cada moneda; [x] mensajes en español para `vigencia_solapada`, `conflicto_version`, `stock_insuficiente`, `pedido_minimo` y `precio_desactualizado`. Pendiente: carga masiva de listas por archivo.

**Pruebas**: [x] resolución por cada origen, vigencia de lista y de asignación, prioridad, `cantMinima`, redondeo COP y USD (17,90 se queda en 17,90), escala inválida rechazada, monedas distintas rechazadas, `aplicaIva` y `ivaPct` como datos, solape (incluido el contiguo, que sí cabe), **dos asignaciones simultáneas**, dos clientes compartiendo una lista, historial con motivo, conflicto de versión, idempotencia, alcance del distribuidor.

**Hecho cuando**: criterios 1 a 10 de §12. Los de precio (7 a 10) y los de dinero (1, 2, 3, 5, 6) ya se cumplen en la cotización; el 4 ("cambiar `ivaPct` no altera un pedido creado") se prueba en la Fase 3, cuando existan pedidos.

---

## Fase 3 — Pedidos (el core)

**Objetivo**: un distribuidor hace un pedido, bodega lo prepara y lo despacha, y el inventario se mueve solo y sin errores.

Módulo `app/modules/pedidos/`, usando los servicios de `inventario` y `precios`:

- [x] `POST /pedidos` en una sola transacción: resuelve precio con `cotizar_en()` (y responde `precio_desactualizado` con el vigente si el cuerpo trae otro; nunca guarda el enviado), valida mínimo sobre el subtotal sin IVA en la moneda del cliente (`pedido_minimo` con lo que falta), reserva stock de forma atómica (`stock_insuficiente` con el SKU y lo disponible) y congela precio, IVA, nombre y origen en cada línea. Idempotente. La bodega sale de la ficha del cliente.
- [x] `POST /pedidos/{id}/preparar`, `/despachar`, `/entregar`, `/cancelar` (con motivo). El cambio de estado es condicional al estado actual: dos personas moviendo el mismo pedido no pasan las dos.
- [x] Despacho por lotes FIFO, con **despacho parcial**: guarda `cantidadSolicitada`, libera la diferencia reservada, recalcula las líneas y los totales con lo que salió (es lo que se factura) y cierra el pedido.
- [x] Dos ejes de estado: `estado` logístico y `estadoPago`. Transiciones válidas declaradas en un solo lugar (`TRANSICIONES`).
- [x] `GET /pedidos` paginado por cursor y filtrado en servidor por estado, estado de pago, cliente, bodega y fechas, respetando el alcance de cliente **y** de bodega. `GET /pedidos/{id}` con sus avisos.
- [x] Aviso de despacho parcial encolado en `correos` (el envío real llega con el bloque 6 de la ruta mínima).
- [x] Todo cambio de estado a `auditoria`.

También: `aplicar_esquema` ahora **rehace un índice cuya definición cambió** con el mismo nombre (antes fallaba sobre una base existente).

**Frontend**: [x] `nuevo` (carrito con cotización del servidor, mínimo, disponible, clave de idempotencia por carrito; el administrador elige el cliente), [x] `pedido` (detalle con los tres totales juntos, cantidades pedidas contra despachadas, lotes, avisos, y las acciones que permite el estado), [x] `preparar` (cola de bodega, el más antiguo primero, y despachados por entregar); [x] `constants.js` con los dos ejes, `entregado` en el flujo y `facturado` fuera de él; *Por facturar* lee `estadoPago`; [x] los pedidos recientes llegan de `/pedidos`.

**Pruebas**: [x] crear con precio e IVA congelados, cambiar `ivaPct` después no altera el pedido y `aplicaIva` sí cambia el siguiente (criterios 3 y 4), mínimo sin IVA, precio desactualizado sin dejar nada, stock insuficiente sin reservas a medias, idempotencia, **dos pedidos por la última unidad**, cancelación que devuelve exactamente lo reservado, despacho FIFO completo y entrega con conciliación en cero, despacho parcial con totales y aviso, despacho inválido, transiciones inválidas, alcance de distribuidor y de bodega, paginación, y que el CRUD genérico no escribe pedidos.

**Hecho cuando**: criterios 11 a 13 y 20 a 22 de §12. Cumplidos y verificados también en el navegador (pedido de 12, despacho de 10, entrega, conciliación sin diferencias).

---

## Fase 4 — Migración

**Objetivo**: arrancar con los maestros de la plataforma anterior y su histórico de pedidos para consulta.

Carpeta `backend/migracion/`, script de **solo lectura sobre el origen**, idempotente, con `--dry-run` por defecto y `--commit` explícito:

- [ ] Clientes y usuarios (con sus hashes bcrypt), productos con los 10 huérfanos como `legado`, listas `LP-NACIONAL` y `LP-INTERNACIONAL` más las listas especiales de exportación.
- [ ] Histórico de pedidos con las reglas de la sección *Migración* de abajo.
- [ ] Informe de conciliación de totales en tres grupos.
- [ ] Carga inicial de inventario desde el conteo físico, con el endpoint de la Fase 1.

**Hecho cuando**: los conteos esperados de `prd/06` cuadran, los 32 SKU usados en pedidos existen y ningún pedido migrado queda activo.

> **Salida a producción** al cerrar esta fase, con copia de seguridad probada y la contraseña del correo rotada.

---

## Ruta mínima para reemplazar la plataforma anterior

La plataforma anterior hace cuatro cosas: el distribuidor crea el pedido, llega un **correo a tesorería y a la bodega** (`distribuidores/Backend/app/orders/routes.py:361-378`), alguien lo marca **"facturado"** y luego **"en camino"**. Para apagarla, la nueva tiene que hacer al menos eso, sin perder lo que ya se ganó (precio del servidor, stock reservado, IVA explícito).

| # | Bloque | Estado | Qué incluye |
|---|---|---|---|
| 1 | Inventario | Hecho (Fase 1) | Reservas atómicas y despacho FIFO, listos para pedidos |
| 2 | Precio e IVA | Hecho (Fase 2) | `cotizar_en()` listo para congelar en el pedido |
| 3 | Pedidos, backend | Hecho (Fase 3) | Crear (precio, mínimo, reserva, idempotencia), preparar, despachar (parcial), entregar, cancelar, listar paginado con alcance, detalle |
| 4 | Pedidos, pantallas | Hecho (Fase 3) | `nuevo` (carrito con `cotizar`), `pedido` (detalle y acciones), `preparar` (cola de bodega con lotes), lista con los dos ejes; `constants.js` sin `facturado` en el flujo logístico |
| 5 | **Factura mínima** | Hecho | `/facturas`: factura con consecutivo propio (`FV-n`), datos fiscales congelados, plazo y vencimiento, cola de salida hacia Siigo sin consumidor, número de Siigo registrado a mano, anular y volver a facturar. Pantalla imprimible. La conexión con Siigo y la cartera (abonos, saldos) siguen en la Fase 7 |
| 6 | **Aviso de pedido nuevo** | Falta | Correo a tesorería y a la bodega del cliente al crear, y al cliente si el despacho fue parcial: cola `correos` + envío desde el worker. Se adelanta de la Fase 5 lo mínimo. Requiere la contraseña del correo **rotada** |
| 7 | **Usuarios desde la pantalla** | Falta | Crear usuario con correo y clave temporal; hoy solo por consola. Los distribuidores migrados entran con su clave de siempre (se conserva el hash bcrypt) |
| 8 | Migración (Fase 4) | Script listo y ensayado | Se migra **dentro de `DatabaseInvetary`**: las colecciones viejas pasan a `legado_*` (solo lectura, intactas) y se crean las nuevas. `python -m app.db respaldar / migrar / revertir`; sin `--commit` es un ensayo que no escribe. `revertir` deja la base idéntica byte a byte (comprobado sobre una copia real). Falta: conteo físico para el stock y decidir N6 |
| 9 | **Puesta en línea** | Falta, sin decidir | Dónde corren la API, el worker y el frontend; dominio y HTTPS; usuario de Atlas sin `update`/`delete` en `movimientos`; copia de seguridad probada |

Lo que **no** hace falta para salir y se queda en su fase: tiempo real por WebSocket (la consulta cada 30 s alcanza), administración de permisos sueltos, suplantación (el administrador crea el pedido eligiendo el cliente), traslados, devoluciones, cartera, producción, tienda web.

Lo que bloquea y **no es código**, y conviene empezar ya porque es lo más largo:

- **Conteo físico por bodega y SKU**: es la carga inicial. Sin él no hay stock que reservar y ningún pedido pasa.
- Respuestas de Operaciones: **N6** (65 pedidos abiertos en la plataforma vieja), **N2** (múltiplos por línea), **N3** (tipo de cliente), **N5** (`margenes`).
- Las listas de precio reales: `LP-NACIONAL` sale de la migración; las de exportación también, pero alguien debe confirmar que los precios vigentes son esos.
- Rotar la contraseña del correo que la plataforma vieja imprime en consola.

---

## Fase 5 — Permisos completos y tiempo real

- [ ] Permisos efectivos = rol ∪ extras − negados, con vencimiento; catálogo de permisos y pantalla de administración.
- [ ] Varios superadmin con sus cuatro reglas en transacción (nunca cero).
- [ ] Suplantación: token con `actuandoComo`, permisos como intersección, doble identidad en toda escritura.
- [ ] Change Streams → WebSocket, un tema por colección, filtro de alcance en el push, reconexión desde el último token.
- [x] Envío real de correos en segundo plano desde la API, detrás de una interfaz (SMTP de Gmail).

Hasta esta fase el frontend refresca por consulta periódica.

## Fase 6 — Resto de la operación

- [x] Traslados entre bodegas: crear (reserva), despachar, recibir, cancelar.
- [x] Órdenes de producción sin materiales y liberación de lotes con la cantidad que salió, corregible con motivo.
- [ ] Devoluciones en cuatro pasos con responsable distinto en cada uno, verificado por permiso; la nota crédito incluye el IVA facturado.
- [ ] Importación de catálogo.

## Fase 7 — Cartera

- [ ] Factura al despachar, por lo despachado; una vigente por pedido (índice parcial).
- [ ] Abonos con comprobante en la base (máx. 5 MB, colección aparte) y confirmación de tesorería.
- [ ] Saldo y `estadoPago` actualizados en la misma transacción que confirma el abono.
- [ ] Decidir con la contadora el manejo de la tasa de cambio (`requerimientos-backend.md §15.1`).

## Aplazado, sin fecha

Materiales y consumo de empaque en producción, tienda web, consumidor de `colaSalida` e integraciones externas, informes.

---

## Migración: qué se trae y qué no

Fuente: `distribuidores/Backend` (base `DatabaseInvetary`) y el mapeo de `prd/05-mapeo-migracion.md`. **Solo lectura sobre el origen**, script idempotente con `--dry-run` por defecto.

Los pedidos antiguos entran **como historial, nada más**. No reservan, no mueven inventario, no entran a cartera.

### Reglas para el histórico de pedidos

| Regla | Por qué |
|---|---|
| Todo pedido migrado queda en `entregado` o `cancelado`, **nunca activo** | Uno activo reservaría stock; el saldo inicial ya refleja toda la operación pasada |
| `estadoPago: "legado"` en todos | No hay número de factura ni saldo en el origen; meterlos en cartera la contaminaría |
| **No se generan movimientos** por pedidos históricos | El inventario arranca del conteo físico (`carga_inicial`), no de reconstruir el pasado |
| `purchase_orders` + `pedidos` se unen por `id` (349 únicos) | Son la misma entidad partida en dos colecciones |
| `despacho[]` queda vacío | No había lotes |
| Se conserva `idLegado` y el `tipo_precio` original en un campo de traza | Para poder explicar cualquier cifra contra la plataforma vieja |

### Corrección al mapeo del PRD: el precio de la línea

`prd/05 §3` dice `productos[].precio → items[].precio` tal cual y descarta `precio_sin_iva` por derivable. **Eso rompe la invariante de §5.3.** En el origen, para clientes `con_iva`, `precio` **ya incluye el IVA** (`distribuidores/Backend/app/orders/routes.py:139-157`, y lo confirma el docstring de `calcular_totales_pedido` en `:35-39`).

Mapeo correcto:

```
items[].precio      ← productos[].precio_sin_iva     (base, sin IVA)
items[].ivaUnitario ← productos[].iva_unitario
items[].ivaPct      ← round(iva_unitario / precio_sin_iva × 100), 0 si no hubo IVA
subtotal/impuestos/total ← recalculados desde las líneas, no copiados
```

Los totales guardados no son confiables: el propio código viejo advierte que pedidos despachados antes de un arreglo quedaron con el IVA duplicado (`routes.py:41-43`). Se recalculan y el informe de conciliación los clasifica en *cuadra* / *difiere por redondeo* / *difiere por otra razón* (`prd/05 §3.2`).

Si alguna línea antigua no trae `precio_sin_iva`, se deriva como `precio − iva_unitario`.

### Malas prácticas del origen que no se traen

- El precio enviado desde el navegador (`routes.py:113`): en la nueva el servidor lo resuelve siempre.
- Las columnas de precio invertidas (`con_iva_colombia` es la base): se resuelven una vez en la migración a `LP-NACIONAL` y desaparecen.
- `tipo_precio` como mezcla de moneda + IVA + lista: se disuelve en `moneda`, `aplicaIva` y lista asignada.
- Estados en texto libre con varias grafías (`"Pedido creado"`, `"Procesando"`, `"facturado"`, `"en camino"`): se normalizan a los enums.
- Listas especiales en código (`app/pricing/precios_especiales.py`): pasan a `listasPrecio` + `clienteListas`.
- IDs `OC-` por segundo (`routes.py:188`): pueden colisionar; los nuevos llevan sufijo aleatorio.
- Stock sin validar al crear (el bloque está comentado en `routes.py:128-136`) y `stock` como número en el producto: se reemplaza por el modelo de lotes y reservas.
- `admin_id`, `margenes.*`, denormalizaciones de nombre/teléfono: no se migran.
- La contraseña del correo impresa en consola (`routes.py:28`): **rotarla ya**.

### Pendientes de Operaciones que bloquean la migración (no el desarrollo)

- **N6** — 65 pedidos sin despachar (45 "Procesando" + 20 "Orden de compra creada"): recomendado resolverlos en la plataforma vieja antes del corte.
- **N2** — múltiplos por línea (`unidades_individuales`).
- **N3** — tipo de cliente.
- **N5** — `margenes.descuento` / `tipo_codigo`.
- **Conteo físico por bodega y SKU**: es el saldo inicial. Es el camino más largo y puede empezar hoy.
