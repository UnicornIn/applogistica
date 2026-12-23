# Backend — Rizos Ops API

Python + FastAPI sobre MongoDB Atlas (base `rizos_ops`). Monolito modular.
Especificación: [`../docs/requerimientos-backend.md`](../docs/requerimientos-backend.md) · Orden de trabajo: [`../docs/plan-fases-backend.md`](../docs/plan-fases-backend.md).

## Arrancar

Requiere [uv](https://docs.astral.sh/uv/).

```powershell
cd backend
copy .env.example .env      # y completar MONGODB_URI
uv sync
uv run uvicorn app.main:app --reload
```

Documentación interactiva en `http://localhost:8000/docs` (apagada en producción).

### Preparar una base nueva

```powershell
uv run python -m app.db esquema       # colecciones, validadores e índices (idempotente)
uv run python -m app.db semilla       # config/general, catálogo de permisos y roles de sistema
uv run python -m app.db superadmin --email tu@correo.co --nombre "Tu nombre"
```

La contraseña se pide por consola y no se muestra. `python -m app.db clave --email X` cambia la de un usuario y cierra sus sesiones abiertas: es la forma de dar acceso mientras no existan las invitaciones por correo.

Los valores iniciales (bodegas, monedas, moneda del PVP, IVA por defecto, roles) están en `semilla/*.json`: son datos, no código. Sobre una base que ya existe, `semilla` actualiza permisos y roles de sistema y **agrega** a `config/general` los campos nuevos de la semilla sin tocar los que ya tienen valor.

### Datos y usuarios de prueba (solo desarrollo)

```powershell
uv run python -m app.db prueba
```

Crea un segundo cliente, productos con stock cargado por el inventario real y un usuario por rol (`@rizos.test`). Las contraseñas se generan en cada ejecución y quedan en `backend/usuarios-prueba.local.md`, que git ignora. Se niega a correr con `ENTORNO=produccion`.

En local, los datos de Mongo viven en `backend/.mongo-local/` (ignorada por git). La configuración `mongo` de `.claude/launch.json` lo arranca como replica set.

Mongo **debe ser replica set**: las transacciones lo exigen. Atlas ya lo es; en local, `mongod --replSet rs0` y `rs.initiate()`.

## Producción

Variables del backend: `ENTORNO=produccion`, `MONGODB_URI`, `MONGODB_DB`, `JWT_SECRETO` (32 caracteres o más; no arranca sin él) y `CORS_ORIGENES` con la dirección exacta del frontend. Sin `ENTORNO=produccion` esas protecciones no se activan.

- **Mismo dominio.** La cookie de sesión es `SameSite=Strict`: el frontend y la API deben ser subdominios de `rizosfelices.co`, ambos con https. Con una dirección de otro dominio (`*.vercel.app`) se entra, pero la sesión se pierde al recargar.
- **Frontend.** `VITE_API_URL` se fija al compilar. Si falta, el sitio sale en modo demostración, con cuentas de prueba.
- **Detrás de un proxy** hay que pasar la IP real (`uvicorn --proxy-headers --forwarded-allow-ips=<proxy>`); si no, el límite de intentos de login cuenta a todos como una sola IP.
- **Correos.** La API los envía sola, junto con la conciliación nocturna: no hay segundo proceso. Solo hacen falta `SMTP_USUARIO` y `SMTP_CLAVE` (contraseña de aplicación de Gmail); al cambiar la clave se reinicia la API. Si la clave es rechazada, los correos esperan en cola sin perderse.
- **Servidor siempre encendido.** La API necesita un proceso permanente: en un servicio que la duerma o la corra por petición (funciones de Vercel, por ejemplo), los correos no salen.
- **Antes de migrar**, `MONGODB_DB` apunta a una base nueva (`rizos_ops`), nunca a `DatabaseInvetary`. Lo creado ahí no pasa a la migrada.

El día del cambio: apagar la plataforma anterior, `respaldar`, `migrar` (ensayo), `migrar --commit --stock conteo --conteo archivo.csv`, cambiar `MONGODB_DB` a `DatabaseInvetary` y reiniciar la API. El CSV lleva `sku,bodega,cantidad`. Si algo falla ese día: `revertir`.

## Calidad

Las pruebas de integración usan una base desechable en un MongoDB con replica set (`TEST_MONGODB_URI`, por defecto `mongodb://localhost:27017/?replicaSet=rs0`). Si no hay Mongo, se saltan.

```powershell
uv run pytest
uv run ruff check .
uv run ruff format .
uv run mypy app tests
```

Los cuatro deben pasar antes de subir un cambio.

## Estructura

```
app/
├── main.py            create_app(): middlewares, manejadores de error, routers
├── core/              infraestructura compartida, sin lógica de negocio
│   ├── config.py      variables de entorno (pydantic-settings)
│   ├── db.py          cliente Mongo, Decimal ↔ Decimal128, en_transaccion()
│   ├── money.py       redondeo por moneda y las igualdades de §5.3
│   ├── errors.py      catálogo de errores de §6.5 y forma única de respuesta
│   └── logging.py     JSON por línea con identificador de petición
├── shared/            enums canónicos (§4.1) e identificadores
└── modules/<dominio>/ un paquete por dominio
tests/
```

### Cómo se escribe un módulo

```
modules/pedidos/
├── router.py       HTTP: valida entrada, llama al servicio, nada más
├── service.py      reglas de negocio y transacciones
├── repository.py   único lugar que toca las colecciones del dominio
└── schemas.py      modelos Pydantic de entrada y salida
```

Reglas:

- **Un módulo no lee las colecciones de otro.** Si `pedidos` necesita stock, llama a `inventario.service`. Es lo que permite extraer un módulo a su propio servicio más adelante sin reescribirlo.
- **Dinero o stock → `mongo.en_transaccion()`**. Nada de escrituras sueltas.
- **Montos en `Decimal`**, nunca `float`. El códec los guarda como `Decimal128`.
- **Errores con `ErrorNegocio(CodigoError.X, mensaje, **datos)`**, con el dato que el operario necesita (qué SKU, cuánto falta).
- **Ningún valor de negocio en el código**: tarifas, escalas de moneda y mínimos salen de la base.

### Procesos

La API corre por dentro las tareas programadas (`app/worker/tareas.py`). También se pueden correr a mano o en un proceso aparte, con `WORKER_EN_API=false` en la API:

```powershell
uv run uvicorn app.main:app             # API, con correos y conciliación
uv run python -m app.worker             # solo las tareas, en un proceso aparte
uv run python -m app.worker correos     # envía la cola una vez
uv run python -m app.worker conciliar   # conciliación de inventario una vez, a mano
```

La **conciliación** corre cada noche (`WORKER_HORA_CONCILIACION_UTC`, por defecto 7 UTC = 2 a. m. en Colombia). Recalcula saldos y disponible desde el libro de movimientos y las reservas, guarda el resultado en `conciliaciones` y deja una advertencia en el registro si algo no cuadra. Nunca corrige sola: corregir es un ajuste con motivo.

## Usuario de base de datos en Atlas

`movimientos` es append-only y eso se hace cumplir con permisos, no solo en el código (§4.6). La aplicación se conecta con un usuario cuyo rol personalizado tiene, sobre la base `rizos_ops`:

| Colección | Acciones |
|---|---|
| `movimientos` | `find`, `insert`, `createIndex`, `collMod` |
| todas las demás | las de `readWrite` |

En Atlas: *Database Access → Custom Roles*, una regla `readWrite` sobre la base y una regla sobre `rizos_ops.movimientos` con solo esas cuatro acciones. Como `readWrite` a nivel de base también cubriría `movimientos`, la regla de base se arma por colección (todas menos `movimientos`) o con un usuario de mantenimiento aparte para `python -m app.db esquema`. Una prueba (`test_movimientos_es_append_only_en_el_codigo`) falla si alguien escribe un `update` o `delete` sobre `movimientos` en la aplicación.
