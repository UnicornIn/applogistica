# 04 — Permisos granulares y precios por cliente

Cubre los requisitos **1** (permisos dinámicos), **2** (precio especial por distribuidor) y **3** (varios superadmin).

---

# Parte A — Permisos

## A1. Punto de partida

El rol es una constante en código y el menú está escrito a mano (`src/lib/access.js:19-37`). No existe forma de dar o quitar un poder suelto: para que alguien de facturación vea inventario hay que editar `NAV` y desplegar.

El superadmin es una bandera: `ACCOUNTS[0].owner = true` (`src/services/auth.js:3`), leída en `src/hooks/useCollections.js:13` y usada en `src/lib/access.js:5`. **Uno solo, inmutable sin desplegar.**

El alcance por fila ya existe pero vive en el navegador: `p.clienteId === c.clienteId` (`src/modules/pedidos/Pedidos.jsx:22`), `c.bodegaId === t.origen` (`src/modules/traslados/TrasladoDetalle.jsx:29`).

## A2. Diseño: permisos como datos, roles como plantillas

```
permiso efectivo = (permisos del rol) ∪ (permisosExtra) − (permisosNegados)
```

### Catálogo completo de permisos

Verbo sobre recurso, `recurso.accion`. **Esta lista es la única fuente**: todo permiso citado en el PRD está aquí, y todo lo de aquí se usa en alguna parte.

```
pedidos.ver            pedidos.crear          pedidos.despachar
pedidos.entregar       pedidos.cancelar

inventario.ver         inventario.ajustar     inventario.entrada_insumos

traslados.ver          traslados.crear        traslados.despachar
traslados.recibir      traslados.cancelar

devoluciones.ver       devoluciones.solicitar devoluciones.aprobar
devoluciones.recibir   devoluciones.nota_credito

produccion.ver         produccion.crear       produccion.iniciar
produccion.terminar    produccion.cancelar    calidad.liberar

clientes.ver           clientes.editar        clientes.precios
catalogo.ver           catalogo.editar        catalogo.importar
insumos.ver            insumos.editar
shopify.importar

facturas.ver           facturas.crear         facturas.anular       ← fase 7
abonos.ver             abonos.registrar       abonos.confirmar      ← fase 7

usuarios.ver           usuarios.asignar       usuarios.permisos
usuarios.invitar       usuarios.suplantar
config.editar
kardex.ver             plan.ver               inicio.ver
```

Tres aclaraciones:

- **`clientes.precios`** va aparte a propósito: hoy la pestaña de precios ya exige admin real (`src/modules/clientes/Cliente.jsx:63`) y debe poder delegarse sin entregar todo lo demás.
- **`usuarios.suplantar`** controla la función de "ver como" (`§A5`).
- **`facturas.*` y `abonos.*`** se crean en la fase 7 junto con sus colecciones, aunque las automatizaciones queden aparcadas (`10`). El permiso existe desde que existe la pantalla.

### Colecciones

```js
// roles — plantillas
{ _id: "bodega", nombre: "Bodega", esSistema: true,
  permisos: ["pedidos.ver", "pedidos.despachar", "inventario.ver",
             "traslados.despachar", "traslados.recibir",
             "devoluciones.recibir", "kardex.ver"] }

// usuarios
{ _id, email, passwordHash, nombre,
  rolId: "bodega", etiqueta,
  esSuperadmin: false,                        // requisito 3
  permisosExtra:   [{ permiso, motivo, venceEn, otorgadoPor }],   // requisito 1
  permisosNegados: [{ permiso, motivo, venceEn, otorgadoPor }],
  alcance: { bodegas: ["bog"], clientes: [] },
  activo: true, asignadoPor, creadoEn,
  ultimoAcceso, debeRehashear: false }        // 03 §6

// permisos — catálogo, para pintar la pantalla de administración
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

Dar o quitar un poder es **un `$push` sobre un documento**, sin desplegar. El rol se lee en vivo, **nunca se copian sus permisos al usuario**, para que un cambio de plantilla se propague solo.

## A3. Alcance por documento

El permiso dice *qué* puede hacer; el alcance, *sobre qué*. Se aplica **en el servidor**, en toda consulta y en el push de tiempo real (`03 §5.4`).

| Rol | Alcance | Hoy en cliente |
|---|---|---|
| distribuidor | `clienteId ∈ alcance.clientes` | `src/modules/pedidos/Pedidos.jsx:22` |
| bodega | `bodegaId ∈ alcance.bodegas` | `src/modules/traslados/TrasladoDetalle.jsx:29-30` |
| planta | `bodegaId = config.bodegaPlanta` | `src/modules/produccion/OrdenDetalle.jsx:21` |
| admin / facturación | sin restricción | — |

## A4. Varios superadmin — requisito 3

`usuarios.esSuperadmin: Boolean`. Reglas, todas **verificadas en la capa de aplicación dentro de una transacción** (Mongo no tiene restricciones declarativas de este tipo):

1. Solo un superadmin puede nombrar o quitar a otro.
2. **Nunca puede quedar cero**: antes de desactivar o degradar, contar los superadmin activos restantes; si da cero, rechazar.
3. Nadie puede quitarse el propio superadmin (evita el bloqueo accidental).
4. Todo cambio queda en `auditoria` con autor, fecha y motivo.

El primero se crea por semilla de migración, no por interfaz.

## A5. Suplantación

Ya existe y es útil (`src/components/Shell.jsx:30-35`, "Hacer pedido para este cliente" en `src/modules/clientes/Cliente.jsx:60`). Se conserva, con condiciones:

- Requiere el permiso **`usuarios.suplantar`** o ser superadmin.
- El token lleva `actuandoComo`; **las escrituras registran ambos** (`pedidos.creadoPor` y `pedidos.actuandoComo`, `03 §4.2`).
- Nunca escala privilegios: los permisos efectivos son la **intersección** de los del suplantador y los del suplantado.
- `isRealAdmin` (`src/lib/access.js:14`) sigue existiendo para lo que no debe ejecutarse suplantando.

---

# Parte B — Precios

## B1. Punto de partida

`src/lib/inventory.js:61-66`:

```js
precioCliente(c, sku) = c.precios[sku] ?? round(pvp × (1 − descuento/100))
```

Funciona y cubre el caso de uso. Le falta vigencia, historial, moneda, reutilización entre clientes y cantidad mínima.

El parche vigente en la plataforma antigua (`distribuidores/Backend/app/pricing/precios_especiales.py`) ya tropezó con la reutilización: **dos clientes comparten la lista de Venezuela**, y mantenerla por cliente habría significado editarla dos veces.

## B2. Diseño: listas con vigencia

```js
// listasPrecio
{ _id: "LP-EXPORT-VE", nombre: "Exportación Venezuela",
  moneda: "USD",
  vigenteDesde: ISODate("2026-10-20"), vigenteHasta: null,
  activa: true, creadaPor, creadaEn,
  items: [{ sku: "RF-001", precio: Decimal128("8.00"), cantMinima: 1 }] }

// clienteListas — asignación con vigencia
{ _id, clienteId, listaId, prioridad: 0, desde, hasta }
```

`items` va embebido: son decenas de renglones, se leen juntos y se actualizan en bloque.

**Contra el solape de vigencias** hace falta trabajo explícito, porque ningún índice de Mongo expresa "rangos que no se crucen":

```js
db.clienteListas.createIndex(
  { clienteId: 1, prioridad: 1, desde: 1 }, { unique: true });
```

y, al asignar una lista, verificar **dentro de una transacción** que no exista otra del mismo cliente y prioridad cuyo rango `[desde, hasta)` se cruce. Es una de las comprobaciones de `03 §2.2`: conviene que tenga prueba automatizada propia.

> El orden de campos de este índice —`clienteId, prioridad, desde`— es el canónico y debe ser idéntico en todo el PRD.

`clientes` conserva `descuentoPct` y `pedidoMinimo` como respaldo general.

## B3. Resolución, moneda y redondeo

```
precio(cliente, sku, fecha, cant):
  1. lista asignada al cliente, vigente en fecha, mayor prioridad,
     con renglón para sku y la mayor cantMinima ≤ cant   → ese precio
  2. si no hay  → pvp × (1 − descuentoPct/100), redondeado según la moneda
  3. moneda = la de la lista, o la del cliente
  4. ivaPct  = producto.ivaPct si cliente.aplicaIva, si no 0   ← A5 de la revisión
```

### Redondeo

> **Corrige una falla heredada.** El diseño anterior conservaba `round()` a entero, copiado de `src/lib/inventory.js:65`. En COP es correcto; en **USD convierte 17.9 en 18** — exactamente la falla `02 §5.2` que se quería evitar, reproducida en la plataforma nueva.

```js
config/general.monedas = { COP: { escala: 0 }, USD: { escala: 2 } }
```

Reglas:

1. Todo monto es `Decimal128`. Nunca `double`.
2. El redondeo usa la **escala de la moneda**: COP a 0 decimales, USD a 2.
3. Modo **medio hacia arriba** (`ROUND_HALF_UP`), declarado una sola vez en una utilidad compartida.
4. Se redondea **al calcular el precio unitario** y **al totalizar cada línea**; los acumulados se suman ya redondeados, para que el total cuadre con la suma visible.
5. El IVA se calcula sobre el precio unitario ya redondeado y se redondea con la misma escala.

El precio resuelto **solo se evalúa en el servidor** y se congela en `pedidos.items[]` con `precio`, `ivaPct`, `listaPrecioId` y `origenPrecio` (`03 §4.2`), de modo que cada línea histórica explica de dónde salió.

## B4. Historial

```js
// precioCambios
{ _id, listaId, sku,
  precioAntes: Decimal128, precioDespues: Decimal128,
  usuarioId, motivo, creadoEn }
```

Se escribe **en la misma transacción** que modifica la lista, nunca después y nunca desde el cliente. Colección de escritura protegida (`03 §5.2`).

## B5. Interfaz

La pestaña de precios del cliente (`src/modules/clientes/Cliente.jsx:37-54`) ya tiene la forma correcta. Cambios:

1. Encabezado con la lista aplicada, su vigencia y su moneda.
2. Selector para asignar una lista existente (evita duplicar).
3. Columna "vigente hasta" cuando la lista tiene fin.
4. Enlace al historial por producto.
5. Mantener el comportamiento de preservar precios de productos inactivos (`Cliente.jsx:41`) — es correcto.

## B6. Migración del parche actual

`distribuidores/Backend/app/pricing/precios_especiales.py` se traduce a dos listas:

| Lista | Moneda | Clientes | Renglones |
|---|---|---|---|
| `LP-EXPORT-VE` | USD | Marines Monserrat, Rizos Visage Store | 13 (250 ml = 8, 1 L = 21, aceite = 10) |
| `LP-MEXICO` | USD | Rizos Felices México | 17 (250 ml = 5, 1 L = 17, aceite = 6) |

`vigenteDesde` = 2026-10-20. Detalle en `05 §2`.
