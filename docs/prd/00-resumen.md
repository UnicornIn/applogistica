# 00 — Resumen

PRD técnico del backend y la base de datos de **applogistica**, más el plan para migrar desde **distribuidores**. Análisis de solo lectura: no se modificó código ni datos de ninguna de las dos plataformas.

**Versión 2.** Corrige 27 puntos detectados en revisión cruzada. Los originales están en `_v1/`; el detalle, en `09-registro-de-cambios.md`.

| | |
|---|---|
| `01-contrato-applogistica.md` | Qué espera el front: entidades, flujos, roles, reglas |
| `02-inventario-distribuidores.md` | Qué hay en la plataforma antigua y qué falló |
| `03-backend-requerido.md` | Motor, **enums canónicos**, modelo de datos, API, reservas |
| `04-permisos-y-precios.md` | Permisos granulares, varios superadmin, listas con vigencia |
| `05-mapeo-migracion.md` | Campo antiguo → campo nuevo |
| `06-plan-migracion.md` | Pasos, verificaciones, corte y reversa |
| `07-preparacion-siigo.md` | Modelo de datos fiscal, **sin llamar a la API** |
| `08-riesgos-y-preguntas.md` | Riesgos, decisiones pendientes, estimación, seguridad |
| `09-registro-de-cambios.md` | Qué se verificó y qué se corrigió |
| `10-apendice-siigo-despues-del-panel.md` | Automatizaciones aparcadas |
| `PRD-consolidado.md` | Todo lo anterior en un solo documento |

---

## Alcance

**Entra ahora**: backend base, base de datos, permisos, precios, migración y lo necesario para el panel de administración. "Siigo friendly" entra **solo como modelo de datos** (campos fiscales y colecciones creadas, sin llamar a la API).

**Fuera del MVP**: la tienda web (importación de catálogo y de pedidos de Shopify). Eso elimina el CSV de Shopify como prerrequisito y permite que los ids `P0xx` actuales sean los SKU (`05 §2.1`).

**Se aparca** hasta que exista el frontend del panel: facturación automática, recibos, notas crédito, recordatorios por correo y borrador de exportación. Están en `10`.

## Los cuatro hallazgos que condicionan el plan

**1. La conversión de applogistica está incompleta.** `nuevo` (carrito y creación de pedido), `pedido` (detalle) y `preparar` (despacho) no tienen módulo (`src/modules/registry.jsx:23`). Son donde viven el precio por cliente, el pedido mínimo, la validación de stock y la asignación de lotes. **El backend de pedidos no tiene contra qué validarse**, y son 3–4 semanas de frontend.

**2. Los nombres de las columnas de precio están invertidos.** Verificado contra producción: `precios.con_iva_colombia` es la base **sin** IVA, y `sin_iva_colombia` es esa base × 1.19. El backend suma 19% sobre la primera, así que el resultado es correcto pese al nombre. Además, **antes del 2025-09-03 no se cobraba IVA a nadie**. Esto cambió el mapeo de migración y la forma de conciliar.

**3. El histórico está más sucio de lo que parecía.** 349 pedidos únicos (no 583: 234 ids están duplicados entre dos colecciones). 65 pedidos nunca pasaron por bodega. 10 productos usados en 494 líneas ya no existen en el catálogo, y 3 de ellos tampoco en el respaldo. Ningún pedido guarda número de factura ni saldo.

**4. Producción ya está construida.** Plan, Órdenes y Calidad están portados y funcionando. Su modelo entra desde el inicio, aunque la fase se ejecute al final.

## Decisiones tomadas

| Qué | Decisión |
|---|---|
| Motor | **MongoDB Atlas**, base `rizos_ops` separada de producción. Replica set de 3 miembros y transacciones verificadas |
| Reservas | Colección `disponible` con `reservado` materializado; `findOneAndUpdate` condicionado dentro de transacción |
| Negativos | `pt` nunca negativo; insumos sí, con aviso; ventas web → decisión N1 |
| IVA | Atributo del **producto** (`ivaPct`), con `clientes.aplicaIva` para exportación y exentos; congelado en la línea del pedido |
| Redondeo | `Decimal128` con escala por moneda: COP a 0 decimales, USD a 2. Medio hacia arriba |
| Estados | Dos ejes, enums únicos en `03 §3`. `legado` para lo migrado |
| Escritura | Las colecciones operativas solo se escriben por endpoints de negocio, nunca por CRUD genérico |
| Contraseñas | Los 45 hashes son bcrypt `$2b$`: se aceptan y se re-hashean a argon2id en el primer ingreso |

## Decisiones pendientes

Diez abiertas, todas de negocio o proceso, con opciones y recomendación en `08 §2`: ventas web sin stock (N1), múltiplos por línea (N2), tipo de cliente (N3), márgenes (N5), los 65 pedidos abiertos (N6), **fuente de verdad del inventario (N7)**, almacenamiento de comprobantes (N8), proveedor de correo (N9), lenguaje del backend (N10) y ocultar la tienda web (N11). **N4 quedó resuelta** por el cambio de alcance.

## Prioridades

1. **Decidir N7**: si Siigo lleva el inventario, los lotes y la liberación de calidad de applogistica pierden sentido.
2. **Arrancar el conteo físico** por bodega y SKU: es el único prerrequisito largo que queda.
3. **Rotar las credenciales SMTP**: se imprimen en claro en los registros de la plataforma vieja (`08 §C4`). Esto no espera al corte.
4. Fase 1: colecciones con validadores, autenticación real y adaptador de `db.js`.
5. Fase 2: pedidos transaccionales **y** portar las tres vistas faltantes. Es trabajo de back y de front a la vez.
6. Separar los dos ejes de estado antes de cualquier trabajo de facturación.
7. Migración, una vez estén el CSV, los NIT y el conteo físico.

## Estimación

**≈ 4 a 5 meses** con dos personas en paralelo; **5 a 7** con una sola. Supuestos y desglose por fase en `08 §C3`.

> Los "~14 días" de `06 §5` son **solo la ventana de la migración**, no el plazo del proyecto.

## Lo que no es trabajo de desarrollo y nadie tiene asignado

Es el camino crítico real: **conteo físico por bodega y SKU** · tipo de cliente de los 12 activos · fórmula de materiales e insumos de Planta · validación del flujo de facturación con la contadora. Los NIT ya no bloquean el corte, solo Siigo.

---

Las 10 preguntas, ordenadas por cuánto bloquean, están al final de `08`.
