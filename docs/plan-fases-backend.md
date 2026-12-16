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

Las fases 1 y 2 son independientes entre sí y pueden ir en paralelo. **Las fases 0 a 4 son el camino crítico**: con ellas un distribuidor pide, bodega despacha, el inventario cuadra y el histórico está disponible.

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

- [x] **Esquema de la base** (`app/db/esquema.py`): 29 colecciones con validadores JSON Schema (`strict` / `error`) e índices, incluidos los parciales y los TTL; también las de fases posteriores, vacías. Se aplica con `python -m app.db esquema` y es idempotente. Los cambios de datos irán en migraciones aparte cuando hagan falta.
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

**Objetivo**: que el servidor sepa, para cualquier cliente, producto, fecha y cantidad, qué precio y qué IVA aplican. Puede ir en paralelo con la Fase 1.

Módulo `app/modules/precios/`:

- [ ] `listasPrecio` con renglones embebidos, `clienteListas` con vigencia y prioridad, `precioCambios`.
- [ ] Asignación de lista con verificación de solape **dentro de la transacción** (`vigencia_solapada`).
- [ ] Todo cambio de precio escribe `precioCambios` en la misma transacción, con autor y motivo.
- [ ] Resolución: lista vigente de mayor prioridad con la mayor `cantMinima ≤ cant` → precio especial del cliente → `pvp × (1 − descuentoPct/100)`. Devuelve precio, `ivaPct`, moneda, `listaPrecioId` y `origenPrecio`.
- [ ] `GET /precios/resolver` para que el carrito previsualice.
- [ ] `productos.ivaPct` y `clientes.aplicaIva` en los modelos; IVA de la línea = `aplicaIva ? ivaPct : 0`.

**Frontend**: pantalla de listas de precio (grupo Maestros), campos `ivaPct` en producto y `aplicaIva` / `moneda` en cliente, columna de precio efectivo y su origen en la ficha del cliente.

**Pruebas**: resolución por cada origen, vigencia, prioridad, `cantMinima`, redondeo COP y USD, solape rechazado, dos clientes compartiendo una lista.

**Hecho cuando**: criterios 1 a 10 de §12.

---

## Fase 3 — Pedidos (el core)

**Objetivo**: un distribuidor hace un pedido, bodega lo prepara y lo despacha, y el inventario se mueve solo y sin errores.

Módulo `app/modules/pedidos/`, usando los servicios de `inventario` y `precios`:

- [ ] `POST /pedidos` en una sola transacción: resuelve precio (y responde `precio_desactualizado` si el cuerpo trae otro), valida mínimo sobre el subtotal sin IVA y en la moneda del cliente (`pedido_minimo` con lo que falta), reserva stock de forma atómica (`stock_insuficiente` con el SKU) y congela precio e IVA en cada línea.
- [ ] `POST /pedidos/{id}/preparar`, `/despachar`, `/entregar`, `/cancelar`.
- [ ] Despacho por lotes FIFO, con **despacho parcial**: guarda `cantidadSolicitada`, libera la diferencia reservada y cierra el pedido con lo que salió.
- [ ] Dos ejes de estado: `estado` logístico y `estadoPago`. Transiciones válidas declaradas en un solo lugar.
- [ ] `GET /pedidos` paginado por cursor y filtrado en servidor por fecha, estado, cliente y bodega, respetando el alcance.
- [ ] Aviso de despacho parcial registrado en `correos` (el envío real llega en la Fase 5).
- [ ] Todo cambio de estado a `auditoria`.

**Frontend**: las tres pantallas que faltan —`nuevo` (carrito), `pedido` (detalle) y `preparar` (despacho por lote)—; `constants.js` con los dos ejes y sin `facturado` en el flujo logístico; `subtotal`, `impuestos` y `total` visibles juntos en toda vista con dinero; traducción de los códigos de error nuevos.

**Pruebas**: concurrencia (dos pedidos por la última unidad: uno pasa, el otro recibe `stock_insuficiente`), cancelación devuelve exactamente lo reservado, despacho parcial, mínimo de compra, precio desactualizado, idempotencia al crear.

**Hecho cuando**: criterios 11 a 13 y 20 a 22 de §12.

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

## Fase 5 — Permisos completos y tiempo real

- [ ] Permisos efectivos = rol ∪ extras − negados, con vencimiento; catálogo de permisos y pantalla de administración.
- [ ] Varios superadmin con sus cuatro reglas en transacción (nunca cero).
- [ ] Suplantación: token con `actuandoComo`, permisos como intersección, doble identidad en toda escritura.
- [ ] Change Streams → WebSocket, un tema por colección, filtro de alcance en el push, reconexión desde el último token.
- [ ] Envío real de correos desde el worker, detrás de una interfaz (SMTP de Gmail).

Hasta esta fase el frontend refresca por consulta periódica.

## Fase 6 — Resto de la operación

- [ ] Traslados entre bodegas: crear (reserva), despachar, recibir, cancelar.
- [ ] Devoluciones en cuatro pasos con responsable distinto en cada uno, verificado por permiso; la nota crédito incluye el IVA facturado.
- [ ] Importación de catálogo.

## Fase 7 — Cartera

- [ ] Factura al despachar, por lo despachado; una vigente por pedido (índice parcial).
- [ ] Abonos con comprobante en la base (máx. 5 MB, colección aparte) y confirmación de tesorería.
- [ ] Saldo y `estadoPago` actualizados en la misma transacción que confirma el abono.
- [ ] Decidir con la contadora el manejo de la tasa de cambio (`requerimientos-backend.md §15.1`).

## Aplazado, sin fecha

Producción y planta (congelado; sus colecciones existen desde la Fase 0), tienda web, consumidor de `colaSalida` e integraciones externas, informes.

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
