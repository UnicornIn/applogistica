# 04 — Permisos granulares y precios por cliente

Cubre los requisitos **1** (permisos dinámicos), **2** (precio especial por distribuidor) y **3** (varios superadmin).

---

# Parte A — Permisos

## A1. Punto de partida

Hoy el rol es una constante en código y el menú está escrito a mano (`src/lib/access.js:19-37`). No existe forma de dar o quitar un poder suelto: para que alguien de facturación vea inventario hay que editar `NAV` y desplegar.

El superadmin es una bandera: `ACCOUNTS[0].owner = true` (`src/services/auth.js:3`), leída en `src/hooks/useCollections.js:13` y usada en `src/lib/access.js:5` para devolver `{rol:'admin'}` sin consultar nada. **Uno solo, inmutable sin desplegar.**

El alcance por fila ya existe pero vive en el navegador: `p.clienteId === c.clienteId` (`src/modules/pedidos/Pedidos.jsx:22`), `c.bodegaId === t.origen` (`src/modules/traslados/TrasladoDetalle.jsx:29`).

## A2. Diseño: permisos como datos, roles como plantillas

Tres capas que se resuelven en el servidor:

```
permiso efectivo = (permisos del rol)  ∪ (concesiones al usuario)  −  (revocaciones al usuario)
```

### Catálogo de permisos

Verbo sobre recurso, `recurso.accion`:

```
pedidos.ver        pedidos.crear      pedidos.despachar   pedidos.facturar   pedidos.cancelar
inventario.ver     inventario.ajustar
traslados.ver      traslados.crear    traslados.despachar traslados.recibir
devoluciones.ver   devoluciones.solicitar  devoluciones.aprobar
devoluciones.recibir                   devoluciones.nota_credito
produccion.ver     produccion.crear   produccion.iniciar  produccion.terminar
calidad.liberar
clientes.ver       clientes.editar    clientes.precios    ← precio especial separado
catalogo.ver       catalogo.editar    catalogo.importar
shopify.importar
usuarios.ver       usuarios.asignar   usuarios.permisos
config.editar
kardex.ver         plan.ver           inicio.ver
```

`clientes.precios` va aparte a propósito: hoy la pestaña de precios ya exige admin real (`src/modules/clientes/Cliente.jsx:63`) y debe poder delegarse sin entregar todo lo demás.

### Colecciones

```js
// roles  — plantillas
{ _id: "bodega", nombre: "Bodega", esSistema: true,
  permisos: ["pedidos.ver", "pedidos.despachar", "inventario.ver",
             "traslados.despachar", "traslados.recibir", "kardex.ver"] }

// usuarios
{ _id, email, passwordHash, nombre,
  rolId: "bodega", etiqueta,
  esSuperadmin: false,                      // requisito 3
  // requisito 1 — excepciones sobre la plantilla
  permisosExtra:   [{ permiso: "clientes.precios", motivo, venceEn, otorgadoPor }],
  permisosNegados: [{ permiso: "pedidos.cancelar", motivo, venceEn, otorgadoPor }],
  // a qué documentos llega
  alcance: { bodegas: ["bog", "med"], clientes: [] },
  activo: true, asignadoPor, creadoEn }

// permisos  — catálogo, para pintar la pantalla de administración
{ _id: "pedidos.despachar", descripcion, grupo: "Pedidos" }
```

`permisosExtra` y `permisosNegados` permiten **sumar y restar** sobre la plantilla sin duplicarla. `venceEn` cubre el reemplazo por vacaciones sin dejar el poder abierto.

`alcance.bodegas` y `alcance.clientes` son **arreglos**: una persona puede cubrir varias bodegas, cosa que hoy no se puede (`usuarios.bodegaId` es uno solo, `src/modules/usuarios/UsuarioForm.jsx:24`).

### Resolución

```js
function permisosEfectivos(usuario, rol, ahora) {
  if (usuario.esSuperadmin) return TODOS;
  const vigente = p => !p.venceEn || p.venceEn > ahora;
  const extra   = usuario.permisosExtra.filter(vigente).map(p => p.permiso);
  const negados = new Set(usuario.permisosNegados.filter(vigente).map(p => p.permiso));
  return [...new Set([...rol.permisos, ...extra])].filter(p => !negados.has(p));
}
```

Una sola lectura del usuario y una del rol, ambas cacheables con invalidación al cambiar. El "eficiente" del requisito 1: dar o quitar un poder es **un `$push` sobre un documento**, sin desplegar.

> Al embeberlo en el documento del usuario se evita una consulta extra en cada petición, que es el camino caliente. El precio es que cambiar un permiso de rol no se propaga solo: se resuelve leyendo el rol en vivo, como arriba, **nunca copiando sus permisos al usuario**.

Un superadmin salta la resolución y recibe todo.

> **P0 / M.** Esto reemplaza `NAV`. El menú pasa a derivarse de los permisos efectivos que devuelve `/auth/me`, no de una constante.

## A3. Alcance por fila

El permiso dice *qué* puede hacer; el alcance, *sobre qué*. Se aplica **en el servidor**, en toda consulta y en el push de tiempo real (`03 §4.4`).

| Rol | Alcance | Hoy en cliente |
|---|---|---|
| distribuidor | `cliente = su clienteId` | `src/modules/pedidos/Pedidos.jsx:22` |
| bodega | `bodega ∈ sus bodegas` | `src/modules/traslados/TrasladoDetalle.jsx:29-30` |
| planta | `bodega = config.bodegaPlanta` | `src/modules/produccion/OrdenDetalle.jsx:21` |
| admin / facturación | sin restricción | — |

`usuario_alcance` admite **varias** bodegas o clientes por persona, cosa que hoy no se puede (`usuarios.bodegaId` es uno solo, `src/modules/usuarios/UsuarioForm.jsx:24`).

## A4. Varios superadmin — requisito 3

`usuarios.esSuperadmin: Boolean`. Reglas:

1. Solo un superadmin puede nombrar o quitar a otro.
2. **Nunca puede quedar cero**: `CHECK` por disparador al desactivar o degradar.
3. Nadie puede quitarse el propio superadmin (evita el bloqueo accidental).
4. Todo cambio queda en la bitácora con autor, fecha y motivo.

El primero se crea por semilla de migración, no por interfaz.

## A5. Suplantación

Ya existe y es útil (`src/components/Shell.jsx:30-35`, "Hacer pedido para este cliente" en `src/modules/clientes/Cliente.jsx:60`). Se conserva, con condiciones:

- Requiere `usuarios.suplantar` o ser superadmin.
- El token lleva `actuando_como`; **las escrituras registran ambos** (`pedidos.creado_por` y `pedidos.actuando_como`, `03 §3.2`).
- Nunca escala privilegios: los permisos efectivos son la **intersección** de los del suplantador y los del suplantado.
- `isRealAdmin` (`src/lib/access.js:14`) sigue existiendo para las acciones que no deben ejecutarse suplantando.

---

# Parte B — Precios

## B1. Punto de partida

`src/lib/inventory.js:61-66`:

```js
precioCliente(c, sku) = c.precios[sku] ?? round(pvp × (1 − descuento/100))
```

Funciona y ya cubre el caso de uso. Le falta:

| Falta | Por qué importa |
|---|---|
| Vigencia | No se puede programar un alza ni saber qué precio regía en una fecha |
| Historial | No hay auditoría de quién cambió qué |
| Moneda | Exportación cotiza en USD; es la falla `02 §5.3` |
| Reutilización | Dos clientes con la misma lista se editan por separado y se desincronizan |
| Cantidad mínima | No hay precio por volumen |

El parche vigente en la plataforma antigua (`distribuidores/Backend/app/pricing/precios_especiales.py`) ya tropezó con la reutilización: **dos clientes comparten la lista de Venezuela**, y mantenerla por cliente habría significado editarla dos veces.

## B2. Diseño: listas con vigencia

```js
// listasPrecio
{ _id: "LP-EXPORT-VE", nombre: "Exportación Venezuela",
  moneda: "USD",
  vigenteDesde: ISODate("2026-10-20"),
  vigenteHasta: null,                       // null = abierta
  activa: true, creadaPor, creadaEn,
  items: [{ sku: "RF-001", precio: Decimal128("8.00"), cantMinima: 1 }] }

// clienteListas  — asignación con vigencia
{ _id, clienteId, listaId,
  prioridad: 0,                             // mayor gana
  desde: ISODate(...), hasta: null }
```

`items` va embebido en la lista: son decenas de renglones, siempre se leen juntos y se actualizan en bloque desde la pantalla de precios.

**Contra el solape de vigencias**, que en SQL resolvía una restricción del motor, acá hace falta trabajo explícito:

```js
db.clienteListas.createIndex(
  { clienteId: 1, prioridad: 1, desde: 1 }, { unique: true });
```

y, al asignar una lista, verificar **dentro de una transacción** que no exista otra del mismo cliente y prioridad cuyo rango `[desde, hasta)` se cruce con el nuevo. Es una de las comprobaciones que `03 §2.5` señala como disciplina sostenida: conviene que tenga prueba automatizada propia.

`clientes` conserva `descuentoPct` y `pedidoMinimo` como respaldo general.

## B3. Resolución

```
precio(cliente, sku, fecha, cant):

  1. lista asignada al cliente, vigente en fecha, mayor prioridad,
     con renglón para sku y la mayor cant_minima ≤ cant      → ese precio
  2. si no hay                                               → round(pvp × (1 − descuento/100))
  3. moneda = la de la lista, o la del cliente
```

Idéntico en espíritu a `precioCliente` actual, pero con vigencia, volumen y moneda. **Se evalúa solo en el servidor** y el resultado se congela en `pedido_items.precio` junto con `lista_precio_id` y `origen_precio` (`03 §3.2`), de modo que cada línea histórica explica de dónde salió su precio.

## B4. Historial

```js
// precioCambios
{ _id, listaId, sku,
  precioAntes: Decimal128, precioDespues: Decimal128,
  usuarioId, motivo, creadoEn }
```

Mongo no tiene disparadores: la escritura va **en la misma transacción** que modifica la lista, nunca después y nunca desde el cliente. Responde "¿quién bajó este precio y cuándo?", imposible hoy en ambas plataformas.

## B5. Interfaz

La pestaña de precios del cliente (`src/modules/clientes/Cliente.jsx:37-54`) ya tiene la forma correcta: tabla de productos con PVP, precio con descuento y precio especial editable. Cambios:

1. Encabezado con la lista aplicada, su vigencia y su moneda.
2. Selector de lista y botón para asignar una existente (evita duplicar).
3. Columna "vigente hasta" cuando la lista tiene fin.
4. Enlace al historial por producto.
5. Mantener el comportamiento de preservar precios de productos inactivos (`Cliente.jsx:41`) — es correcto.

> **P1 / M.** Con listas reutilizables, los tres clientes del parche actual quedan en dos listas, no en tres juegos de precios sueltos.

## B6. Migración del parche actual

`distribuidores/Backend/app/pricing/precios_especiales.py` se traduce a dos filas de `listas_precio` y sus renglones:

| Lista | Moneda | Clientes | Renglones |
|---|---|---|---|
| `LP-EXPORT-VE` | USD | Marines Monserrat, Rizos Visage Store | 13 (250 ml = 8, 1 L = 21, aceite = 10) |
| `LP-MEXICO` | USD | Rizos Felices México | 17 (250 ml = 5, 1 L = 17, aceite = 6) |

`vigente_desde` = fecha de su despliegue (2026-10-20). Detalle en `05-mapeo-migracion.md`.
