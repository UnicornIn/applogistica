# 06 — Plan de migración

Volúmenes reales (leídos de producción el 2026-10-20):

```
distribuidores    35   (12 activos: 7 "activo" + 5 "Activo")
productos         23
purchase_orders  254
pedidos          329
admin / bodega / facturadores / produccion   3 / 2 / 2 / 3
```

Es **poco dato**. La migración no es un reto de volumen sino de **campos que no existen** (`05 §5`). El camino crítico es la carga manual, no el script.

---

## 1. Principios

1. **Solo lectura sobre el origen.** Nunca se escribe en Mongo. La plataforma antigua sigue operando hasta el corte.
2. **Idempotente.** Correr dos veces deja el mismo resultado. Cada fila lleva `origen_id` con índice único.
3. **`--dry-run` por defecto.** Escribir exige `--commit` explícito.
4. **Por fases, verificable.** Cada paso tiene conteo esperado y se puede revertir solo.
5. **applogistica manda.** Si un dato antiguo no cabe, se anota (`08`), no se fuerza.

## 2. Prerrequisitos bloqueantes

Nada arranca sin esto:

| # | Qué | Quién | Bloquea |
|---|---|---|---|
| B1 | CSV de productos de Shopify con los SKU reales | Operaciones | **Todo**. Sin SKU no hay catálogo ni líneas de pedido (`05 §2.1`) |
| B2 | Tabla puente `P0xx → SKU` revisada a mano | Operaciones | Pedidos históricos |
| B3 | NIT y tipo por cliente (12 activos) | Operaciones | Clientes, Siigo |
| B4 | Conteo físico por bodega y SKU | Bodegas | Saldo inicial |
| B5 | Decidir qué pasa con las 24 órdenes abiertas | Operaciones | Corte |
| B6 | ¿El hash bcrypt es compatible? | Backend | Usuarios |

> B1 y B4 son los que más tardan. Arrancarlos **antes** que el backend.

## 3. Pasos

### Paso 0 — Preparar

Esquema creado y migrado. Bodegas dadas de alta: `medellin`, `guarne` más las que haga falta, con `tiene_insumos` y `bodegaPlanta`/`bodegaWeb` definidas en configuración. Primer superadmin por semilla (`04 §A4`).

Verificación: `SELECT count(*) FROM bodegas` ≥ 2; existe un superadmin.

### Paso 1 — Catálogo

**No se migra de Mongo.** Se importa el CSV de Shopify (B1) por la ruta que ya existe (`src/modules/catalogo/importCatalogo.js`).

Luego se carga la tabla puente (B2):

```js
// productoLegado  — puente entre el id viejo y el SKU real
{ _id: "P002", sku: "RF-001" }
```

Carga manual posterior: `iva_pct`, `unidad`, `peso_neto_g`, `peso_bruto_g`, `stock_min` por bodega, `bom`.

Verificación: todo `P0xx` con movimiento histórico tiene documento en `productoLegado`, y su `sku` existe en `productos`; **cero huérfanos**.

### Paso 2 — Listas de precio

Desde `productos.precios` del modelo antiguo (`05 §2`):

| Lista | Moneda | Origen |
|---|---|---|
| `LP-NACIONAL-CON-IVA` | COP | `precios.con_iva_colombia` → también `productos.pvp` |
| `LP-NACIONAL-SIN-IVA` | COP | `precios.sin_iva_colombia` |
| `LP-INTERNACIONAL` | USD | `precios.internacional` |
| `LP-EXPORT-VE` | USD | `pricing/precios_especiales.py` (13 renglones) |
| `LP-MEXICO` | USD | `pricing/precios_especiales.py` (17 renglones) |

`vigente_desde` = `precios.fecha_actualizacion`, o la fecha del corte si falta. Las dos del parche, desde 2026-10-20.

Verificación: 5 listas; renglones = productos con precio > 0; ningún precio nulo o negativo.

### Paso 3 — Clientes y usuarios

Un documento antiguo → una fila en `clientes` + una en `usuarios` (`05 §1`).

```
por cada distribuidor:
  cliente := { nombre, email, telefono, pais→ISO, bodega_id←cdi,
               pedido_minimo←minimo_compra, activo←normalizar(estado),
               moneda←de tipo_precio, tipo←'Distribuidor' (B3 corrige),
               nit←de B3, id_legado }
  usuario := { email, password_hash, nombre, rol←mapa, cliente_id,
               alcance(bodega)←cdi, activo }
  cliente_listas := según tipo_precio  (+ LP-EXPORT-VE / LP-MEXICO si aplica)
```

Los 3 `admin` → usuarios con `es_superadmin = true`. `produccion` → rol `planta`. `bodega` y `facturacion` directos.

**Contraseñas**: si B6 confirma compatibilidad, se copia el hash. Si no, se migra con hash inválido y se fuerza restablecimiento en el primer ingreso. **Nunca se inventa una contraseña.**

Verificación: 35 clientes, 35 usuarios distribuidores + 10 internos; correos únicos; todo distribuidor con `bodega_id` y al menos una lista; conteo de activos = 12.

### Paso 4 — Saldo inicial de inventario

**El punto más delicado.** El modelo antiguo guarda un saldo por producto y CDI (`stock.{medellin,guarne}`), sin lotes ni historia (`02 §4.3`). applogistica necesita asientos con lote (`01 §4.8`).

No se puede reconstruir el pasado. Se arranca con un corte:

```
por cada bodega:
  movimiento { tipo: 'carga_inicial', bodega, fecha: corte,
               idempotency_key: 'carga-inicial-<bodega>',
               nota: 'Saldo inicial migrado — conteo físico <fecha>' }
  lineas: por cada SKU con cantidad > 0
          { clase:'pt', item: sku, lote: 'L-INICIAL', cant }
```

Igual que hace la semilla de applogistica (`src/services/seed.js:14`).

**La cantidad sale del conteo físico (B4), no de Mongo.** El saldo antiguo es poco confiable: se escribe como cadena (`distribuidores/Backend/app/store/routes.py:213`), se descuenta sin transacción (`02 §5.8`) y la validación de stock está comentada (`02 §5.9`). Se usa solo como **contraste**: diferencias grandes entre conteo y sistema se revisan antes de cargar.

Insumos: no existen en el modelo antiguo. Carga manual aparte, si Planta la tiene lista.

Verificación: `saldos` por bodega y SKU = conteo físico, celda por celda; ningún saldo negativo; un solo `carga_inicial` por bodega.

### Paso 5 — Historial de pedidos

Unificar las dos colecciones en una tabla (`05 §3`). Orden: primero `pedidos` (procesados), luego los `purchase_orders` sin contraparte.

```
clave := pedido.id            (OC-…, ya único)
si existe pedidos.id == clave → gana el procesado (tiene cantidades reales)
estado := mapa(estado antiguo)
items  := productos[] traducidos por productoLegado
total  := recalcular Σ(precio × cant); si difiere del guardado, registrar en informe
```

**No se generan movimientos de inventario por los pedidos históricos.** El saldo inicial del paso 4 ya refleja el resultado de toda esa operación; crear asientos retroactivos lo contaría dos veces. Los pedidos migrados entran como **registro histórico**, no como movimiento.

→ Consecuencia: los pedidos antiguos no tienen lotes en `pedido_despacho`, así que una devolución sobre un pedido migrado no podrá proponer lote (`src/modules/devoluciones/DevolucionDetalle.jsx:36` caerá a vacío y la bodega lo escribe a mano). Aceptable. **Decisión D6** si se quiere otra cosa.

Verificación: 254 + 329 − solapados = total migrado; suma de totales por cliente comparada contra el origen; cero líneas con SKU nulo; informe de diferencias de total revisado.

### Paso 6 — Conciliación

Informe automático:

- Conteos por tabla contra el origen.
- Totales por cliente y por mes: antiguo vs nuevo.
- Líneas cuyo total recalculado difiere del guardado (se esperan varias por el redondeo 17.9→18, `02 §5.2`).
- Clientes sin lista, sin bodega o sin NIT.
- SKU en pedidos sin equivalente en catálogo.
- Saldos contra conteo físico.

**Operaciones firma este informe antes del corte.**

## 4. Script

```
migrar.py [--paso 0..6] [--commit] [--informe salida.md]

por defecto: dry-run, no escribe, imprime lo que haría
--commit:    escribe dentro de una transacción por paso
```

- Fuente: Mongo en solo lectura, con usuario de solo lectura.
- Idempotencia: `INSERT … ON CONFLICT (origen_id) DO UPDATE`.
- Cada paso, una transacción: falla → no deja nada a medias.
- Bitácora por fila: qué se creó, qué se saltó y por qué.
- Sin credenciales en el código; todo por variables de entorno.

## 5. Corte

```
D-14  B1, B3, B4 arrancan. Backend en pruebas.
D-7   Ensayo completo contra copia de producción. Informe revisado.
D-2   Congelar maestros: no se crean clientes ni productos en la plataforma antigua.
D-1   Resolver las 24 órdenes abiertas (B5).
D     Ventana de corte:
        1. Plataforma antigua en solo lectura
        2. Conteo físico final
        3. migrar.py --commit, pasos 1..5
        4. Conciliación (paso 6)
        5. Verificación manual: 3 clientes entran y ven sus precios y pedidos
        6. ¿Pasa? → applogistica en producción. ¿No? → reversa
D+1   La antigua queda consultable, sin escritura, 30 días.
D+30  Respaldo final y apagado.
```

## 6. Reversa

Barata, porque **nunca se escribe en el origen**:

1. applogistica fuera, la antigua vuelve a escritura. Minutos.
2. La base nueva se descarta: `migrar.py` la reconstruye.
3. Lo único irrecuperable es lo capturado en applogistica **después** del corte. Por eso el paso 5 de la ventana se verifica antes de abrir a los usuarios.

Respaldo completo de Mongo antes de empezar, conservado 90 días.

## 7. Qué puede salir mal

| Riesgo | Señal | Mitigación |
|---|---|---|
| Los SKU de Shopify no cruzan con `P0xx` | Huérfanos en el paso 1 | Es B2; si falla, el corte se aplaza |
| El hash bcrypt no es compatible | Falla el ensayo | Restablecimiento forzado; avisar antes |
| Conteo físico muy distinto al sistema | Diferencias en el paso 4 | Revisar antes de cargar; el conteo manda |
| Totales que no cuadran | Informe del paso 6 | Esperable por el redondeo; documentar, no "corregir" el histórico |
| Clientes sin NIT | Paso 3 | No bloquea el corte; **sí** bloquea Siigo (`07`) |
