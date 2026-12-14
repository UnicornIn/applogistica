# 02 — Inventario de la aplicación antigua (`distribuidores`)

Rutas relativas a `distribuidores/`. Esta plataforma **se reemplaza**: lo que sigue sirve para migrar datos y para no repetir errores, no para reutilizar código.

---

## 1. Stack

| Capa | Tecnología | Evidencia |
|---|---|---|
| Backend | FastAPI 0.115.6 + Uvicorn | `Backend/requirements.txt` |
| Base de datos | MongoDB vía Motor 3.6 (async) | `Backend/app/core/database.py:1,13` |
| Auth | JWT con python-jose, bcrypt vía passlib | `Backend/app/core/security.py` |
| Frontend | React + Vite + TypeScript + shadcn/ui | `Frontend/package.json` |
| Correo | SMTP Gmail SSL puerto 465 | `Backend/app/orders/routes.py:24-25` |

Routers montados en `Backend/app/core/config.py:33-37`: `/auth`, `/api` (users), `/orders`, `/api` (products), `/store`.

**Verificado contra producción**: `https://api.rizosfelices.co/openapi.json` expone exactamente las rutas de este repositorio. El backend desplegado **sí** es este código.

> ⚠️ **El frontend desplegado NO es el de este repositorio.** `Frontend/src/pages/distribuidor/nuevo-pedido.tsx:181` hace POST a `/orders/create-orders/`, que no existe ni en el repo ni en el OpenAPI de producción (el real es `/orders/create-purchase-order/`). Las pantallas de bodega que consumen `/store/pedidos/procesar/{orden_id}` tampoco están en el repo. **No uses este frontend como referencia de lo que ven los usuarios.**

## 2. Esquema real (leído de la base de producción)

### Colecciones y volumen

| Colección | Documentos | Para qué |
|---|---|---|
| `pedidos` | 329 | Pedidos ya procesados por bodega |
| `purchase_orders` | 254 | Órdenes creadas por el distribuidor, antes de bodega |
| `distribuidores` | 35 | Clientes **y** usuarios, en el mismo documento |
| `productos` | 23 | Catálogo |
| `productos_backup_stock_antes_update` | 29 | **Colección basura**, respaldo manual olvidado |
| `admin` | 3 | Administradores |
| `bodega` | 2 | Usuarios de bodega |
| `facturadores` | 2 | Usuarios de facturación |
| `produccion` | 3 | Usuarios de producción |

Rango de fechas: `pedidos` desde **2025-04-02**, `purchase_orders` desde **2025-08-25**; ambos hasta **2026-10-20**.

### Forma de los documentos

**`productos`** — claves reales: `_id, id, admin_id, nombre, categoria, precios, margenes, stock, activo, creado_en, actualizado_en, precio_internacional`

```
id              "P002"  (secuencial P001, P002…, generado en Backend/app/products/routes.py:318-320)
precios         { sin_iva_colombia, con_iva_colombia, internacional, fecha_actualizacion }
stock           { medellin: n, guarne: n }    ← a veces string, a veces int (ver fallas)
margenes        { descuento, tipo_codigo }
categoria       USO SALON (10) · SPECIAL (5) · MEN (4) · ACCESORIOS (4)
```

**`distribuidores`** — `_id, id, admin_id, nombre, correo_electronico, hashed_password, rol, pais, phone, cdi, tipo_precio, unidades_individuales, estado, fecha_ultimo_acceso` (+ `minimo_compra`, `lista_precio_especial` en algunos)

```
rol          distribuidor_nacional (22) · distribuidor_internacional (11) · distribuidor (2, legado)
tipo_precio  con_iva (23) · sin_iva_internacional (11) · sin_iva (1)
cdi          medellin | guarne       ← bodega asignada
estado       activo (7) · Activo (5) · inactivo (23)   ← ver fallas
```

**`purchase_orders`** y **`pedidos`** — `id, distribuidor_id, distribuidor_nombre, distribuidor_phone, productos[], direccion, notas, fecha, estado, subtotal, iva, total, tipo_precio`

Línea de producto: `{id, nombre, cantidad, precio, precio_sin_iva, iva_unitario, total, tipo_precio}`

`pedidos` agrega al procesar: `cantidad_solicitada` por línea, `fecha_procesado`, `procesado_por`, `bodega_procesadora`, `notas_orden_original`, `notas_procesamiento`.

## 3. Usuarios y roles

Cinco colecciones separadas, una por rol: `admin`, `distribuidores`, `produccion`, `facturadores`, `bodega` (`Backend/app/core/database.py:15-22`).

El login **recorre las cinco** buscando el correo (`Backend/app/auth/routes.py:40-62`). El rol sale del documento, no de la colección.

Roles válidos al crear (`Backend/app/users/routes.py:148-154`): `distribuidor_nacional`, `distribuidor_internacional`, `produccion`, `facturacion`, `bodega`. `Admin` se crea por endpoint aparte (`/api/admin/`).

El JWT lleva `sub` (correo), `rol`, `nombre`, `pais`, `cdi`, `tipo_precio`, `unidades_individuales` (`Backend/app/auth/routes.py:88-99`).

## 4. Flujos

### 4.1 Pedido en dos etapas, dos colecciones

```
distribuidor → POST /orders/create-purchase-order/   → purchase_orders  "Orden de compra creada"
bodega       → POST /store/pedidos/procesar/{id}     → pedidos          "Pedido creado"
facturación  → PUT  /orders/ordenes/{id}/estado      → pedidos          "facturado" | "en camino"
```

`Backend/app/orders/routes.py:40`, `Backend/app/store/routes.py:129`, `Backend/app/orders/routes.py:532`.

**Estados reales**, leídos el 2026-10-21 (`09`, Parte D2):

```
purchase_orders : 254 = 234 "Pedido creado" + 20 "Orden de compra creada"
pedidos         : 329 = 153 "facturado" + 131 "Pedido creado" + 45 "Procesando"
ids en común    : 234        PEDIDOS ÚNICOS: 349
```

Qué significan de verdad (`09`, D3):

| Estado | n | ¿Tiene `procesado_por`, `fecha_procesado`, `bodega_procesadora`? |
|---|---|---|
| `purchase_orders` "Pedido creado" | 234 | Los 234 |
| `purchase_orders` "Orden de compra creada" | 20 | Ninguno |
| `pedidos` "Pedido creado" | 131 | Los 131 |
| `pedidos` "Procesando" | 45 | **Ninguno** |
| `pedidos` "facturado" | 153 | Solo 103; 50 sin datos (abr–ago 2025) |

**"Procesando" no significa "en curso": significa que nunca pasó por bodega.** Junto con las 20 "Orden de compra creada", son **65 pedidos sin despachar** que el distribuidor tampoco ve en "Mis Órdenes", porque esa vista lee `pedidos` (`Backend/app/orders/routes.py:874`), no `purchase_orders`.

Y `pedidos` **no tiene ningún campo de factura**: ni `factura`, ni `numero_factura`, ni `saldo` (`09`, D3b). Los 153 "facturado" no traen número ni saldo.

### 4.2 Precios

Tres columnas fijas por producto, elegidas según `tipo_precio` del distribuidor (`Backend/app/products/routes.py:76-88`):

| `tipo_precio` | Columna |
|---|---|
| `sin_iva` | `precios.sin_iva_colombia` |
| `con_iva` | `precios.con_iva_colombia` |
| `sin_iva_internacional` | `precios.internacional` |

IVA del 19% se suma **solo** si `tipo_precio == "con_iva"` (`Backend/app/orders/routes.py:112-118`).

> ⚠️ **Los nombres de las columnas están invertidos.** Verificado (`09`, D1b): en 9 productos `precios.sin_iva_colombia` = `precios.con_iva_colombia` × 1.19. Es decir, **`con_iva_colombia` es la base SIN IVA** y `sin_iva_colombia` es el precio **CON** IVA. En los otros 14 productos ambas columnas son iguales, así que no distinguen nada.
>
> El backend toma `con_iva_colombia` y le suma 19%, lo cual da el resultado correcto pese al nombre. `tipo_precio: "con_iva"` significa **"a este cliente se le suma IVA"**, no "el precio ya lo incluye".
>
> Antes del **2025-09-03** no se sumaba IVA a nadie: la primera orden con `iva_unitario > 0` es `OC-20250903015240` (`09`, D1d).

Parche reciente: lista de precios especial por correo, en `Backend/app/pricing/precios_especiales.py` (dos listas, tres clientes). Es un puente temporal; el modelo correcto va en `04-permisos-y-precios.md`.

### 4.3 Inventario

`stock` es un **diccionario de saldos por CDI en el documento del producto**: `{medellin, guarne}`. Se descuenta al procesar el pedido (`Backend/app/store/routes.py:211-215`).

**No hay lotes, ni movimientos, ni kardex, ni trazabilidad.** Solo el saldo actual.

## 5. Fallas conocidas y evidentes

Ordenadas por gravedad. **Ninguna se replica en el backend nuevo.**

### 5.1 El servidor confía en el precio que manda el cliente — P0

```python
Backend/app/orders/routes.py:83   precio_sin_iva = float(producto["precio"])  # del body
Backend/app/store/routes.py:185   precio = float(p_data.get("precio", ...))   # del body
```

Cualquier distribuidor autenticado puede enviar `precio: 1` y el pedido se crea con ese valor. Nunca se revalida contra la base.

> **Lección**: el precio se resuelve **siempre** en el servidor, desde la lista vigente del cliente. Nunca se acepta del cliente.

### 5.2 Redondeo del frontend que el backend acepta como verdad — P0

El frontend hace `Math.round(p.precio)` (`Frontend/src/pages/distribuidor/nuevo-pedido.tsx:97`) y envía el entero. Un producto de **17.9 se cobra a 18**. Confirmado en pedidos reales.

> **Lección**: el dinero se calcula en el servidor, en enteros de centavos o decimal exacto. Nunca en coma flotante en el navegador.

### 5.3 Sin unidad monetaria — P0

`precios.internacional` está en USD y el resto en COP, pero **ningún documento guarda la moneda**. El frontend formatea todo con `es-CO` y símbolo `$`. El mínimo de compra se compara contra el subtotal con el mensaje literal "COP" (`Backend/app/orders/routes.py:143`) sin importar la moneda real.

> **Lección**: toda cifra lleva moneda explícita.

### 5.4 Dos colecciones para un mismo concepto — P0

`purchase_orders` y `pedidos` son el mismo pedido en dos momentos. Produce:
- Endpoints homónimos que leen colecciones distintas: `/orders/get-all-orders/` lee `pedidos`, `/store/get-all-orders/` lee `purchase_orders`.
- 24 órdenes invisibles para su propio dueño.
- `pedido_final = {**orden}` copia el documento entero (`Backend/app/store/routes.py:254`), duplicando datos.

> **Lección**: un pedido, una tabla, estados.

### 5.5 Datos sin normalizar — P1

- `estado`: `"activo"` (7), `"Activo"` (5), `"inactivo"` (23). El endpoint escribe `"Activo"` (`Backend/app/users/routes.py:227`) y el frontend compara `=== "Activo"` (`Frontend/src/api/user.ts:132`).
- `stock` a veces entero, a veces cadena: hay conversión defensiva en `Backend/app/store/routes.py:203-206` y se **escribe como string** en `:213`.
- Rol legado `distribuidor` (2 documentos) fuera de la lista de roles válidos.

### 5.6 Usuario y cliente son el mismo documento — P1

No existe el concepto de cliente separado del usuario. Un distribuidor con dos personas que compran necesitaría dos documentos con datos comerciales duplicados.

> **Lección**: `clientes` y `usuarios` separados, como ya hace applogistica.

### 5.7 Modelo de actualización incompleto — P1

`UserUpdate` (`Backend/app/users/models.py:57-66`) **no incluye `cdi`**, así que la bodega asignada no se puede corregir por API. Hay un usuario creado con `cdi: medellin` que debía ser `guarne` y solo se arregla escribiendo en Mongo.

### 5.8 Sin control de concurrencia — P1

El stock se descuenta con un `update_one` sin transacción ni verificación optimista (`Backend/app/store/routes.py:211-215`). Dos despachos simultáneos pueden dejar saldo negativo.

### 5.9 Verificación de stock desactivada — P1

`Backend/app/orders/routes.py:88-99`: el bloque que validaba stock al crear la orden está **comentado**.

### 5.10 Sin pruebas, sin migraciones, sin trazabilidad — P1

No hay suite de pruebas, ni versionado de esquema, ni historial de cambios de precio o de stock. Todo cambio va directo contra Mongo en producción.

### 5.11 Higiene — P2

- Credenciales SMTP impresas al arrancar: `print("EMAIL_PASSWORD:", EMAIL_PASSWORD)` (`Backend/app/orders/routes.py:22`).
- Colección `productos_backup_stock_antes_update` abandonada.
- `requirements.txt` incluye `supabase`, `mercadopago`, `ngrok`, `postgrest` sin uso aparente.
- Archivos vacíos: `app/*/controllers.py`, `app/orders/models.py`, `app/orders/schemas.py`.
- HTML de correos repetido literalmente entre `orders/routes.py` y `store/routes.py`.

## 6. Qué sí vale la pena rescatar

Solo **datos**, nunca código:

1. **Clientes**: 35 documentos, de los cuales ~12 activos.
2. **Historial de pedidos**: 329 + 254, de abril 2025 en adelante.
3. **Catálogo**: 23 productos con SKU, categoría y tres columnas de precio.
4. **Saldos de inventario** por CDI, como punto de partida de la carga inicial.

Detalle campo por campo en `05-mapeo-migracion.md`.
