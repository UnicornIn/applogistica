# 00 — Resumen

PRD técnico del backend y la base de datos que necesita **applogistica**, más el plan para migrar desde **distribuidores**. Análisis de solo lectura: no se modificó código ni datos de ninguna de las dos plataformas.

| | |
|---|---|
| `01-contrato-applogistica.md` | Qué espera el front: entidades, flujos, roles, reglas |
| `02-inventario-distribuidores.md` | Qué hay en la plataforma antigua y qué falló |
| `03-backend-requerido.md` | API, modelo de datos, elección de motor |
| `04-permisos-y-precios.md` | Permisos granulares, varios superadmin, listas de precio con vigencia |
| `05-mapeo-migracion.md` | Campo antiguo → campo nuevo |
| `06-plan-migracion.md` | Pasos, verificaciones, corte y reversa |
| `07-preparacion-siigo.md` | Facturas, abonos, cola de sincronización |
| `08-riesgos-y-preguntas.md` | Riesgos, decisiones pendientes y mis 10 preguntas |

---

## Los tres hallazgos que cambian el plan

**1. La conversión de applogistica está incompleta.** Tres vistas referenciadas por la navegación no tienen módulo: `nuevo` (carrito y creación de pedido), `pedido` (detalle) y `preparar` (despacho de bodega). `src/modules/registry.jsx:23`. Son exactamente donde viven el precio por cliente, el pedido mínimo, la validación de stock y la asignación de lotes.

No es un detalle: **el backend de pedidos no tiene contra qué validarse.** Por eso la entidad `pedidos` de este PRD está reconstruida desde quienes la consumen, no desde quien la escribe, y cada campo lleva su nivel de confianza.

**2. No hay nada que reutilizar del backend, y conviene que así sea.** `distribuidores` acepta el precio que le manda el cliente sin revalidarlo (`Backend/app/orders/routes.py:83`), cobra 17.9 como 18 por un redondeo del navegador, no guarda la moneda de ningún monto y parte un mismo pedido en dos colecciones. Cada una de esas fallas tiene una lección directa en el diseño nuevo.

**3. Producción ya está construida.** El brief la daba como fase final, pero Plan, Órdenes, Calidad y sus ayudantes están portados y funcionando. Su modelo de datos entra desde el inicio, aunque la fase se ejecute al final.

## Motor: MongoDB Atlas, el que ya tienen

Verificado contra el clúster de producción: **replica set de 3 miembros, MongoDB 8.0.34, transacciones disponibles** (se probó una sesión real).

Eso decide la cuestión. El requisito central —no vender dos veces el mismo stock— exige transacciones multi-documento, y ya están andando sin trabajo adicional. Sumado a que los datos de applogistica son genuinamente documentales (`fechas{}`, `items[]`, `bom[]`) y a que el equipo ya opera Atlas, cambiar de motor solo agregaría riesgo.

**Lo que Mongo no frena hay que ponerlo a mano**, y no es opcional: validadores JSON Schema en todas las colecciones, `Decimal128` en todo monto, y transacciones explícitas donde hay dinero o stock. Son exactamente las tres cosas cuya ausencia produjo las fallas de la plataforma anterior. Detalle en `03 §2.3`.

La migración, aclarado de paso, **cuesta lo mismo contra cualquier motor**: el modelo nuevo no se parece al viejo, así que cada documento se reescribe igual (`03 §2.4`).

## Sobre los cuatro requisitos

| | Estado |
|---|---|
| **1. Permisos dinámicos** | Hoy el menú está en código (`src/lib/access.js:19`). Diseño: permisos como datos, roles como plantillas, concesiones y revocaciones por usuario. Cambiar un poder pasa a ser un `INSERT`. `04 §A2` |
| **2. Precio especial por distribuidor** | Ya existe y funciona (`src/lib/inventory.js:61`). Le falta vigencia, historial, moneda y reutilización entre clientes. `04 §B2` |
| **3. Varios superadmin** | Hoy es una bandera en código, uno solo (`src/services/auth.js:3`). Pasa a columna, con la regla de que nunca quede cero. `04 §A4` |
| **4. Escalable, con producción contemplada** | El modelo de producción entra completo desde el inicio. El cuello de botella es `movimientos`, que se resuelve con una colección de saldos actualizada dentro de la transacción. `03 §3.3`, `§6` |

## Prioridades

### Ahora — bloquean todo lo demás
1. **Conseguir el CSV de Shopify con los SKU reales.** Sin él no hay catálogo ni migración (`08` P2).
2. **Recuperar el artefacto original** si todavía existe: es la fuente fiel de las tres vistas perdidas (`08` P1).
3. Colecciones con validadores, autenticación real y adaptador de `db.js` manteniendo la interfaz actual — los 82 archivos del front siguen funcionando sin tocarse (`03 §4.1`).

### Enseguida
5. Pedidos transaccionales con precio resuelto en el servidor, **más portar las tres vistas faltantes**. Es trabajo de front y de back a la vez.
6. Separar los dos ejes de estado, logístico y de pago. Hacerlo **antes** de Siigo, no después (`07 §2`).
7. Tiempo real por WebSocket y permisos granulares.

### Después
8. Migración desde `distribuidores` (~14 días desde que arranquen la carga de SKU, los NIT y el conteo físico).
9. Siigo, por fases: primero las tablas y la facturación manual con saldos controlados, después la API.
10. Traslados, devoluciones, importaciones, producción.

## Lo que no es trabajo de desarrollo y nadie tiene asignado

Es el camino crítico real:

- **SKU reales de Shopify** y su equivalencia con los `P0xx` actuales.
- **NIT y datos fiscales** de los 12 clientes activos.
- **Conteo físico** por bodega y SKU para el saldo inicial.
- **Fórmula de materiales** e insumos, de Planta.
- **Validación del flujo de facturación con la contadora** (`07 §4`).

Ninguno se resuelve migrando datos. Conviene arrancarlos ya, en paralelo con el backend.

---

Las 10 preguntas, ordenadas por cuánto bloquean, están al final de `08-riesgos-y-preguntas.md`.
