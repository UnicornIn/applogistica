# Requerimientos del backend de applogistica

Todo lo que hay que construir del lado del servidor para que el frontend que ya existe en `src/` funcione en producción como un software de logística: precios por distribuidor, control de IVA por cliente, inventario por lote con reserva real, permisos y cartera.

**El frontend ya está hecho.** Este documento no pide cambiarlo salvo donde es inevitable, y cuando lo pide lo dice con archivo y línea (§3.4). El servidor se diseña **para encajar en el contrato que el frontend ya tiene**, no al revés.

**Relación con `docs/prd/`.** El PRD es el análisis: qué hay hoy, qué falló en la plataforma anterior y cómo se migra. Este documento es la **especificación para construir**. Donde el PRD aporta profundidad se cita (`03`, `04`, `05`, `06`, `08`); lo que está aquí es suficiente para empezar a escribir código sin leer los otros once archivos.

**Qué es exigible.**

| | |
|---|---|
| **Obligatorio** | Sin esto no sale a producción |
| **Necesario** | Se puede diferir semanas, no meses |
| **Deseable** | Mejora real, sin urgencia |

Las rutas del código del frontend (`src/…`, `package.json`) son relativas a `applogistica/frontend/`; el servidor vive en `applogistica/backend/`. Todo lo que se afirma del código está verificado contra el archivo citado.

---

## 1. Punto de partida

**No hay backend.** No hay carpeta de servidor, ni dependencias de servidor en `package.json`, ni cliente HTTP, ni variables de entorno. Lo que cumple ese papel son dos archivos de demostración que lo declaran en su primera línea:

- `src/services/db.js` — 19 líneas sobre `localStorage` imitando una interfaz tipo Firestore.
- `src/services/auth.js` — seis cuentas en duro con clave `demo` en texto plano (`:2-9`).

Se construye desde cero. Es la posición más cómoda posible: no hay integración mal hecha que deshacer, y el frontend ya ejerce el modelo de datos, así que el contrato no se adivina.

**Lo que el frontend ya resuelve y el servidor tiene que respetar**: inventario por lote con FIFO, flujo de devoluciones en cuatro pasos con responsable distinto en cada uno, dos ejes de estado en los pedidos, suplantación de usuario, alertas de stock mínimo y planeación por consumo.

**Lo que el frontend hoy hace mal porque no hay servidor**: calcula precio, disponibilidad y permisos en el navegador. Los tres pasan al servidor.

---

## 2. Decisiones de arquitectura

Fijas. Una propuesta que las contradiga se rechaza aunque funcione.

**Motor: MongoDB Atlas, base `rizos_ops`, separada de la de producción actual.** Verificado contra el clúster el 2026-10-21: replica set de 3 miembros, MongoDB 8.0.34, transacciones probadas. Los datos son genuinamente documentales (`fechas{}`, `items[]`, `bom[]`), las transacciones multi-documento están disponibles sin trabajo extra y es el motor que el equipo ya opera. Usuario y rol propios, obligatorio.

**Servidor: Python con FastAPI.** Decidido el 2026-12-14, reemplaza la decisión anterior de Node con TypeScript. La razón es que el equipo ya conoce el stack: viene de `distribuidores`. Que el lenguaje sea el mismo **no significa reutilizar nada**: el código y los patrones de la plataforma anterior no se traen (§5.1, `docs/plan-fases-backend.md`).

- **Acceso a Mongo**: PyMongo en su versión asíncrona (o Motor), con sesiones y transacciones explícitas.
- **Validación y modelos**: Pydantic v2. Los montos se exponen como `Decimal` y se guardan como `Decimal128` de `bson`; nunca `float`.
- **Contraseñas**: argon2id, aceptando bcrypt `$2b$` heredado (§7).
- **Tiempo real**: WebSocket nativo de FastAPI, alimentado por Change Streams (§3.2).
- **Contrato con el frontend**: los enums y entidades de §4.1 se declaran una sola vez en Pydantic, y el frontend toma sus tipos del esquema OpenAPI que FastAPI genera. Es lo que sustituye al paquete de tipos compartido que justificaba Node: si el frontend pasa a TypeScript, los tipos se generan desde ese esquema y no se escriben a mano.

**Mongo no frena solo las fallas que hundieron la plataforma anterior.** Cinco puntos obligatorios:

1. **Validadores JSON Schema en todas las colecciones**, `validationLevel: "strict"`, `validationAction: "error"`. En la plataforma anterior el mismo estado llegó a tener tres grafías y el stock era a veces texto y a veces número.
2. **`Decimal128` en todo monto. Nunca `double`.** Un `double` acumulando pesos termina en centavos fantasma que no cuadran con la contabilidad.
3. **Transacciones explícitas** donde hay dinero o stock: crear pedido, despachar, recibir traslado, liberar lote, confirmar abono.
4. **Integridad referencial en la aplicación**, verificada dentro de la transacción, más un trabajo nocturno que busca huérfanos y avisa.
5. **Índices parciales, nunca `sparse` + `unique`.** En Mongo, `sparse` sí indexa un campo presente con valor `null`; solo omite los ausentes. Con `unique`, el segundo documento con `null` explícito falla por clave duplicada, y tanto la migración como los formularios escriben `null` constantemente.

```js
db.clientes.createIndex({ nit: 1 },
  { unique: true, partialFilterExpression: { nit: { $type: "string" } } });
```

**El servidor es la autoridad.** Precio, impuesto, disponibilidad, permiso, mínimo de compra y totales se resuelven en el servidor. El navegador puede previsualizar; lo que se guarda es siempre lo que el servidor calculó.

**Lo que se cobró se congela.** Precio unitario, tarifa de impuesto, moneda y origen del precio se copian al renglón del pedido al crearlo y no se recalculan nunca. El frontend ya depende de esto: la devolución reutiliza `items[].precio` tal cual (`src/modules/devoluciones/SolicitarDevolucion.jsx:19`).

**Las reglas son datos.** Quién paga impuesto, cuánto, quién ve qué, cuál es el mínimo y qué módulos están encendidos salen de colecciones y configuración. Ninguna de esas cosas puede exigir un despliegue.

---

## 3. Contrato con el frontend

### 3.1 Los cinco comportamientos que hay que respetar

`src/services/db.js` define la interfaz de la que depende todo el código de pantallas. El servidor y su adaptador la mantienen:

| Comportamiento | Dónde está hoy |
|---|---|
| **Suscripción, no petición.** `onSnapshot` entrega la colección y vuelve a emitir en cada cambio | `db.js`, `collection().onSnapshot` |
| **Actualización parcial por ruta con punto.** `update({'fechas.despachado': x})` escribe anidado | `db.js`, `setPath` |
| **`set` reemplaza el documento entero**, no hace merge | `db.js`, `doc().set` |
| **`update` sobre inexistente lanza `not_found`** | `db.js`, `doc().update` |
| **El error `invalid_argument` significa falta de permiso** y el frontend ya lo traduce al español | `src/lib/ui.js:8` |

El tercero merece una nota: varios formularios releen el documento y lo reescriben completo para no perder campos (`src/modules/clientes/ClienteForm.jsx:13-14`). Es un parche contra el `set` destructivo. **Cuando el servidor acepte `PATCH` real, ese parche se puede quitar**, pero el servidor debe soportar las dos formas desde el principio para no bloquear el frontend actual.

### 3.2 Tiempo real — **Obligatorio**

`onSnapshot` hoy resuelve local y sincrónicamente: la sensación de tiempo real del artefacto original se perdió en la conversión. Las insignias del menú (`src/lib/access.js:40-53`) y las colas de trabajo de bodega y facturación asumen datos frescos y hoy mienten.

Change Streams de Mongo alimentan un canal WebSocket con un tema por colección. **El filtro de alcance se aplica también al push**: un distribuidor no recibe por el canal el pedido de otro cliente. Reconexión con reintento escalonado y reenvío del delta desde el último token recibido, no de todo otra vez.

### 3.3 Carga inicial y paginación — **Obligatorio**

`src/hooks/useCollections.js:12-22` se suscribe a las 11 colecciones completas y no renderiza hasta que todas llegaron. `movimientos` es el libro mayor append-only del inventario: crece sin techo.

- `GET /snapshot` devuelve solo los **maestros**: `config`, `productos`, `insumos`, `clientes`, `usuarios`, `listasPrecio`. Son chicos y estables.
- `pedidos`, `movimientos`, `traslados`, `devoluciones` y `producciones` se piden **paginados y filtrados en el servidor**. El filtro de fechas que hoy aplica el navegador (`src/lib/rango.js`, usado en `src/modules/pedidos/Pedidos.jsx:21`) viaja como parámetro.
- El frontend tendrá que cambiar para pedirlas así. Es el único cambio estructural que este documento le exige, y es inevitable.

### 3.4 Cambios que el frontend sí necesita

No se pueden evitar. Se listan para que estén presupuestados.

| Archivo | Cambio |
|---|---|
| `src/services/db.js` | Reescritura contra el servidor, conservando la interfaz |
| `src/services/auth.js` | Login real; desaparecen las cuentas en duro |
| `src/lib/inventory.js:47` `addMov` | Pasa a llamar endpoints; deja de escribir `movimientos` |
| `src/lib/inventory.js:7-37` | `stockMap`, `stock`, `reservado`, `dispB` leen del servidor |
| `src/lib/inventory.js:61-66` `precioCliente` | El precio lo resuelve el servidor |
| `src/lib/constants.js:4-7` | `facturado` sale del eje logístico; aparece `entregado` |
| `src/modules/pedidos/Pedidos.jsx:11-17` | Filtros contra los dos ejes |
| `src/modules/traslados/TrasladoDetalle.jsx:18,22` | Despachar y recibir → endpoints |
| `src/modules/devoluciones/DevolucionDetalle.jsx:18,43,60` | Aprobar, recibir, nota crédito → endpoints |
| `src/modules/shopify/shopify.js:41-45` · `src/modules/catalogo/importCatalogo.js:27-32` | Importaciones → endpoints |

**Nombres: se conservan los del frontend.** `bodega`, `descuento`, `creado`, `precios{}` se mantienen para no tocar archivos sin necesidad. Solo se renombra donde hay razón fuerte: `lineasDespacho[{clase,item,lote,cant}]` → `despacho[{clase,sku,lote,cant}]`, porque `item` es ambiguo con los insumos.

`clientes.precios{}` **se conserva como campo de solo lectura**: lo llena el servidor desde las listas vigentes, para que la pestaña de precios (`src/modules/clientes/Cliente.jsx:48-51`) siga funcionando sin cambios mientras se construye la pantalla de listas.

### 3.5 Huecos del frontend

Revisión campo por campo del modelo de §4 y las reglas de §5 contra `src/`. Nada de esto bloquea construir el backend, pero **sin esto el dato que el servidor espera no tiene por dónde entrar ni por dónde verse**, y la plataforma quedaría a medias.

**a) Campos que no tienen dónde capturarse**

| Formulario | Falta | Qué guarda hoy |
|---|---|---|
| `ProductoForm.jsx:13` | `ivaPct`, `unidad`, `pesoNetoG`, `pesoBrutoG` | Solo `nombre`, `linea`, `presentacion`, `pvp`, `activo`, `stockMin`, `bom` |
| `ClienteForm.jsx:14` | `aplicaIva`, `moneda`, `tipoDocumento`, `digitoVerificacion`, `razonSocial`, `pais`, `emailFacturacion`, `regimenIva`, `responsabilidadFiscal` | Tiene `nit` suelto y nada fiscal más |
| `Configuracion.jsx:15` | `monedas`, `ivaPctPorDefecto`, `modulos` | Bodegas, bodega de planta, bodega web, correo y días objetivo |
| `UsuarioForm.jsx:24` | `alcance.bodegas[]`, `alcance.clientes[]`, `permisosExtra`, `permisosNegados`, `esSuperadmin` | Un solo `bodegaId` y un solo `clienteId`, sin permisos |

Los dos primeros son los que el negocio pidió: **sin `ivaPct` en el producto y `aplicaIva` en el cliente, la regla de §5.2 no tiene de dónde leer**. Mientras tanto, el servidor usa `config.ivaPctPorDefecto` y asume `aplicaIva: true`, que es el estado de hoy.

**b) El impuesto no se muestra en ninguna parte**

El frontend pinta un solo número por pedido, `p.total`, y nunca lo descompone: `PedidosTable.jsx:13`, `Pedidos.jsx:26`, `Facturacion.jsx:35,42`, `Cliente.jsx:20,26`, `SolicitarDevolucion.jsx` en el selector de pedido. **No existe `subtotal` ni `impuestos` en ninguna vista.** Las tres cifras de §5.3 tienen que aparecer juntas en todas ellas, más en el detalle de pedido y el carrito, que hoy no existen.

**c) Precio personalizado: existe la mitad**

La pestaña de precios (`Cliente.jsx:37-54`) ya tiene la forma correcta —PVP, con descuento general, precio especial— y conserva bien los precios de productos inactivos al guardar (`:41`). Le falta: la **pantalla de listas de precio**, que no existe en ningún menú (`access.js:19-37`, grupo Maestros); el selector para asignar una lista existente, que es lo que evita teclear la misma tabla dos veces; la moneda y la vigencia; la columna de **precio efectivo y su origen**, sin la cual nadie puede verificar qué se le va a cobrar al cliente; `cantMinima`; y el enlace al historial.

**d) Lo que el modelo nuevo rompe y hay que arreglar**

| Dónde | Qué pasa |
|---|---|
| `DevolucionDetalle.jsx:15` | Calcula el valor de la nota crédito como `Σ cant × precio`. Con `precio` ya definido como base **sin** impuesto (§5.3), **la nota crédito saldría sin IVA**. Debe reflejar lo facturado: hay que sumar `ivaUnitario` |
| `SolicitarDevolucion.jsx:19` | Copia solo `sku`, `precio` y `cant` del pedido. Tiene que copiar también `ivaPct` e `ivaUnitario`, o el paso anterior no se puede calcular |
| `DevolucionDetalle.jsx:36` | Lee `ped.lineasDespacho` buscando por `x.item`. Pasa a `despacho` y `sku` (§3.4) |
| `src/lib/constants.js:4-7` | `FLOW`, `EST` y `flowIdx` tratan `facturado` como paso logístico y no conocen `entregado`. Afecta a `Pipe` y `EstChip` (`ui.jsx:13,17`) y a los filtros de `Pedidos.jsx:11-17` |
| `src/lib/format.js:3` | `money()` fija COP y redondea a entero. Con listas en otra moneda, 17,90 se vuelve 18 |
| `src/lib/ui.js:8` | Solo traduce `invalid_argument`. Los otros ocho códigos de §6.5 caerían como texto crudo, justo los que traen el dato útil: qué renglón no tiene stock, cuánto falta para el mínimo, cuál es el precio vigente |
| `DevolucionDetalle.jsx:64` | El texto nombra un sistema externo concreto (§9) |

**e) Pantallas que no existen**

`nuevo` (carrito), `pedido` (detalle) y `preparar` (despacho por lote) están en la navegación pero no tienen módulo: caen en el marcador "no portado" (`registry.jsx:21,23`). `S.cart` existe en el estado global y nadie lo llena (`store.js:6`). Son los tres puntos donde viven el precio por cliente, el impuesto, el mínimo de compra y la asignación de lotes: **el backend de pedidos no tiene contra qué validarse hasta que existan.**

Tampoco existen: administración de permisos, listas de precio, cartera (saldos, abonos, subida de comprobante) ni indicador de sincronización (§9).

**f) Plomería**

Sin clave de idempotencia al crear (§6.4), sin indicador de "sin conexión" para el canal en vivo (§3.2) y sin paginación (§3.3). Los tres son del adaptador, no de las pantallas.

---

## 4. Modelo de datos

Español, camelCase, iguales a los del frontend cuando ya existen. `_id` textual donde el frontend ya genera identificadores.

### 4.1 Enums canónicos

**Los únicos valores válidos.** Cualquier documento que difiera está equivocado.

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

**Dos ejes de estado, no uno.** Hoy `facturado` es el último paso del flujo logístico (`src/lib/constants.js:6`), lo que hace imposible representar "despachado y facturado pero sin pagar", que es exactamente el caso del crédito. `facturado` se va a `estadoPago`, y nace `entregado` para cerrar el ciclo logístico. El alias histórico `asignado` (`src/lib/constants.js:4`) desaparece: se normaliza a `recibido`.

Hacer esta separación **antes** de cualquier trabajo de cartera. Después cuesta el triple.

### 4.2 Maestros

```js
// config — dos documentos de id fijo
{ _id: "general",
  bodegas: [{ id, nombre, tieneInsumos, activo }],
  bodegaPlanta, bodegaWeb, correoFacturacion, objetivoDias,
  monedas: { COP: { escala: 0 }, USD: { escala: 2 } },
  ivaPctPorDefecto: Decimal128("19"),
  modulos: { produccion: false, tiendaWeb: false } }     // §11

// productos — _id = SKU, inmutable tras crearse (ProductoForm.jsx:18)
{ _id: "RF-001", nombre, linea, presentacion,
  pvp: Decimal128, activo: true,
  stockMin: { bog: 10 }, bom: [{ insumo, cant: Decimal128 }],
  ivaPct: Decimal128("19"),              // la tarifa es del PRODUCTO
  unidad, pesoNetoG, pesoBrutoG,
  identificadoresExternos: {},           // §9
  creadoEn, actualizadoEn }

// insumos
{ _id, nombre, unidad, stockMin: Decimal128 }

// clientes
{ _id, nombre, tipo, nit, digitoVerificacion, tipoDocumento, razonSocial,
  ciudad, direccion, pais, contacto, telefono, email, emailFacturacion,
  bodegaId,                              // obligatoria (ClienteForm.jsx:33)
  descuentoPct: Decimal128, pedidoMinimo: Decimal128,
  moneda: "COP",
  aplicaIva: true,                       // §5.2 — hoy true para todos
  regimenIva, responsabilidadFiscal,
  precios: {},                           // derivado, solo lectura (§3.4)
  identificadoresExternos: {},           // §9
  activo: true, creadoEn, idLegado }
```

`bodegas` sigue embebido en `config/general` porque el frontend lo lee así (`src/lib/data.js`, `bodegas()`). No escala ni permite integridad referencial, pero cambiarlo obliga a tocar una docena de archivos sin beneficio inmediato. **Deseable**, no ahora.

### 4.3 Usuarios y permisos

```js
// roles — plantillas
{ _id: "bodega", nombre: "Bodega", esSistema: true,
  permisos: ["pedidos.ver", "pedidos.despachar", "inventario.ver",
             "traslados.despachar", "traslados.recibir",
             "devoluciones.recibir", "kardex.ver"] }

// usuarios
{ _id, email, passwordHash, nombre,
  rolId, etiqueta,
  esSuperadmin: false,
  permisosExtra:   [{ permiso, motivo, venceEn, otorgadoPor }],
  permisosNegados: [{ permiso, motivo, venceEn, otorgadoPor }],
  alcance: { bodegas: ["bog"], clientes: [] },
  activo: true, asignadoPor, creadoEn, ultimoAcceso, debeRehashear }

// permisos — catálogo, para pintar la pantalla de administración
{ _id: "pedidos.despachar", descripcion, grupo: "Pedidos" }
```

```
permisos efectivos = (permisos del rol) ∪ permisosExtra − permisosNegados
```

El rol se lee **en vivo**; sus permisos nunca se copian al usuario, para que cambiar la plantilla se propague solo. `venceEn` cubre el reemplazo por vacaciones sin dejar el poder abierto. `alcance.bodegas` y `alcance.clientes` son arreglos: hoy `usuarios.bodegaId` admite una sola bodega (`src/modules/usuarios/UsuarioForm.jsx:24`) y eso no alcanza.

El catálogo completo de permisos está en `docs/prd/04 §A2` y es cerrado: todo permiso que se cite existe ahí, y todo lo de ahí se usa.

**Varios superadmin** por campo en documento, con cuatro reglas verificadas en transacción: solo un superadmin nombra a otro; **nunca puede quedar cero**; nadie se quita el propio; todo cambio va a `auditoria`. El primero se crea por semilla, no por interfaz.

**Suplantación.** Ya existe en el frontend (`src/components/Shell.jsx:30-35`) y es útil. El token lleva `actuandoComo`, toda escritura registra **las dos identidades**, y los permisos efectivos son la **intersección** de los del suplantador y los del suplantado: suplantar nunca escala privilegios.

### 4.4 Precios

```js
// listasPrecio
{ _id: "LP-EXPORT-01", nombre, moneda: "USD",
  vigenteDesde, vigenteHasta: null, activa: true,
  items: [{ sku, precio: Decimal128, cantMinima: 1 }],
  creadaPor, creadaEn }

// clienteListas — asignación con vigencia
{ _id, clienteId, listaId, prioridad: 0, desde, hasta }

// precioCambios — historial
{ _id, listaId, sku, precioAntes: Decimal128, precioDespues: Decimal128,
  usuarioId, motivo, creadoEn }
```

`items` embebido: son decenas de renglones, se leen juntos y se actualizan en bloque.

Contra el solape de vigencias hace falta trabajo explícito, porque ningún índice de Mongo expresa "rangos que no se crucen":

```js
db.clienteListas.createIndex({ clienteId: 1, prioridad: 1, desde: 1 }, { unique: true });
```

y, al asignar, verificar **dentro de la transacción** que no exista otra del mismo cliente y prioridad cuyo rango `[desde, hasta)` se cruce. Este orden de campos es el canónico. Merece prueba automatizada propia.

`precioCambios` se escribe **en la misma transacción** que modifica la lista. Nunca después, nunca desde el cliente.

### 4.5 Pedidos

```js
{ _id: "OC-261020-A1B2", clienteId, bodegaId,
  estado: "recibido", estadoPago: "sin_facturar",
  moneda: "COP",
  subtotal: Decimal128,       // Σ de líneas, SIN impuesto
  impuestos: Decimal128,
  total: Decimal128,          // subtotal + impuestos, siempre
  items: [{ sku, nombreSnapshot, cant,
            precio: Decimal128,        // SIN impuesto. Ver §5.3
            ivaPct: Decimal128,
            ivaUnitario: Decimal128,
            subtotalLinea: Decimal128, // precio × cant
            listaPrecioId, origenPrecio }],
  despacho: [{ clase: "pt", sku, lote, cant }],
  cantidadSolicitada: {},     // por sku, cuando el despacho es parcial
  nota, direccionEntrega,
  creadoPor, actuandoComo,
  fechas: { recibido, preparacion, despachado, entregado, cancelado },
  creadoEn }
```

`origenPrecio` ∈ `"lista"` | `"especial"` | `"descuento"` | `"pvp"`. Cada línea histórica explica de dónde salió su precio sin tener que reconstruirlo.

### 4.6 Inventario y reservas

Cuatro colecciones. La separación es deliberada: los **saldos** van por lote, porque FIFO y trazabilidad lo exigen; la **reserva** va por SKU, porque así es como el frontend pregunta la disponibilidad (`src/lib/inventory.js:36`).

```js
// movimientos — APPEND ONLY, nunca update ni delete
{ _id, tipo, bodegaId, ref, nota, usuarioId, fecha, idempotencyKey,
  lineas: [{ clase: "pt"|"in", item, lote: "-", cant: Decimal128 }] }
  // cant negativa = salida

// saldos — por LOTE
{ _id: "bog|pt|RF-001|L-2601", bodegaId, clase, item, lote,
  cant: Decimal128, desde }

// disponible — por SKU
{ _id: "bog|pt|RF-001", bodegaId, clase, item,
  enStock: Decimal128,      // Σ saldos
  reservado: Decimal128,    // Σ reservas activas
  disponible: Decimal128 }  // MANTENIDO, no calculado

// reservas — una por origen, para poder liberarla
{ _id, tipo: "pedido"|"traslado", refId, bodegaId, clase, item,
  cant: Decimal128, estado: "activa"|"liberada", creadaEn, liberadaEn }
```

`disponible` se mantiene materializado en vez de calcularse: es lo que permite la condición atómica de §6.4 sin `$expr`, y es lo que hace la reserva segura.

**El append-only se hace cumplir con permisos de Atlas**, con un rol sin `update` ni `delete` sobre `movimientos`. Una convención que solo vive en el código se rompe sola.

**Invariantes. Trece eventos, sin excepciones:**

| Evento | `enStock` | `reservado` | `disponible` | Movimiento |
|---|---|---|---|---|
| Crear pedido | — | `+q` | `−q` | ninguno |
| Despachar pedido | `−q` | `−q` | — | `despacho_pedido` |
| Cancelar pedido activo | — | `−q` | `+q` | ninguno |
| Crear traslado | — | `+q` | `−q` | ninguno |
| Despachar traslado | `−q` | `−q` | — | `traslado_salida` |
| Recibir traslado (destino) | `+q` | — | `+q` | `traslado_entrada` |
| Cancelar traslado pendiente | — | `−q` | `+q` | ninguno |
| Devolución recibida vendible | `+q` | — | `+q` | `devolucion` |
| Lote liberado por calidad | `+q` | — | `+q` | `produccion_entrada` |
| Lote rechazado | — | — | — | ninguno |
| Consumo de empaque | `−q` | — | `−q` | `consumo_insumos` |
| Venta web importada | `−q` | — | `−q` | `venta_web` |
| Ajuste de conteo | `±q` | — | `±q` | `ajuste_conteo` |

Las dos últimas filas y las dos de producción corresponden a módulos hoy apagados (§11). **Los tipos de movimiento se crean igual**, porque el inventario de esas bodegas sigue siendo válido y el kardex los lee.

### 4.7 Traslados, devoluciones

Traducción directa de lo que el frontend ya escribe, con los enums de §4.1 validados por esquema.

El flujo de devoluciones tiene cuatro pasos con **responsable distinto en cada uno** (`src/modules/devoluciones/constants.js:3-8`): solicita el distribuidor, aprueba el superadmin, recibe bodega, cierra facturación con la nota crédito. Esa separación de funciones es una decisión de control interno, no un detalle de interfaz: el servidor la verifica por permiso en cada paso.

### 4.8 Cartera

Hoy el frontend guarda `pedidos.factura = {numero, fecha}` y `devoluciones.notaCredito = {numero, fecha}`, escritos a mano. Nada más: no hay saldo, no hay abonos, no hay forma de saber quién debe.

**El flujo es uno solo, y eso es lo que lo hace construible.** Decidido:

```
pedido despachado → se factura LO DESPACHADO → la factura nace como
cuenta por cobrar → el cliente abona contra la cartera → saldo cero
```

| Paso | Qué pasa | `estadoPago` |
|---|---|---|
| Pedido creado | Nada de cartera todavía | `sin_facturar` |
| Bodega despacha | Se puede facturar. **Nunca antes**: facturar sin despachar crea una cuenta por cobrar sobre mercancía que no salió | `sin_facturar` |
| Se emite la factura | Por las cantidades **realmente despachadas**, no las pedidas. `saldo = total` | `facturado` |
| Entra un abono y tesorería lo confirma | `saldo −= monto`, en la misma transacción | `parcial` |
| El saldo llega a cero | | `pagado` |
| Nota crédito total | La factura pasa a `anulada` y se libera el índice parcial, lo que permite refacturar | `anulado` |

**Una factura vigente por pedido.** No hay facturación parcial: el pedido se factura una sola vez, por lo que salió de bodega. Esto es lo que permite que el índice parcial de abajo sea correcto y simple, y es la razón por la que vale la pena estandarizar el proceso ahora: cuando más adelante haya que conectar un sistema contable externo, hay **un** camino que automatizar, no cinco casos particulares.

Todo documento de cartera queda listo para llevar su identidad externa (§9) desde el día uno, aunque hoy el número se escriba a mano en la pantalla.

```js
// facturas
{ _id, pedidoId, intento: 1,
  numero, prefijo,
  estado: "borrador",            // borrador|vigente|anulada
  fecha, fechaVencimiento,
  moneda, trm: Decimal128,
  subtotal, impuestos, total, saldo: Decimal128,
  idempotencyKey, identificadoresExternos: {},
  creadaEn }

// abonos
{ _id, facturaId, monto: Decimal128, moneda, trm, montoCop: Decimal128,
  fechaPago, metodo,
  comprobanteId, comprobanteSubidoPor,
  estado: "pendiente",           // pendiente|confirmado|rechazado
  confirmadoPor, confirmadoEn, motivoRechazo,
  idempotencyKey, creadoEn }

// comprobantes — los bytes, aparte del abono
{ _id, abonoId, nombre, tipoMime, tamanoBytes,
  modo: "db",                    // "db" hoy, "url" cuando haya almacenamiento
  datos: BinData, url: null,
  subidoPor, creadoEn }
```

**Los comprobantes de pago van en la base de datos**, decidido, para no bloquear la cartera esperando a que exista almacenamiento de archivos. Dos condiciones, porque Mongo no está hecho para esto:

- **Tope de 5 MB por archivo**, validado en el esquema. El límite duro de un documento de Mongo es 16 MB y un comprobante es una foto o un PDF de una página: 5 MB sobra y deja margen.
- **Los bytes van en su propia colección**, `comprobantes`, referenciada por el abono. Si viven dentro del documento del abono, toda consulta de cartera arrastra los archivos y la lista de abonos se vuelve lentísima. Nunca se devuelven en una lista: solo al pedir un comprobante concreto.

El campo `modo` existe para que mover los archivos a almacenamiento de objetos más adelante sea cambiar `"db"` por `"url"` en los documentos nuevos y correr una migración para los viejos, **sin tocar el esquema del abono ni las pantallas**. Es la diferencia entre una decisión diferida y una decisión que hay que deshacer.

```js
// solo UNA factura no anulada por pedido; las anuladas conviven
db.facturas.createIndex({ pedidoId: 1 },
  { unique: true, partialFilterExpression: { estado: { $in: ["borrador", "vigente"] } } });
```

El índice parcial es deliberado: un índice único simple sobre `pedidoId` impediría **volver a facturar después de una nota crédito**. La clave de idempotencia incluye el número de intento, para que refacturar genere una clave nueva y determinista y un reintento por caída de red reuse la misma.

`facturas.saldo` baja **solo con abonos confirmados**, y el descuento va en la misma transacción que la confirmación. Saldo cero → `estadoPago: "pagado"`; parcial → `"parcial"`. El cliente sube el comprobante y tesorería confirma: dos personas distintas, igual que en devoluciones.

Con esto el sistema **controla cartera aunque la factura se emita a mano** y su número se escriba en la pantalla. Eso ya da valor, sin depender de nadie.

### 4.9 Auditoría, cola de salida y correos

```js
// auditoria — precios, permisos, estados de pedido, ajustes de inventario
{ _id, entidadTipo, entidadId, accion, antes, despues,
  usuarioId, actuandoComo, motivo, ip, fecha }

// colaSalida — patrón outbox hacia sistemas externos (§9)
{ _id, tipo, entidadId, operacion, payload,
  estado: "pendiente",           // pendiente|enviando|ok|error|descartado
  intentos: 0, maxIntentos: 5,
  proximoIntento, ultimoError, codigoRespuesta,
  idempotencyKey, creadoEn, actualizadoEn }

// correos
{ _id, tipo, destinatario, asunto, entidadTipo, entidadId,
  estado: "pendiente",           // pendiente|enviado|rebotado|fallido
  proveedorId, error, creadoEn, enviadoEn }
```

`correos` no es opcional: la plataforma anterior manda SMTP sin registrar nada, así que cuando un correo no llega no hay forma de saberlo.

**Proveedor: el mismo que usa hoy `distribuidores`** — SMTP de Gmail sobre SSL en el puerto 465, con contraseña de aplicación y remitente propio. Decidido. No cuesta nada y ya funciona. Tres consecuencias que conviene tener presentes:

- **El envío va detrás de una interfaz**, no incrustado en los endpoints. Cambiar de proveedor después debe ser escribir un adaptador, no tocar diez archivos. La plataforma anterior llama a `enviar_correo()` desde dentro de las rutas y por eso hoy no se puede cambiar nada.
- **SMTP no avisa de rebotes.** `correos.estado` solo puede distinguir `enviado` de `fallido` en el momento del envío; `rebotado` quedará siempre vacío hasta que haya un proveedor con notificaciones. El campo se deja igual para no migrar después.
- **Gmail tiene tope diario de envíos.** Para avisos de operación sobra; el día que haya envíos masivos a clientes, hay que mover a un proveedor transaccional. Por eso la interfaz del primer punto.

La contraseña de ese buzón **se imprime en texto plano** en los registros de la plataforma actual. Hay que rotarla antes de reutilizarla aquí (§7).

### 4.10 Importaciones web

```js
{ _id: "#1001", fecha, movimientoId }   // pedidosWebImportados
```

Índice único sobre `_id`: idempotencia exacta y sin techo, frente al arreglo recortado a 8000 elementos que usa hoy el frontend (`src/modules/shopify/shopify.js:44`).

### 4.11 Producción

Las colecciones y los enums se crean (§11), con validadores. No se construyen sus endpoints ahora.

---

## 5. Reglas de negocio

### 5.1 Precio por distribuidor — **Obligatorio**

Es el requisito que el negocio pidió por nombre.

Hoy el frontend lo resuelve así (`src/lib/inventory.js:61-66`):

```js
precioCliente(c, sku) = c.precios[sku] ?? round(pvp × (1 − descuento/100))
```

Funciona para un cliente y se queda corto para la operación real: dos clientes con las mismas condiciones obligan a teclear la misma tabla dos veces, no hay vigencia, no hay moneda y no queda registro de quién cambió qué. El parche de la plataforma anterior ya tropezó con eso: dos clientes comparten la misma lista de exportación y mantenerla por cliente significaba editarla dos veces.

**Resolución, en el servidor, en este orden:**

```
precio(cliente, sku, fecha, cant):
  1. lista asignada al cliente, vigente en `fecha`, de mayor prioridad,
     con renglón para `sku` y la mayor `cantMinima ≤ cant`   → ese precio
  2. precio especial propio del cliente para ese sku          → ese precio
  3. pvp × (1 − descuentoPct/100)                             → redondeado por moneda
  moneda = la de la lista, o la del cliente
```

El resultado se congela en la línea con `listaPrecioId` y `origenPrecio`.

**El precio nunca se acepta desde el cuerpo de la petición.** La plataforma anterior lo hacía y es su deuda conocida más cara: el cliente podía mandar el precio que quisiera. Aquí el servidor lo resuelve y, si el cuerpo trae un precio distinto al vigente, responde `precio_desactualizado` con el precio correcto para que la pantalla lo muestre y el usuario confirme. Un precio que cambió en mitad de un pedido no se aplica en silencio ni se rechaza sin explicación.

### 5.2 IVA: quién paga y quién no — **Obligatorio**

El frontend **hoy no tiene impuesto en ninguna parte**: `pedidos.total` es un número suelto y no hay forma de saber si lo incluye.

En la plataforma nueva **todos los clientes lo pagan**. Eso es un estado del negocio hoy, no una ley: el diseño permite cambiarlo sin tocar código.

| Nivel | Campo | Por qué ahí |
|---|---|---|
| Producto | `productos.ivaPct` | La tarifa depende del bien, no del comprador |
| Cliente | `clientes.aplicaIva` | Exportación y exentos. **Hoy `true` para todos** |
| Línea del pedido | `items[].ivaPct`, `items[].ivaUnitario` | Congelado. Lo cobrado no cambia porque después cambie la tarifa |

```
ivaPct de la línea = cliente.aplicaIva ? producto.ivaPct : 0
```

El valor por defecto para productos nuevos sale de `config/general.ivaPctPorDefecto`. **El número 19 no se escribe en el código**, ni en el servidor ni en el frontend. Si cambia la tarifa, si un cliente deja de pagar o si una línea de producto cambia de régimen, es un cambio de dato y se audita.

Cuando un cliente no paga, el campo de impuesto **va en cero, no ausente**. Omitirlo hace imposible distinguir "no paga" de "se nos olvidó calcularlo".

### 5.3 La invariante del dinero — **Obligatorio**

La plataforma anterior mostraba el mismo pedido con tres totales distintos según la pantalla, y llegó a cobrar el IVA dos veces, porque el precio unitario guardado ya incluía el impuesto mientras el impuesto viajaba además en su propio campo. Al leerlos juntos, se sumaba de nuevo.

**Regla, sin excepciones: `items[].precio` es siempre la base gravable, sin impuesto.** Nunca un precio con impuesto incluido. De ahí salen cuatro igualdades que la API garantiza y que se verifican con prueba automatizada:

```
subtotalLinea  = precio × cant
ivaUnitario    = precio × ivaPct / 100
subtotal       = Σ subtotalLinea
impuestos      = Σ (ivaUnitario × cant)
total          = subtotal + impuestos
```

Toda respuesta que lleve dinero trae **los tres agregados** —`subtotal`, `impuestos`, `total`— nunca solo el total. Una pantalla no debe poder equivocarse al recomponerlos, y un consumidor externo tampoco.

**Redondeo.** La escala sale de `config/general.monedas`: COP a 0 decimales, USD a 2. Modo medio hacia arriba, declarado una sola vez en una utilidad compartida. Se redondea al calcular el precio unitario y al totalizar cada línea; los agregados suman valores ya redondeados, para que el total cuadre con la suma visible. Conservar un `round()` a entero para todas las monedas convierte 17,90 en 18: es la falla de la plataforma anterior reproducida.

### 5.4 Mínimo de compra — **Obligatorio**

`clientes.pedidoMinimo` existe en el frontend, se muestra (`src/modules/clientes/Cliente.jsx:23`) y **no se valida en ninguna parte**. Se valida en el servidor, dentro de la misma transacción que crea el pedido, **sobre el subtotal sin impuesto**, para que el criterio no dependa de si el cliente tributa y para que el impuesto no infle el total haciendo pasar pedidos que no alcanzan el mínimo.

Un cliente que cotiza en otra moneda no se compara contra un mínimo expresado en pesos: o el mínimo está en la moneda del cliente, o no aplica. Comparar monedas distintas rechaza todos los pedidos de ese cliente.

### 5.5 Negativos

| Clase | Política | Por qué |
|---|---|---|
| `pt` producto terminado | **Nunca negativo.** La operación se rechaza | Es lo que se vende; un negativo es stock inventado |
| `in` insumo y empaque | **Permitido con aviso** | Ya ocurre: la planta produce antes de registrar la entrada de empaque (`src/modules/produccion/OrdenDetalle.jsx:24-26`). Bloquearlo detendría la producción |
| Venta web | Importar lo que alcance y **reportar el faltante** | La venta ya ocurrió afuera; el faltante es un problema de conteo que hay que ver, no esconder. Hoy el frontend inventa un lote negativo (`src/modules/shopify/shopify.js:38`) |

### 5.6 Despacho parcial — **Obligatorio**

Bodega despacha menos de lo pedido con frecuencia. La regla está decidida y es la más simple posible:

1. El pedido guarda `cantidadSolicitada` aparte de lo realmente despachado. El dato tiene que quedar desde el primer día o después no hay forma de reconstruirlo.
2. La reserva se libera por la diferencia: el stock que no salió vuelve a estar disponible para otro cliente de inmediato.
3. **Se factura lo despachado**, nunca lo pedido. No hay nota crédito por la diferencia, porque nunca se facturó de más.
4. **Al cliente se le avisa** de qué renglones salieron incompletos y en cuánto, con un correo registrado en `correos` y visible en el detalle del pedido.
5. El pedido se cierra con lo que salió. La diferencia **no queda pendiente** ni genera un pedido de respaldo: si el cliente la quiere, hace un pedido nuevo.

El punto 3 es lo que evita la nota crédito, y el 5 es lo que evita una cola de faltantes que nadie gestiona. Los dos juntos son la razón por la que este flujo se puede automatizar después sin casos especiales.

---

## 6. API

### 6.1 Escritura genérica frente a endpoints de negocio

Exponer `POST/PUT/PATCH` sobre cualquier colección es lo que permitió que el frontend escribiera movimientos de inventario directamente (`src/lib/inventory.js:47`). Se corta.

**Colecciones con CRUD genérico**, siempre con permiso:

```
config  productos  insumos  clientes  usuarios  roles
listasPrecio  clienteListas  solicitudes
```

**Colecciones de escritura exclusiva por endpoint de negocio** — el CRUD genérico las rechaza con `coleccion_protegida`:

```
pedidos  movimientos  saldos  disponible  reservas
traslados  devoluciones  producciones
facturas  abonos  comprobantes  colaSalida  auditoria  precioCambios
```

**Campos protegidos** aunque su colección acepte escritura genérica:

| Colección | Campo | Quién puede |
|---|---|---|
| `usuarios` | `esSuperadmin` | Otro superadmin |
| `usuarios` | `permisosExtra`, `permisosNegados` | `usuarios.permisos` |
| `clientes` | `precios` | Nadie: lo deriva el servidor de las listas |
| `clientes`, `productos` | `identificadoresExternos` | Solo el proceso de sincronización |
| `productos` | `_id` | Inmutable tras crearse |

### 6.2 Endpoints

```
POST   /auth/login · /auth/refresh · /auth/recuperar · /auth/restablecer
GET    /auth/me                    → usuario + permisos efectivos + alcance
POST   /auth/invitaciones

GET    /snapshot                   → solo maestros, filtrados por alcance
WS     /stream                     → push por Change Streams

GET    /:coleccion                 → lectura paginada y filtrada por alcance
POST   /:coleccion                 → solo colecciones de escritura genérica
PUT    /:coleccion/:id             → ≡ doc().set   (reemplazo completo)
PATCH  /:coleccion/:id             → ≡ doc().update (rutas con punto)
DELETE /:coleccion/:id

GET    /precios/resolver           → precio, ivaPct y moneda para cliente+sku+cant
POST   /pedidos                            crea, valida y reserva
POST   /pedidos/:id/despachar              lotes FIFO, movimiento, libera reserva
POST   /pedidos/:id/entregar
POST   /pedidos/:id/cancelar               libera reserva
POST   /traslados · /:id/despachar · /:id/recibir · /:id/cancelar
POST   /devoluciones · /:id/aprobar · /:id/recibir · /:id/nota-credito
POST   /inventario/ajuste · /inventario/entrada-insumos
POST   /importar/web · /importar/catalogo
POST   /facturas · /facturas/:id/anular
POST   /abonos · /abonos/:id/confirmar
POST   /abonos/:id/comprobante · GET /comprobantes/:id
```

`GET /precios/resolver` existe para que el carrito pueda previsualizar sin adivinar. Es de solo lectura y no reserva nada.

### 6.3 La transacción que no puede faltar

```python
with client.start_session() as s:
    with s.start_transaction():
        # 1. el precio SIEMPRE lo resuelve el servidor
        precio, iva_pct, lista_id, origen = precio_vigente(cliente, sku, hoy, cant)

        # 2. mínimo sobre el subtotal SIN impuesto, en la moneda del cliente
        if subtotal < cliente["pedidoMinimo"]:
            raise PedidoMinimo(faltante=cliente["pedidoMinimo"] - subtotal)

        # 3. reserva atómica: `disponible` ya descuenta lo reservado por otros
        d = db.disponible.find_one_and_update(
            {"_id": f"{bodega}|pt|{sku}", "disponible": {"$gte": cant}},
            {"$inc": {"reservado": cant, "disponible": -cant}},
            session=s, return_document=AFTER)
        if d is None:
            raise StockInsuficiente(sku=sku, pedido=cant)

        db.reservas.insert_one({...,"estado": "activa"}, session=s)
        db.pedidos.insert_one(pedido, session=s)   # precio e ivaPct congelados
```

Al despachar, una sola transacción descuenta `enStock`, baja `reservado`, marca la reserva liberada, elige lotes FIFO e inserta el movimiento. Al cancelar, solo libera la reserva.

**Reintentar ante `TransientTransactionError` es obligatorio.** Mongo aborta transacciones en conflicto de escritura y espera que el cliente reintente; sin eso, dos pedidos simultáneos del mismo producto fallan sin motivo aparente.

### 6.4 Idempotencia — **Obligatorio**

Toda operación de creación acepta una clave de idempotencia en cabecera. Si la clave se repite, el servidor devuelve el **mismo documento** y no crea otro. Cubre el doble clic, el reintento de red y el reenvío de un trabajador. Sin esto, un pedido duplicado por una conexión intermitente es cuestión de tiempo.

### 6.5 Catálogo de errores

El frontend ya traduce `invalid_argument` como falta de permiso (`src/lib/ui.js:8`); se conserva. Los demás llevan datos, no solo texto: un error de stock que no dice **qué renglón** falló obliga al operario a adivinar.

| Código | Cuándo | Trae |
|---|---|---|
| `invalid_argument` | Sin permiso o dato inválido | — |
| `not_found` | Documento inexistente | — |
| `stock_insuficiente` | Reserva o despacho sin saldo | `sku`, `pedido`, `disponible` |
| `pedido_minimo` | Subtotal bajo el mínimo | `minimo`, `subtotal`, `faltante` |
| `precio_desactualizado` | El precio cambió al enviar | `sku`, `precioEnviado`, `precioVigente` |
| `coleccion_protegida` | CRUD genérico sobre colección de negocio | `coleccion` |
| `conflicto_version` | Escritura concurrente | `versionActual` |
| `vigencia_solapada` | Asignación de lista que se cruza | `listaId`, `desde`, `hasta` |
| `negativo_no_permitido` | Producto terminado en negativo | `sku`, `bodegaId` |

---

## 7. Seguridad

- **argon2id** para contraseñas. Los hashes que vengan de la plataforma anterior son bcrypt `$2b$`: se aceptan y se re-hashean en el primer ingreso exitoso.
- JWT corto (15 minutos) y refresh rotatorio en cookie `HttpOnly`.
- **El alcance se aplica en el servidor, en toda consulta y en el push.** Hoy el distribuidor ve solo sus pedidos porque el navegador filtra (`src/modules/pedidos/Pedidos.jsx:22`), lo que significa que los datos de todos los clientes están en su navegador.
- Alta por invitación con token hasheado y vencimiento de 7 días. Recuperación con token de 1 hora y **respuesta idéntica exista o no el correo**, para no revelar quién tiene cuenta.
- Límite de intentos por IP y por cuenta en los endpoints de autenticación.
- Ningún secreto en el código ni en los registros. La plataforma anterior imprime la contraseña del correo en claro en cada arranque; **esa credencial hay que rotarla ya**, no esperar al corte.
- Todo lo sensible a `auditoria`: precios, permisos, superadmin, estados de pedido y ajustes de inventario.

---

## 8. Escala

- `disponible` y `saldos` mantenidos en transacción vuelven la consulta O(1) en vez de O(movimientos). Hoy el frontend recorre el libro mayor completo en cada render (`src/lib/inventory.js:7-23`).
- Índices mínimos: `movimientos{"lineas.item":1}`, `movimientos{bodegaId:1,fecha:-1}`, `pedidos{clienteId:1,estado:1}`, `pedidos{bodegaId:1,estado:1}`, `reservas{refId:1,estado:1}`, `disponible{bodegaId:1,item:1}`, `facturas{estado:1,fechaVencimiento:1}`.
- Toda lista paginada por cursor, no por `skip`. Techo duro de elementos por página.
- Un trabajo nocturno **reconcilia** `disponible` y `saldos` contra la suma de `movimientos` y avisa de cualquier diferencia. Es la red de seguridad de todo el modelo: si una transacción falla a medias, esto lo detecta al día siguiente y no seis meses después.

---

## 9. Preparado para lo que viene

La plataforma va a tener que conversar con sistemas externos de la empresa: numeración de documentos, identidades fiscales, estados que nacen afuera. **Nada de eso se construye ahora.** Lo que se construye ahora es el espacio para que entre sin reescribir nada.

- **`identificadoresExternos: {}`** en clientes, productos, facturas y notas crédito. Un mapa de sistema a identificador. Vacío hoy; la interfaz lo muestra cuando exista.
- **`colaSalida` con patrón outbox** (§4.9). El documento de la cola se inserta **en la misma transacción que el hecho de negocio**: si la factura se crea, la sincronización queda encolada, y no hay forma de que una ocurra sin la otra. Se crea ahora, vacía, **sin trabajador que la consuma**.
- **Estado de sincronización por entidad**, con fecha del último intento, mensaje de error y acción de reintentar. Un error de integración **nunca bloquea la operación logística**: el pedido se despacha igual.
- **Clave de idempotencia determinista** en todo documento sincronizable, que incluya el número de intento (§4.8), para que un reintento no duplique y un refacturado sí cree uno nuevo.
- **Campos gobernados afuera.** Cuando un dato pase a ser propiedad de otro sistema, se marca de solo lectura sin rehacer la colección. Por eso `identificadoresExternos` es un mapa y no un campo por sistema.
- **Ningún nombre de producto externo en el código ni en los textos.** Hoy la interfaz de facturación nombra uno (`src/modules/facturacion/Facturacion.jsx:52`): esos textos salen a configuración.
- **Nada que descuente inventario afuera.** El inventario lo lleva esta plataforma y lo opera bodega (§15). Cuando entre un sistema contable, sus productos se crean **sin manejo de inventario**: si ambos descuentan, el doble descuento está garantizado. Lo que sí se sincroniza es el documento de venta, no el stock.

El mismo diseño sirve para la tienda web, hoy apagada, y para cualquier otra integración.

---

## 10. Calidad

**Pruebas.** Lo mínimo antes de producción, en orden de rentabilidad:

1. **Precio e impuesto**: resolución por lista, por precio especial, por descuento; vigencia, prioridad, `cantMinima`; redondeo por moneda.
2. **Las cinco igualdades de §5.3**, sobre pedidos de ejemplo en las dos monedas.
3. **Concurrencia**: dos pedidos simultáneos del último producto. Uno pasa, el otro recibe `stock_insuficiente`. Es la prueba que la plataforma anterior nunca tuvo.
4. **Los trece eventos de inventario** de §4.6, verificando las tres columnas después de cada uno.
5. **Vigencias solapadas** rechazadas al asignar una lista.
6. **Permisos**: efectivos con extras y negados, vencimiento, intersección al suplantar, nunca cero superadmin.
7. **Idempotencia**: la misma clave dos veces produce un solo documento.

**Observabilidad.** Registro estructurado con identificador de petición, usuario y `actuandoComo`. Métricas de latencia por endpoint, transacciones reintentadas y profundidad de `colaSalida`. Alertas sobre: diferencia en la reconciliación nocturna, cola de salida estancada, tasa de error de autenticación.

**Despliegue.** Migraciones de esquema versionadas y reversibles desde el primer día; la plataforma anterior no tiene ninguna y todo cambio va directo contra producción. Entornos separados. Copia de seguridad con restauración **probada**, no solo configurada.

---

## 11. Producción y Planta: congelado

Decisión del negocio: **el módulo de planta no se trabaja ahora.** No se borra, no bloquea nada y no se migra.

| | |
|---|---|
| **Colecciones y enums** | Se crean con sus validadores: `producciones`, y los tipos `produccion_entrada` y `consumo_insumos` en `movimientos` |
| **Endpoints** | No se construyen. Fuera del alcance de todas las fases de §13 |
| **Interfaz** | Apagada con `config/general.modulos.produccion = false`. El frontend ya tiene los módulos portados y funcionando; se quedan como están, con sus datos de ejemplo |
| **Roles** | `planta` y `calidad` siguen en el catálogo de permisos. Simplemente no hay nadie asignado |
| **Inventario de la bodega de planta** | **Sigue siendo válido.** Apagar la pantalla no saca sus movimientos del libro mayor: el kardex y el inventario los leen |

Encender el módulo más adelante es cambiar un dato de configuración y construir sus endpoints. No exige tocar nada de lo que se construya ahora. Eso es lo que hay que preservar.

---

## 12. Criterios de aceptación

Verificables, sin interpretación.

**Dinero e impuestos**
1. En toda respuesta con dinero: `Σ subtotalLinea = subtotal`, `subtotal + impuestos = total`.
2. `items[].precio` nunca incluye impuesto. Ninguna respuesta entrega un precio unitario con impuesto incluido junto a un campo de impuesto aparte.
3. Cambiar `aplicaIva` de un cliente cambia su próximo pedido, sin desplegar.
4. Cambiar `ivaPct` de un producto **no** altera ningún pedido ya creado.
5. El número 19 no aparece en el código del servidor.
6. Un importe en USD conserva sus dos decimales de punta a punta.

**Precios**
7. Dos clientes comparten una lista y se edita una sola vez.
8. Enviar un precio distinto al vigente devuelve `precio_desactualizado` con el correcto; nunca se guarda el enviado.
9. Asignar una lista con vigencia solapada se rechaza.
10. Todo cambio de precio queda en `precioCambios` con autor y motivo.

**Inventario**
11. Dos peticiones simultáneas por el último producto: una crea el pedido, la otra recibe `stock_insuficiente`.
12. Cancelar un pedido activo devuelve exactamente la cantidad reservada.
13. El producto terminado nunca queda negativo por ninguna vía.
14. La reconciliación nocturna da cero diferencias tras un día de operación simulada.
15. Nadie puede escribir en `movimientos` fuera de un endpoint de negocio, ni siquiera con credenciales de administrador de la aplicación.

**Permisos**
16. Dar un permiso suelto cambia los permisos efectivos del usuario sin desplegar.
17. Un distribuidor no recibe datos de otros clientes, ni por consulta ni por el canal en vivo.
18. No se puede dejar el sistema sin superadmin.
19. Toda escritura hecha suplantando registra las dos identidades.

**Operación**
20. Un pedido bajo el mínimo se rechaza con cuánto falta.
21. Un despacho parcial deja registrada la cantidad solicitada y libera la diferencia reservada.
22. La misma clave de idempotencia dos veces produce un solo documento.

**Planta**
23. Con el módulo apagado no existen sus endpoints, y los movimientos de su bodega siguen apareciendo en el kardex.

---

## 13. Fases

Orden por dependencia. Las fases 1 y 2 habilitan todo lo demás.

| | Contenido |
|---|---|
| **1. Cimientos** | Colecciones con validadores, índices, autenticación real, `/snapshot`, adaptador de `db.js`, CRUD de maestros |
| **2. Dinero** | Listas de precio con vigencia, resolución en servidor, `ivaPct` y `aplicaIva`, invariantes de §5.3 con sus pruebas |
| **3. Operación** | Pedidos transaccionales, reservas, despacho por lote, mínimo de compra. Es la fase que vuelve utilizable la plataforma |
| **4. Tiempo real y permisos** | Change Streams sobre WebSocket, permisos efectivos, alcance en servidor, suplantación auditada |
| **5. Resto de la operación** | Traslados, devoluciones, ajustes, importaciones |
| **6. Cartera** | Flujo estándar de §4.8: factura al despachar, cuenta por cobrar, abonos con comprobante. Saldos controlados por el sistema, con la factura todavía emitida a mano |
| **7. Migración** | Desde la plataforma anterior (`docs/prd/06`) |
| **8. Integraciones** | Trabajador de `colaSalida`. **Fuera del alcance de este documento** |

La fase 3 no empieza antes de la 2: un pedido necesita saber calcular su total con impuesto, y rehacerlo después cuesta más que esperar.

---

## 14. Fuera de alcance

- **Producción y calidad** (§11): congelado por decisión del negocio.
- **Tienda web**: fuera del MVP. Se apaga con la misma bandera. Cuando entre, se agrega `productos.skuExterno` indexado y la importación cruza por ahí: **no se renombra `_id`**, que es inmutable en Mongo y obligaría a borrar e insertar todo el catálogo.
- **Automatizaciones contra sistemas externos**: se deja el espacio (§9), no el trabajador.
- **Informes y analítica** más allá de las cifras que el frontend ya muestra.

---

## 15. Decisiones tomadas

Ya no hay nada que esperar para empezar a construir.

| # | Pregunta | Decisión | Dónde quedó |
|---|---|---|---|
| 1 | ¿Quién lleva el inventario? | **Esta plataforma, operada por bodega.** La contadora también lo consulta, pero no hay un segundo sistema descontando stock | §4.6, §9 |
| 2 | ¿Se factura al montar el pedido o al despachar? | **Al despachar**, nunca antes | §4.8 |
| 3 | ¿Se factura parcialmente? | **No.** Una factura vigente por pedido | §4.8 |
| 4 | Si bodega despacha menos, ¿qué se factura? | **Lo despachado**, con aviso al cliente. Sin nota crédito y sin pedido de respaldo | §5.6 |
| 5 | Tasa de cambio en exportación | *Ver abajo* | §15.1 |
| 6 | ¿Dónde van los comprobantes de pago? | **En la base de datos**, en colección propia y con tope de 5 MB, listos para moverse a almacenamiento de objetos sin cambiar el esquema | §4.8 |
| 7 | Proveedor de correo | **El mismo de hoy**: SMTP de Gmail, detrás de una interfaz | §4.9 |
| 8 | Lenguaje del servidor | **Python con FastAPI** (2026-12-14; antes Node con TypeScript) | §2 |

La decisión 1 es la que más código libera: confirma que los lotes, el FIFO y la liberación de calidad tienen sentido y que las cuatro colecciones de inventario de §4.6 son la fuente de verdad. Las decisiones 2, 3 y 4 juntas dejan **un solo camino** de facturación, que es exactamente lo que hace falta para automatizarlo más adelante sin casos especiales.

### 15.1 Lo único que quedó abierto: la tasa de cambio

No se respondió, así que va mi recomendación. Aplica solo a los clientes que cotizan en otra moneda; si al arrancar no hay ninguno activo, esto se puede dejar para la fase de cartera.

**Recomendación: cada documento lleva la tasa de su propia fecha.** La factura guarda la tasa del día en que se emite; cada abono, la del día en que se paga. El saldo se lleva **en la moneda de la factura**, no en pesos.

Por qué así:

- Es el tratamiento estándar: la cuenta por cobrar nace a la tasa de la factura y los pagos entran a la tasa de su fecha. La diferencia entre ambas es diferencia en cambio, que es un resultado contable legítimo, no un error que haya que evitar.
- Es la única opción que **no obliga a reexpresar facturas ya emitidas**. Si el saldo se llevara en pesos a la tasa del abono, cada pago cambiaría retroactivamente el valor de una factura ya entregada al cliente, que es justo lo que no se puede hacer.
- El cliente que compra en dólares debe dólares. Si el saldo vive en pesos, una variación de la tasa lo deja debiendo de más o de menos sin que nadie haya comprado ni pagado nada.

En el modelo ya está previsto: `facturas.trm` y `facturas.saldo` en la moneda de la factura; `abonos.trm` y `abonos.montoCop` para la contabilidad. **La tasa se teclea, no se consulta en línea**: traerla automáticamente es otra integración y no vale la pena por esto.

*Si la contadora prefiere otra cosa, es cambiar dos campos y no afecta al resto del diseño.* Vale la pena preguntárselo cuando se llegue a la fase 6, no antes.

### 15.2 Lo que no es desarrollo y sigue sin responsable

El **conteo físico por bodega y SKU**. Con la decisión 1 tomada, esta plataforma es la fuente de verdad del inventario, lo que significa que **arranca con los números que le carguen el primer día**: si están mal, todo lo que se construya encima está mal.

Ahora tiene dueño natural —bodega, que es quien va a operar el inventario— pero sigue sin estar asignado ni programado. Es el único camino largo que queda y no depende de que haya una línea de código escrita: se puede empezar hoy.
