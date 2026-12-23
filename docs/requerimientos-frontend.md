# Requerimientos del frontend de applogistica

Qué hay que construir, cambiar o quitar en `applogistica/` para que deje de ser una conversión parcial del artefacto y sea el frontend de un software de logística que la empresa pueda operar todos los días y crecer sin reescribirlo.

**Relación con `docs/prd/`.** El PRD describe el **backend y la base de datos**. Este documento describe el **frontend** y es el que manda sobre lo que se ve y se teclea. Donde ambos tocan lo mismo (enums, nombres de campo, modelo de precios), la fuente única sigue siendo el PRD: `03 §3` para los enums, `04 §A2` para el catálogo de permisos, `04 §B` para precios. Este documento no los redefine; dice cómo se usan en pantalla.

**Cómo se lee.** Cada requisito lleva prioridad y tamaño:

| | |
|---|---|
| **P0** | Sin esto la plataforma no se puede poner en producción |
| **P1** | Necesario para operar cómodo; se puede diferir semanas, no meses |
| **P2** | Mejora real, sin urgencia |
| **S / M / L** | Menos de 2 días · menos de 2 semanas · más de 2 semanas |

Las rutas son relativas a `applogistica/frontend/`. Todo lo afirmado sobre el código está verificado contra el archivo citado.

---

## 1. Estado actual en una página

Vite 8 + React 19, 58 archivos en `src/`, sin router, sin backend, sin pruebas.

**Lo que ya está y está bien hecho.** Catálogo, insumos, clientes, usuarios, inventario, kardex, traslados, devoluciones, facturación, tienda web y los tres módulos de producción están portados y funcionan. El estado global es un `useSyncExternalStore` de 12 líneas (`src/lib/store.js`) sin dependencias; los formularios usan HTML nativo con `label`/`htmlFor`; las tablas y pestañas llevan `role` y `aria-selected`. La separación `lib/` (lógica pura) · `services/` (E/S) · `modules/` (pantallas) es correcta y hay que conservarla.

**Lo que falta o está roto.**

| | Evidencia |
|---|---|
| Tres vistas no existen: `nuevo`, `pedido`, `preparar` | `src/modules/registry.jsx:21,23` — caen en el marcador "no portado" |
| El carrito está declarado y nadie lo llena | `src/lib/store.js:6` (`cart`, `cartNota`); solo se reinicia en `Shell.jsx:10` y `Cliente.jsx:60` |
| No hay persistencia real: `localStorage` imitando Firestore | `src/services/db.js` completo |
| Autenticación de demostración, seis cuentas, clave `demo` en claro | `src/services/auth.js:2-9` |
| Un solo superadmin, por bandera en código | `src/services/auth.js:3` (`owner:true`) |
| El menú es fijo por rol, escrito a mano | `src/lib/access.js:19-37` |
| **No existe el IVA en ninguna parte del frontend** | `pedidos.total` es un número suelto; ni `ivaPct`, ni subtotal, ni impuesto en todo `src/` |
| Todo cálculo de stock, disponible, precio y permiso ocurre en el navegador | `src/lib/inventory.js` completo |
| El inventario se recalcula desde el primer movimiento en cada render | `src/lib/inventory.js:7-23` |
| Se cargan las 11 colecciones completas antes de pintar nada | `src/hooks/useCollections.js:12-22` |
| TypeScript está configurado y no se usa: todo el código es `.js`/`.jsx` | `tsconfig.app.json` vs. `src/**` |
| Copia anidada del proyecto entero | `rizos-felices/src/` duplica `src/` |
| Dos configuraciones de Vite que compiten | `vite.config.js` y `vite.config.ts` |
| Sin pruebas y sin script de pruebas | `package.json` |

---

## 2. Los ocho principios

No son recomendaciones. Cada requisito de este documento se deriva de alguno, y una propuesta que los contradiga se rechaza aunque funcione.

**1. El servidor decide, el cliente muestra.** Precio, disponibilidad, permiso, mínimo de compra y total son resultados que el frontend **pide y pinta**, nunca resultados que calcula para guardarlos. Hoy es al revés: `precioCliente()` (`src/lib/inventory.js:61-66`) y `dispB()` (`:36`) producen los números que terminarían en la base de datos. El frontend conserva esas funciones **solo** para previsualizar mientras el usuario escribe; el valor que se guarda es siempre el que devolvió el servidor.

**2. Un número de dinero nace una sola vez.** Subtotal, impuesto y total de un pedido se calculan en un único lugar y todas las pantallas leen ese resultado. Ninguna vista vuelve a multiplicar ni a sumar por su cuenta. El antecedente es concreto: la plataforma anterior mostraba el mismo pedido con tres totales distintos según la pantalla, porque cada vista rehacía la cuenta con un criterio propio.

**3. Lo que se cobró queda congelado en la línea.** Precio unitario, porcentaje de impuesto, moneda y de dónde salió ese precio se copian al renglón del pedido en el momento de crearlo y no se recalculan nunca más. El código actual ya depende de esto sin decirlo: la devolución reutiliza `items[].precio` tal cual (`src/modules/devoluciones/SolicitarDevolucion.jsx:19`).

**4. Las reglas de negocio son datos, no código.** Quién paga impuesto, cuánto, quién ve qué, cuál es el mínimo de compra y qué módulos están activos salen de la configuración y de las colecciones. Cambiar cualquiera de esas cosas no puede exigir un despliegue.

**5. Una sola puerta de datos.** Todo acceso al servidor pasa por `src/services/`. Ningún módulo hace `fetch`. Cambiar de `localStorage` a HTTP debe tocar un archivo, no cuarenta.

**6. Los módulos se enchufan y se desenchufan.** `src/modules/registry.jsx` ya es el punto correcto. Activar, ocultar o reemplazar un módulo es cambiar una entrada de configuración, no borrar código.

**7. Si el servidor lo va a rechazar, el frontend lo avisa antes.** Validar en pantalla es cortesía con el usuario, no seguridad. Las dos validaciones existen siempre y la del servidor es la que manda. `src/lib/ui.js:8` ya traduce el rechazo del servidor a un mensaje en español: ese camino se conserva.

**8. Nada se pierde en silencio.** Toda escritura termina en confirmación visible o en error visible. `run()` (`src/lib/ui.js:9`) ya impone ese patrón y debe seguir siendo obligatorio.

---

## 3. Capa de datos

### 3.1 Sustituir `db.js` conservando su interfaz — **P0 / M**

`src/services/db.js` expone cinco comportamientos de los que depende todo el código: suscripción que entrega la colección completa y vuelve a emitir en cada cambio, actualización parcial por ruta con punto, `set` destructivo, ids generados en el cliente y el error `not_found`. El reemplazo **mantiene esa misma interfaz** para que los módulos no cambien, y por dentro habla con el servidor.

Requisitos del reemplazo:

- `onSnapshot` se alimenta de un canal de tiempo real (WebSocket o SSE). Hoy la sensación de tiempo real se perdió en la conversión: `onSnapshot` resuelve local y sincrónicamente (`src/services/db.js` línea de `queueMicrotask`). Las insignias del menú (`src/lib/access.js:40-53`) y las colas de trabajo asumen datos frescos y hoy mienten.
- Reconexión automática con reintento escalonado y un indicador visible de "sin conexión". Mientras no haya canal, la aplicación es de solo lectura y lo dice.
- Caché en memoria con revalidación: al reconectar se pide el delta, no las 11 colecciones otra vez.
- El error `invalid_argument` sigue significando "sin permiso o dato inválido" (`src/lib/ui.js:8`).

### 3.2 Dejar de cargar todo al entrar — **P0 / M**

`useCollections` se suscribe a las 11 colecciones y no renderiza hasta que todas llegaron (`src/hooks/useCollections.js:12-22`). `movimientos` crece sin techo: es el libro mayor append-only del inventario y ya hoy acumula años de histórico.

- Suscripción por módulo: cada pantalla declara qué colecciones necesita y se suscribe al montarse.
- `movimientos`, `pedidos`, `devoluciones`, `traslados` y `producciones` se piden **paginados y filtrados en el servidor**, nunca completos. El filtro de fechas que hoy se aplica en el cliente (`src/lib/rango.js`, usado en `Pedidos.jsx:21`) viaja como parámetro.
- Los maestros chicos y estables —`config`, `productos`, `insumos`, `clientes`, `usuarios`— sí se pueden mantener en memoria. Son los únicos.
- Mientras tanto, pintar en cuanto lleguen los maestros, no al final.

### 3.3 Ids del servidor — **P1 / S**

`rid()` (`src/lib/format.js:10`) genera `PREFIJO-AAMMDD-XXXX` con `Math.random()` de cuatro caracteres. Para identificadores que el negocio lee en voz alta y busca por teléfono eso es insuficiente: hay colisión posible y no hay secuencia. El identificador de pedido, traslado, devolución y orden de producción lo asigna el servidor al crear. `rid()` queda solo para claves de interfaz.

### 3.4 Idempotencia al crear — **P0 / S**

Crear un pedido con doble clic o con reintento de red no puede producir dos pedidos. Cada operación de creación envía una clave de idempotencia generada al abrir el formulario; el servidor devuelve el mismo documento si la clave se repite. El botón se bloquea mientras la petición está en vuelo, pero el bloqueo no es la garantía: la clave lo es.

---

## 4. Dinero, precios e impuestos

Esta sección es el corazón del documento. Es donde la plataforma anterior falló y donde están los dos requisitos que el negocio pidió por nombre.

### 4.1 Un único módulo de dinero — **P0 / S**

Hoy `src/lib/format.js:3` hace `money(n) = COP.format(Math.round(n))`: la moneda está clavada en COP y el redondeo es a entero. Hay listas de precio en otra moneda, y redondear a entero en una moneda de dos decimales convierte 17,90 en 18 — una falla ya vista en la plataforma anterior.

Nace `src/lib/dinero.js` y es el **único** lugar donde se formatea, redondea o suma dinero:

- Todo importe viaja como **entero en unidades mínimas** de su moneda, acompañado de su código de moneda. Nunca un `number` decimal suelto.
- La escala sale de configuración, no del código: `config/general.monedas = { COP: {escala: 0}, USD: {escala: 2} }`. El frontend la lee; no la define.
- Un solo modo de redondeo, declarado una vez: medio hacia arriba.
- `money()` recibe importe **y** moneda. Se prohíbe llamarla con un número pelado.
- Prohibido `Math.round`, `toFixed` y aritmética de dinero fuera de este módulo. Es regla de revisión de código.

### 4.2 Precio personalizado por distribuidor — **P0 / M**

El requisito del negocio. Hoy se resuelve con `clientes.precios[sku]`, y el resto sale de `pvp × (1 − descuento/100)` (`src/lib/inventory.js:61-66`). Funciona para un cliente, pero no para la operación real: dos clientes que comparten las mismas condiciones obligan a teclear la misma tabla dos veces, no hay fecha de vigencia, no hay moneda y no queda registro de quién cambió qué.

El modelo de datos está definido en `docs/prd/04 §B2` (listas de precio con vigencia, asignación por cliente con prioridad, historial de cambios). Lo que el frontend debe ofrecer:

**Pantalla de listas de precio** — nueva, en Maestros. Crear una lista, nombrarla, darle moneda y vigencia, cargar sus renglones, duplicarla, desactivarla. La carga masiva por archivo reutiliza el patrón que ya existe en `src/modules/catalogo/importCatalogo.js`, con previsualización antes de aplicar: se muestra cuántos renglones se crean, cuántos cambian y de qué precio a cuál, y el usuario confirma.

**Pestaña de precios del cliente** — `src/modules/clientes/Cliente.jsx:37-54` ya tiene la forma correcta (tres columnas: PVP, con descuento general, precio especial). Se conserva y se le agrega:

- Encabezado con la lista aplicada hoy, su moneda y hasta cuándo rige.
- Selector para asignar una lista existente, que es lo que evita duplicar tablas.
- Una cuarta columna con el **precio efectivo** que el cliente va a ver, y de dónde sale: lista, precio especial propio o descuento general. Sin esa columna nadie puede verificar nada.
- Enlace al historial por producto: qué precio tenía, cuál tiene, quién lo cambió y por qué.
- Se conserva el comportamiento de preservar los precios de productos inactivos al guardar (`Cliente.jsx:41`). Es correcto y es fácil de romper sin querer.
- La pestaña ya exige administrador real (`Cliente.jsx:63`); pasa a exigir el permiso `clientes.precios`, que se puede delegar sin entregar el resto.

**Regla.** El precio que se muestra en el carrito y el que se guarda en el pedido los resuelve el servidor. El frontend puede previsualizar con los datos que tiene en memoria, pero al enviar el carrito **repinta el pedido con los precios que devolvió el servidor** y, si alguno cambió entre que se armó el carrito y se envió, lo señala y pide confirmación antes de crear. Un precio que cambió en mitad de un pedido no se aplica en silencio.

### 4.3 IVA: quién paga y quién no — **P0 / M**

Hoy el frontend no tiene impuesto. `pedidos.total` es un número y no hay forma de saber si lo incluye. En la plataforma nueva **todos los clientes lo pagan**, pero eso es un estado del negocio hoy, no una ley: el diseño tiene que permitir cambiarlo sin tocar código.

**El impuesto es dato, en tres niveles:**

| Nivel | Campo | Para qué |
|---|---|---|
| Producto | `productos.ivaPct` | La tarifa depende del bien. No todos los productos tributan igual |
| Cliente | `clientes.aplicaIva` | Exportación y exentos. Hoy en `true` para todos |
| Línea del pedido | `items[].ivaPct`, `items[].ivaUnitario` | Congelado al crear. Lo que se cobró no cambia porque después cambie la tarifa |

La resolución es la de `docs/prd/04 §B3`: `ivaPct = cliente.aplicaIva ? producto.ivaPct : 0`. El `19` **no aparece escrito en ninguna parte del frontend**. Si mañana cambia la tarifa, o un cliente deja de pagar, o el régimen cambia para una línea de producto, es un cambio de dato.

**En pantalla:**

- `ProductoForm` gana el campo de tarifa, con el valor por defecto que traiga la configuración.
- `ClienteForm` gana la casilla "paga IVA", marcada por defecto, con ayuda que explique cuándo se desmarca.
- Todo documento con dinero —carrito, detalle de pedido, cola de facturación, devolución, nota crédito— muestra **subtotal, impuesto y total** como tres renglones, y nunca solo el total.
- Cuando un cliente no paga impuesto, el renglón de impuesto no se oculta: se muestra en cero con la razón al lado. Ocultarlo hace imposible distinguir "no paga" de "se nos olvidó calcularlo".

### 4.4 La regla de presentación que no se negocia — **P0 / S**

Un precio unitario que ya incluye impuesto **nunca** se muestra en la misma fila que una columna de impuesto separada. O la columna de precio muestra la base gravable y el impuesto va aparte, o el precio se muestra con impuesto incluido y se rotula "IVA incl." sin columna adicional. Las dos cosas a la vez se leen como impuesto cobrado dos veces, y quien las lee son el distribuidor y la contadora.

De esto se derivan tres obligaciones:

1. El renglón de línea cumple siempre `subtotal de línea = precio unitario × cantidad`, con ambos valores en la misma base. Si el precio mostrado lleva impuesto, el subtotal también; si no, ninguno.
2. La suma de los subtotales de línea es **exactamente** el subtotal del documento. Si no cuadra, es un defecto, no un redondeo.
3. Cada tabla de dinero declara en su encabezado si trabaja con o sin impuesto. "Precio unitario" a secas está prohibido como encabezado.

Esto se verifica con prueba automatizada: para un pedido de ejemplo, el renderizado tiene que cumplir las tres igualdades. Es barato y evita la clase de error más cara que tiene este negocio.

### 4.5 Mínimo de compra — **P1 / S**

`clientes.pedidoMinimo` existe, se muestra (`src/modules/clientes/Cliente.jsx:23`) y **no se valida en ninguna parte**, porque su único punto de aplicación es la vista `nuevo`, que no existe. Al portarla: se valida sobre el **subtotal sin impuesto**, para que el criterio no dependa de si el cliente tributa o no; se avisa en el carrito en cuanto falta, con cuánto falta, no al final; y el servidor lo vuelve a validar dentro de la misma transacción que crea el pedido.

---

## 5. Los tres módulos que faltan

Es el grueso del trabajo: sin ellos no hay operación. Cada uno declara qué datos consume, qué escribe y qué valida.

### 5.1 `nuevo` — armar y enviar un pedido · **P0 / L**

Rol distribuidor, y el administrador suplantando a un cliente (`src/modules/clientes/Cliente.jsx:60` ya tiene el atajo y deja `S.cart` listo).

- Catálogo navegable con búsqueda y filtro por línea; solo productos activos (`activos()` en `src/lib/data.js`).
- Por producto: precio efectivo del cliente, impuesto que le corresponde y disponibilidad en **su** bodega de despacho (`clientes.bodegaId`, obligatorio — `ClienteForm.jsx:33`).
- Carrito persistente en `S.cart` mientras dure la sesión, con cantidades editables y eliminación de renglón.
- Totales en vivo: subtotal, impuesto, total, con las reglas de §4.4.
- Aviso de mínimo de compra con el faltante (§4.5).
- La disponibilidad que se muestra es orientativa y la pantalla lo dice. La reserva real la hace el servidor al crear el pedido, en transacción. Dos distribuidores pueden estar mirando el mismo stock.
- Campo de nota y envío. Al enviar: clave de idempotencia, confirmación de precios si cambiaron, y navegación al pedido creado.
- Si el servidor rechaza por stock insuficiente, el error indica **qué renglón** falló y con cuánto, no un mensaje genérico.

### 5.2 `pedido` — el detalle · **P0 / M**

Lo abren todos los roles; cada uno ve lo suyo. `openPedido()` (`src/lib/ui.js:11`) ya existe y guarda la vista de origen para el botón de volver.

- Encabezado: identificador, cliente, bodega, fechas, estado con el indicador de paso que ya existe (`Pipe` en `src/components/ui.jsx:13`).
- Renglones con precio unitario, impuesto unitario y subtotal, cumpliendo §4.4.
- Totales del documento.
- Nota, quién lo creó y, si se creó suplantando, **quién actuó y como quién**. Hoy la suplantación no deja rastro (`src/components/Shell.jsx:30-35`).
- Acciones según permiso, no según rol: cancelar, registrar factura, marcar entregado. Cada acción confirma antes y deja constancia.
- Trazabilidad: qué lotes se despacharon (`lineasDespacho`, que `src/modules/devoluciones/DevolucionDetalle.jsx:36` ya consume) y qué movimientos de inventario generó.
- Para el distribuidor, el mismo detalle sin las acciones internas y sin los lotes.

### 5.3 `preparar` — alistamiento y despacho · **P0 / L**

Rol bodega. La insignia del menú ya cuenta esta cola (`src/lib/access.js` caso `preparar`).

- Cola de pedidos activos de **su** bodega, ordenada por antigüedad.
- Al abrir uno: renglones con cantidad pedida y cantidad a despachar, editable, porque despachar parcial es la realidad.
- Asignación de lote por renglón, con sugerencia FIFO: `pick()` (`src/lib/inventory.js:38-46`) ya la calcula y ya reporta faltante. Se conserva como sugerencia; el operario puede cambiarla.
- Bloqueo de producto terminado en negativo. La política por clase está en `docs/prd/03 §4.4`: producto terminado nunca negativo, insumo sí con aviso.
- Confirmar despacho genera el movimiento `despacho_pedido` y mueve el estado. **En una sola transacción del servidor**, no con `addMov()` desde el navegador (`src/lib/inventory.js:47`).
- Interfaz utilizable con una mano y a pantalla de teléfono: es una pantalla de bodega, no de escritorio. Campos grandes, foco automático en la cantidad, confirmación con teclado.

---

## 6. Permisos, roles y navegación

### 6.1 Menú generado, no escrito — **P0 / M**

`NAV` (`src/lib/access.js:19-37`) es una tabla fija de seis roles. Para que alguien de facturación vea inventario hay que editar el archivo y desplegar.

- El menú se construye a partir de los **permisos efectivos** que devuelve el servidor al iniciar sesión, usando el catálogo de `docs/prd/04 §A2`.
- Cada entrada de `src/modules/registry.jsx` declara qué permiso exige. El menú muestra las que el usuario puede abrir.
- `ensureView` (`src/App.jsx:13-16`) sigue reencauzando, pero contra permisos en vez de contra `NAV`.
- Los roles pasan a ser plantillas de permisos, no constantes. `ROLES` (`src/lib/constants.js:3`) deja de ser la lista cerrada de lo posible.
- Nace la pantalla de administración de permisos: ver los de un rol, sumar o restar permisos sueltos a una persona, con motivo y vencimiento.

### 6.2 Ocultar no es proteger — **P0 / S**

Que el botón no se pinte no impide la operación. Cada acción se valida también en el servidor. El frontend oculta por comodidad; el permiso real lo verifica quien escribe.

### 6.3 Suplantación auditada — **P0 / S**

> **Retirado el 2026-12-23** por decisión del negocio: el superadmin ya no tiene "Ver como". Para pedir por un cliente se usa Nuevo pedido con el cliente elegido, a nombre propio. Para revisar otro rol se entra con un usuario de ese rol.

"Ver como" ya existe (`src/components/Shell.jsx:9-11, 30-35`) y es útil. Se conserva con tres condiciones: exige el permiso correspondiente; la franja superior que ya avisa (`Shell.jsx:41`) se mantiene siempre visible; y **toda escritura hecha suplantando registra las dos identidades**. `isRealAdmin` (`src/lib/access.js:14`) sigue existiendo para lo que no debe ejecutarse suplantando.

### 6.4 Alcance por fila, también en el servidor — **P0 / S**

Hoy el distribuidor ve solo sus pedidos porque el navegador filtra (`src/modules/pedidos/Pedidos.jsx:22`), lo que significa que **los datos de todos los clientes están en su navegador**. El servidor entrega únicamente lo que el alcance permite, en la consulta y en el canal de tiempo real. El filtro del cliente se conserva, pero deja de ser la única barrera.

---

## 7. Producción y Planta: congelado

Decisión del negocio: **el módulo de planta no se trabaja ahora.** No se borra, no se refactoriza y no bloquea nada.

Cómo se congela, **P0 / S**:

- Nace `config/general.modulos = { produccion: false, tiendaWeb: false, … }`. Un módulo apagado no aparece en el menú de ningún rol y su ruta responde "no disponible".
- `src/modules/registry.jsx` conserva las entradas `plan`, `produccion` y `calidad` tal como están. El código se queda, compila y no se toca.
- Los roles `planta` y `calidad` siguen existiendo en el catálogo; simplemente no hay nadie asignado.
- Los datos de ejemplo que hoy tiene se conservan. No se migran datos reales de producción.
- `consumoDiario()` (`src/modules/produccion/helpers.js:7-17`) y `enProduccion()` (`:18-20`) recorren `movimientos` y `producciones` completos. Con el módulo apagado no se ejecutan; cuando se encienda hay que revisarlos contra §8.
- El módulo apagado **no debe entrar en el paquete inicial**: se carga bajo demanda (§8.4).

Lo que sí hay que respetar desde ahora: el inventario de la bodega de planta y los movimientos de tipo `produccion_entrada` y `consumo_insumos` (`src/lib/constants.js:9`) siguen siendo válidos y el resto de la plataforma los lee. Congelar la pantalla no significa sacar sus movimientos del libro mayor.

Cuando se retome, se enciende la bandera. Esa es toda la operación.

---

## 8. Rendimiento

### 8.1 El inventario no se puede seguir recalculando — **P0 / L**

`stockMap()` (`src/lib/inventory.js:7-23`) recorre **todos** los movimientos desde el primero y agrega por bodega, clase, artículo y lote. Hay un caché de una sola entrada, invalidado por cualquier cambio en el arreglo (`:6,9,21`). Con el histórico actual aguanta; con años de operación, no.

El saldo por lote y el disponible por producto los mantiene el servidor y el frontend los **lee**. `stockMap`, `stock`, `lotes` y `pick` se conservan para previsualizar en `preparar`, operando sobre los lotes de **un** producto y **una** bodega, nunca sobre el libro mayor completo.

### 8.2 Reserva calculada en el navegador — **P0 / M**

`reservado()` (`src/lib/inventory.js:30-35`) recorre todos los pedidos activos y todos los traslados pendientes en cada llamada, y `alertasStock()` (`:51-59`) la invoca dentro de un doble bucle de productos por bodegas. En la pantalla de Inicio eso es O(productos × bodegas × pedidos) en cada render. Lo calcula el servidor.

### 8.3 Memorización — **P1 / S**

El estado global se muta y se notifica con `bump()` (`src/lib/store.js`), lo que vuelve a renderizar todo lo suscrito. Mientras los cálculos pesados sigan en el cliente, las listas derivadas y los totales van memorizados por identidad de los datos de entrada, no por render.

### 8.4 Carga diferida y tamaño — **P1 / S**

Un solo paquete con 16 módulos, incluidos los apagados. Cada módulo de `registry.jsx` se importa con `import()` diferido y `Suspense`. Presupuesto: menos de 200 KB comprimidos para el arranque. `papaparse` solo se carga al abrir una importación.

### 8.5 Listas largas — **P2 / M**

Kardex e Inventario pintan todas las filas. Con paginación de servidor (§3.2) el problema casi desaparece; si una vista pasa de unos cientos de filas visibles, se virtualiza.

---

## 9. Preparado para lo que viene

La plataforma va a tener que conversar con sistemas externos de la empresa: numeración de documentos, identificadores fiscales, estados que nacen fuera. Eso no se construye ahora, pero el frontend se diseña para que entre sin reescribirse.

**P1 / M**, en el diseño de cada pantalla con documentos:

- **Un documento puede tener identidad en otro sistema.** Pedidos, facturas, notas crédito, clientes y productos llevan un espacio para identificadores externos. La interfaz los muestra cuando existen y no se rompe cuando están vacíos.
- **Un documento puede estar sincronizado, pendiente o en error.** Cada entidad sincronizable muestra su estado de sincronización, con la fecha del último intento y el mensaje de error si lo hay, más una acción de reintentar para quien tenga permiso. Un error de integración nunca bloquea la operación logística: el pedido se despacha igual.
- **Hay campos que deja de gobernar esta plataforma.** Cuando un dato lo manda un sistema externo, el formulario lo muestra en solo lectura y dice de dónde viene. Hace falta poder marcar un campo así sin rehacer el formulario.
- **Nada se duplica por reintentar.** La clave de idempotencia de §3.4 es el mismo mecanismo.
- **Las operaciones tardan.** Toda acción que dependa de un tercero se modela como asíncrona: se encola, se avisa, se refleja cuando responde. Nunca un formulario bloqueado esperando a un sistema ajeno.
- **Los nombres de sistemas externos salen del código.** Hoy el texto de Facturación nombra un producto contable concreto (`src/modules/facturacion/Facturacion.jsx:52`). Esos textos vienen de configuración.

El mismo diseño sirve para la tienda web, hoy fuera de alcance, y para cualquier otra integración.

---

## 10. Calidad

### 10.1 TypeScript — **P1 / M**

`tsconfig.app.json` está configurado, `@types/react` está instalado y **no hay un solo archivo TypeScript**. Un dominio con dinero, impuestos, estados y unidades es exactamente donde los tipos pagan.

Migración gradual, sin congelar el producto: primero `src/lib/` (lógica pura, sin JSX, donde más duele un error), después `src/services/`, después los módulos a medida que se tocan. Lo primero que se tipa son las entidades y los enums de `docs/prd/03 §3`, compartidos con el servidor en un único lugar, para que un cambio de enum rompa la compilación en vez de romper producción.

### 10.2 Pruebas — **P0 / M**

Hoy no hay ninguna, y `package.json` ni siquiera tiene el script.

Mínimo exigible antes de producción:

- **Dinero y precios**: resolución de precio por cliente, cálculo de impuesto, redondeo por moneda, totales de documento. Son funciones puras: la prueba es barata y es la que evita el error caro.
- **Las tres igualdades de §4.4** sobre un pedido renderizado.
- **Permisos**: dado un conjunto de permisos efectivos, qué entradas de menú y qué acciones aparecen.
- **Inventario**: `pick()` con lotes insuficientes, con lote único, con cantidad exacta.
- **Un recorrido completo**: iniciar sesión, armar carrito, enviar pedido, alistarlo, despacharlo, facturarlo.

### 10.3 Errores — **P1 / S**

`safeView` (`src/App.jsx:18-21`) atrapa el error de una vista y pinta un mensaje; es un buen patrón y se conserva, pero `try/catch` alrededor de `renderView` no captura errores lanzados durante el render de los hijos. Hay que sustituirlo por un error boundary real por módulo, y reportar a un servicio de errores.

### 10.4 Accesibilidad — **P1 / S**

La base es buena: etiquetas asociadas, `role="tablist"`, `aria-selected`, filas de tabla navegables con teclado (`PedidosTable.jsx:10`). Hay que completar: foco visible y gestionado al abrir y cerrar el modal, anuncio de los avisos a lectores de pantalla (`src/lib/ui.js:4-7` los pinta pero no los anuncia), contraste verificado y navegación completa con teclado en `preparar`, que es donde más se usa sin ratón.

### 10.5 Formularios — **P1 / M**

Los formularios leen `ev.currentTarget.elements` por nombre y arman el objeto a mano (`src/modules/clientes/ClienteForm.jsx:14`). Funciona, es ligero y no hay que reescribirlo por gusto. Lo que sí falta: validación declarativa compartida con el servidor, para que la regla de "el NIT es obligatorio si el cliente factura" se escriba una vez. Además, varios formularios releen el documento y lo reescriben entero para no perder campos (`ClienteForm.jsx:13-14`); eso es un parche sobre el `set` destructivo de `db.js` y desaparece cuando el servidor acepte actualización parcial.

---

## 11. Estructura y convenciones

La organización actual es correcta y se conserva: `lib/` lógica pura · `services/` entrada y salida · `hooks/` · `components/` compartido · `modules/<dominio>/` una carpeta por dominio.

Lo que se agrega:

```
src/
  lib/
    dinero.js          ← único lugar con aritmética de dinero (§4.1)
    precios.js         ← resolución de precio efectivo, para previsualizar
    permisos.js        ← permisos efectivos y comprobación en pantalla
  services/
    api.js             ← cliente HTTP, reintentos, idempotencia
    realtime.js        ← canal en vivo y reconexión
    db.js              ← misma interfaz de hoy, por encima de los dos anteriores
  modules/
    <dominio>/
      index.jsx        ← la vista
      <Dominio>.test.*  ← su prueba, al lado
```

Convenciones que ya existen y hay que mantener explícitas, porque es donde se desordena un equipo: un módulo nunca importa de otro módulo salvo componentes claramente compartidos (hoy `PedidosTable` se reutiliza bien desde Inicio y desde la ficha del cliente); `lib/` no importa de `modules/` ni de `services/` salvo `db` donde ya ocurre; todo texto visible en español, en una sola variante; los importes siempre con su moneda.

---

## 12. Higiene del repositorio — **P1 / S**

| Qué | Acción |
|---|---|
| `rizos-felices/` duplica el proyecto entero | Eliminar. Confunde búsquedas, duplica dependencias y nadie sabe cuál es el bueno |
| `vite.config.js` y `vite.config.ts` conviven | Dejar uno |
| `README.md` es la plantilla de Vite | Reescribir: qué es, cómo se levanta, cómo se prueba, cómo se despliega |
| `package.json` sin script de pruebas ni de verificación de tipos | Agregar `test`, `typecheck` y un `verify` que corra lint, tipos y pruebas |
| `docs/` está sin versionar | Versionarlo. Es el activo más valioso del repositorio ahora mismo |
| Textos heredados del artefacto en la interfaz | `src/modules/usuarios/Usuarios.jsx:10,23` y `UsuarioForm.jsx:47` hablan de cuentas y permisos de una herramienta que ya no se usa. Reescribirlos al portar autenticación |

---

## 13. Criterios de aceptación

Verificables, sin interpretación.

**Datos**
1. Desconectar la red deja la aplicación en solo lectura con aviso visible; al reconectar, los datos se actualizan solos.
2. Crear un pedido con doble clic produce un solo pedido.
3. Abrir Pedidos con 10.000 pedidos en la base no descarga los 10.000.

**Dinero e impuestos**
4. Ninguna tabla muestra un precio unitario con impuesto incluido junto a una columna de impuesto.
5. En todo documento, la suma de los subtotales de línea es exactamente el subtotal, y subtotal + impuesto = total.
6. Cambiar `aplicaIva` de un cliente cambia lo que ve ese cliente en su próximo pedido, sin desplegar.
7. Cambiar la tarifa de un producto **no** altera ningún pedido ya creado.
8. El número 19 no aparece en el código del frontend.

**Precios**
9. Dos clientes pueden compartir una lista de precios y se edita una sola vez.
10. La ficha del cliente muestra el precio efectivo por producto y de dónde sale.
11. Si un precio cambia entre armar el carrito y enviarlo, el usuario lo ve y confirma antes de crear.

**Operación**
12. Un distribuidor puede armar un pedido, verlo y seguirlo hasta facturado.
13. Bodega puede alistar con lotes, despachar parcial y el inventario queda correcto.
14. Un pedido por debajo del mínimo se bloquea en pantalla y también en el servidor.

**Permisos**
15. Dar un permiso suelto a una persona cambia su menú al recargar, sin desplegar.
16. Un distribuidor no recibe en su navegador datos de otros clientes.
17. Una acción hecha suplantando queda registrada con las dos identidades.

**Planta**
18. Con el módulo apagado, no aparece en ningún menú y no viaja en el paquete inicial.
19. Encenderlo es cambiar un dato de configuración.

---

## 14. Fases

Orden por dependencia, no por tamaño. Las fases 1 y 2 se pueden solapar con el trabajo de backend de `docs/prd/06`.

| | Qué | Prioridad |
|---|---|---|
| **1. Cimientos** | Capa de datos real, autenticación, módulo de dinero, apagado de planta, higiene del repositorio | P0 |
| **2. Impuestos y precios** | `ivaPct`, `aplicaIva`, listas de precio, pestaña de precios completa, reglas de presentación y sus pruebas | P0 |
| **3. Operación** | `nuevo`, `pedido`, `preparar`. Es la fase larga y la que habilita todo lo demás | P0 |
| **4. Permisos** | Menú por permisos, pantalla de administración, alcance en servidor, suplantación auditada | P0 |
| **5. Escala** | Inventario y reservas desde el servidor, paginación, carga diferida | P0/P1 |
| **6. Calidad** | TypeScript en `lib/` y `services/`, pruebas, error boundaries, accesibilidad | P1 |
| **7. Integraciones** | Identificadores externos, estados de sincronización, campos gobernados afuera | P1 |

La fase 3 no puede empezar antes de la 2: `nuevo` necesita saber calcular y mostrar un total con impuesto, y rehacerlo después cuesta más que esperar.

---

## 15. Fuera de alcance

- **Producción y Planta** (§7): congelado por decisión del negocio.
- **Tienda web**: fuera del MVP por `docs/prd/00`. El módulo se apaga con la misma bandera.
- **Aplicación móvil nativa**: `preparar` se diseña para teléfono, en el navegador.
- **Informes y analítica**: más allá de las cifras que hoy muestra Inicio.
- **Multi-idioma**: la operación es en español.

---

## 16. Decisiones pendientes del frontend

Estas son de frontend; las de negocio y backend están en `docs/prd/08 §2`.

| # | Pregunta | Recomendación |
|---|---|---|
| F1 | ¿Router de verdad o se conserva la vista en el estado global? | Router con URL real: hoy no se puede compartir el enlace de un pedido ni usar el botón de atrás |
| F2 | ¿Migrar todo a TypeScript o solo `lib/` y `services/`? | Empezar por ahí y extender al tocar cada módulo |
| F3 | ¿Tiempo real con WebSocket o SSE? | SSE si el flujo es solo del servidor al cliente: más simple y atraviesa mejor los intermediarios |
| F4 | ¿Se conserva el estado global propio o entra una biblioteca? | Conservarlo. Son 12 líneas, funciona y no justifica la dependencia |
| F5 | ¿El carrito sobrevive al cierre de sesión? | No. Que sobreviva al recargar la página, nada más: un carrito viejo con precios viejos es una fuente de reclamos |
| F6 | ¿Qué pasa con un pedido cuyo producto se desactiva a mitad de camino? | El pedido sigue; el producto deja de ofrecerse. Hay que decidir si se avisa a bodega |
