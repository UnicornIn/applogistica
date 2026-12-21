# 06 — Plan de migración

Volúmenes reales, leídos de producción el 2026-10-21 (`09`, Parte D):

```
distribuidores         35   (12 activos: 7 "activo" + 5 "Activo")
productos              23   (+ 10 huérfanos referenciados en pedidos)
purchase_orders       254   = 234 "Pedido creado" + 20 "Orden de compra creada"
pedidos               329   = 153 "facturado" + 131 "Pedido creado" + 45 "Procesando"
PEDIDOS ÚNICOS        349   (234 ids aparecen en ambas colecciones)
usuarios internos      10   (3 admin + 2 bodega + 2 facturación + 3 producción)
```

Es **poco dato**. La migración no es un reto de volumen sino de **campos que no existen** (`05 §5`). El camino crítico es la carga manual, no el script.

> **Los plazos de este documento son solo de la migración.** La estimación del backend, de las tres vistas faltantes y de los cambios de front está en `08 §C3`.

---

## 1. Principios

1. **Solo lectura sobre el origen.** Nunca se escribe en `DatabaseInvetary`. La plataforma antigua sigue operando hasta el corte.
2. **Destino separado**: base `rizos_ops` en el mismo clúster, con usuario propio (`08 §C4`).
3. **Idempotente.** Correr dos veces deja el mismo resultado: cada documento lleva `idLegado` y se escribe con `updateOne(..., upsert: true)`.
4. **`--dry-run` por defecto.** Escribir exige `--commit` explícito.
5. **Por fases, verificable.** Cada paso tiene conteo esperado y se puede revertir solo.
6. **applogistica manda.** Si un dato antiguo no cabe, se anota como decisión pendiente, no se fuerza.

## 2. Prerrequisitos bloqueantes

| # | Qué | Quién | Bloquea |
|---|---|---|---|
| B1 | **Conteo físico** por bodega y SKU | Bodegas | Saldo inicial |
| B2 | Resolver los 65 pedidos sin despachar (decisión N6) | Operaciones | Corte |
| B3 | Tipo por cliente (12 activos) — decisión N3 | Operaciones | Clientes |
| B4 | Decidir N2 (múltiplos) y N5 (márgenes) | Operaciones | Pasos 1 y 3 |
| B5 | NIT y datos fiscales (12 activos) | Operaciones | **Solo Siigo**, no el corte |

> **El conteo físico es ahora el único bloqueante largo.** Arrancarlo antes que el backend.
>
> Dos prerrequisitos del plan v1 **desaparecieron**:
> - *CSV de Shopify y tabla puente*: la tienda web sale del MVP, así que los ids `P0xx` pasan a ser los SKU (`05 §2.1`).
> - *Hash de contraseñas*: son bcrypt `$2b$` estándar y se aceptan tal cual (`09` D5).

## 3. Pasos

### Paso 0 — Preparar

Base `rizos_ops` creada con sus colecciones, validadores JSON Schema e índices parciales (`03 §2.1`). Bodegas dadas de alta en `config/general`, con `bodegaPlanta` y `bodegaWeb` definidas. Primer superadmin por semilla.

Verificación: `db.config.findOne({_id:"general"}).bodegas.length >= 2`; existe al menos un usuario con `esSuperadmin: true`; todos los validadores activos.

### Paso 1 — Catálogo

**Se migra directo de Mongo**, con `_id` = `P0xx` (`05 §2.1`). Sin CSV y sin tabla puente.

```js
// los 23 vivos
{ _id: "P002", nombre, linea: <categoria>, pvp: <sin_iva_colombia>,
  activo: true, legado: false, ivaPct: Decimal128("19") }

// los 10 huérfanos, para que el histórico resuelva
{ _id: "P006", nombre: "ACEITE 30 ML",
  activo: false, legado: true, pvp: Decimal128("0"), ivaPct: Decimal128("19") }
```

Nombres de los huérfanos: del respaldo `productos_backup_stock_antes_update` (cubre 7 de 10) o, para P013, P035 y P036, de la línea de pedido más reciente.

Carga manual posterior: `ivaPct` por producto si alguno no es 19, `unidad`, `stockMin`, `bom`. Los campos de Siigo (`codigoSiigo`, pesos) van en la fase 7.

Verificación: 33 productos (23 activos + 10 legado); los 32 ids usados en pedidos existen todos en `productos`; **cero huérfanos sin resolver**.

### Paso 2 — Listas de precio

Desde `productos.precios` (`05 §2`), teniendo en cuenta la inversión de columnas (`05 §1.1`):

| Lista | Moneda | Origen | `aplicaIva` del cliente |
|---|---|---|---|
| `LP-NACIONAL` | COP | `precios.con_iva_colombia` (es la base sin IVA) | según el cliente |
| `LP-INTERNACIONAL` | USD | `precios.internacional` | `false` |
| `LP-EXPORT-VE` | USD | `pricing/precios_especiales.py`, 13 renglones | `false` |
| `LP-MEXICO` | USD | `pricing/precios_especiales.py`, 17 renglones | `false` |

> Son **cuatro**, no cinco: `LP-NACIONAL-SIN-IVA` del PRD v1 no existe. La diferencia entre `sin_iva` y `con_iva` no era de precio sino de si se cobra IVA, y eso ahora vive en `clientes.aplicaIva`.

`vigenteDesde` = `precios.fecha_actualizacion`, o la fecha del corte si falta. Las dos del parche, desde 2026-10-20.

Verificación: 4 listas; renglones = productos con precio > 0; ningún precio nulo ni negativo; todo precio es `Decimal128`.

### Paso 3 — Clientes y usuarios

```
por cada distribuidor:
  cliente := { nombre, email, telefono, pais→ISO, bodegaId←cdi,
               pedidoMinimo←minimo_compra, activo←normalizar(estado),
               moneda←de tipo_precio, aplicaIva←de tipo_precio,
               tipo←'Distribuidor' (N3), nit←de B3, idLegado }
  usuario := { email, passwordHash, nombre, rolId←mapa,
               alcance: { clientes: [clienteId], bodegas: [] },
               activo, debeRehashear: true }
  clienteListas := según tipo_precio (+ LP-EXPORT-VE / LP-MEXICO si aplica)
```

Los 3 `admin` → `esSuperadmin: true`. `produccion` → rol `planta`. `bodega` lleva `alcance.bodegas: [cdi]`.

**Contraseñas**: los 45 hashes son bcrypt `$2b$` (`09` D5). Se copian tal cual, con `debeRehashear: true`; el primer ingreso exitoso los convierte a argon2id (`03 §6`). Nadie pierde el acceso y nadie necesita restablecer.

Verificación: 35 clientes y 35 usuarios distribuidores + 10 internos; correos únicos; todo distribuidor con `bodegaId` y al menos una lista vigente; activos = 12; al menos un superadmin.

### Paso 4 — Saldo inicial de inventario

**El punto más delicado.** El modelo antiguo guarda un saldo por producto y CDI (`stock.{medellin,guarne}`), sin lotes ni historia (`02 §4.3`). applogistica necesita asientos con lote.

```js
// un movimiento por bodega
{ tipo: "carga_inicial", bodegaId, fecha: <corte>,
  idempotencyKey: "carga-inicial-<bodega>",
  nota: "Saldo inicial migrado — conteo físico <fecha>",
  lineas: [{ clase: "pt", item: "<sku>", lote: "L-INICIAL", cant: Decimal128("40") }] }
```

Igual que hace la semilla de applogistica (`src/services/seed.js:14`).

**La cantidad sale del conteo físico (B4), no de Mongo.** El saldo antiguo es poco confiable: se escribe como cadena (`distribuidores/Backend/app/store/routes.py:213`), se descuenta sin transacción y la validación de stock está comentada (`02 §5.9`). Se usa solo como **contraste**.

Tras insertar los movimientos, se recalculan `saldos` y `disponible` (`03 §4.3`) con `reservado: 0`, porque **ningún pedido migrado queda activo** (`05 §3.1`).

Insumos: no existen en el modelo antiguo. Carga manual aparte.

Verificación: `saldos` por bodega y SKU = conteo físico, celda por celda; ningún saldo negativo de clase `pt`; un solo `carga_inicial` por bodega; `disponible.reservado = 0` en todos los documentos.

### Paso 5 — Historial de pedidos

Unificar las dos colecciones en una (`05 §3`). Son **349 pedidos únicos**: 234 ids aparecen en ambas, y en ese caso **gana el de `pedidos`**, que trae las cantidades realmente despachadas.

```
clave  := pedido.id
estado := mapa de 05 §3.1   → entregado | cancelado   (nunca activo)
estadoPago := "legado"
items  := productos[] con sku = el mismo id (sin traducción)
         + ivaPct derivado de iva_unitario
totales := se conservan los guardados; se comparan contra el recálculo
           subtotal / iva / total por separado (05 §3.2)
```

**No se generan movimientos de inventario por los pedidos históricos.** El saldo inicial del paso 4 ya refleja el resultado de toda esa operación; crear asientos retroactivos lo contaría dos veces. Los pedidos migrados son **registro histórico**, no movimiento.

Consecuencia: los pedidos migrados no tienen `despacho[]` con lotes, así que una devolución sobre ellos no podrá proponer lote (`src/modules/devoluciones/DevolucionDetalle.jsx:36` caerá a vacío y la bodega lo escribe a mano). Aceptable y documentado.

Verificación: 349 pedidos; ninguno en estado activo; todos con `estadoPago: "legado"`; cero líneas con `sku` nulo; suma de totales por cliente comparada contra el origen; informe de diferencias revisado.

### Paso 6 — Conciliación

Informe automático:

- Conteos por colección contra el origen.
- Totales por cliente y por mes: antiguo vs nuevo, **con subtotal, IVA y total separados**.
- Líneas en tres cubos: cuadra · difiere por redondeo (< 1 unidad de moneda) · difiere por otra razón.
- Pedidos anteriores al 2025-09-03 con `tipo_precio: "con_iva"` e `iva = 0`, listados aparte: **no son error** (`05 §3.2`).
- Clientes sin lista, sin bodega o sin NIT.
- Ids de producto usados en pedidos que no existen en `productos`.
- Saldos contra conteo físico.

**Operaciones firma este informe antes del corte.**

> **Actualización 2026-12-21.** Se decidió migrar en la misma base `DatabaseInvetary` en vez de en `rizos_ops`: las colecciones viejas se renombran a `legado_*` (quedan intactas y de solo lectura) y la reversa las devuelve a su nombre, verificando con una huella por colección que la base queda idéntica. Implementado en `backend/app/db/migracion.py`.

## 4. Script

```
migrar.py [--paso 0..6] [--commit] [--informe salida.md]

por defecto: dry-run, no escribe, imprime lo que haría
--commit:    escribe dentro de una transacción por paso
```

- Origen: `DatabaseInvetary` con usuario de **solo lectura**.
- Destino: `rizos_ops` con usuario propio.
- Idempotencia: `updateOne({_id}, {$set: …}, {upsert: true})`.
- Cada paso, una transacción: falla → no deja nada a medias.
- Bitácora por documento: qué se creó, qué se saltó y por qué.
- Sin credenciales en el código; todo por variables de entorno.

## 5. Corte

Plazo de la migración, **no del proyecto** (`08 §C3`):

```
D-14  Conteo físico (B1) arranca. Backend en pruebas.
D-7   Ensayo completo contra copia de producción. Informe revisado.
D-2   Congelar maestros: no se crean clientes ni productos en la plataforma antigua.
D-1   Resolver los 65 pedidos sin despachar (B2 / decisión N6).
D     Ventana de corte:
        1. Plataforma antigua en solo lectura
        2. Conteo físico final
        3. migrar.py --commit, pasos 1..5
        4. Conciliación (paso 6)
        5. Verificación manual: 3 clientes entran, ven sus precios y su historial
        6. ¿Pasa? → applogistica en producción. ¿No? → reversa
D+1   La antigua queda consultable, sin escritura, 30 días.
D+30  Respaldo final y apagado. Rotar las credenciales SMTP (08 §C4).
```

## 6. Reversa

Barata, porque **nunca se escribe en el origen** y el destino es una base aparte:

1. applogistica fuera, la antigua vuelve a escritura. Minutos.
2. `rizos_ops` se descarta: `migrar.py` la reconstruye.
3. Lo único irrecuperable es lo capturado en applogistica **después** del corte. Por eso el paso 5 de la ventana se verifica antes de abrir a los usuarios.

Respaldo completo de `DatabaseInvetary` antes de empezar, conservado 90 días.

## 7. Qué puede salir mal

| Riesgo | Señal | Mitigación |
|---|---|---|
| Un huérfano sin nombre recuperable | Paso 1 | Solo 3 no están en el respaldo, y los tres tienen nombre en sus líneas de pedido |
| Conteo físico muy distinto al sistema | Diferencias en el paso 4 | Revisar antes de cargar; **el conteo manda** |
| Totales que no cuadran | Informe del paso 6 | Esperable por el redondeo y por el IVA anterior a sept-2025; documentar, no "corregir" el histórico |
| Pedidos migrados reservando stock | `disponible.reservado > 0` tras el paso 5 | La verificación del paso 4 lo detecta |
| Clientes sin NIT | Paso 3 | No bloquea el corte; **sí** bloquea Siigo |
