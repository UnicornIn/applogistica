# 08 — Riesgos, decisiones y preguntas

---

## 1. Riesgos

### R1 — Tres vistas críticas no existen · P0 · L
`nuevo`, `pedido` y `preparar` no están portadas (`01 §0`). Son justo donde viven el carrito, el precio por cliente, el pedido mínimo, la validación de disponibilidad y el despacho por lote.

**Impacto**: no hay pedido que validar. El backend de pedidos se construiría contra un contrato que nadie ejerce.
**Mitigación**: portarlas en la fase 2, junto al backend transaccional (`03 §7`). Reconstruir el contrato desde el artefacto original si sigue disponible — sería la fuente más fiel.

### R2 — Doble venta del mismo stock · P0 · M
La disponibilidad se calcula en el navegador sobre una copia en memoria (`01 §5.2`). Dos distribuidores pueden comprometer el mismo inventario.
**Mitigación**: `03 §4.3` — transacción con `find_one_and_update` condicionado sobre el saldo. Verificado que el Atlas actual las soporta.

### R3 — El SKU no cruza · P0 · M
Los ids antiguos (`P0xx`) no son los SKU de Shopify que applogistica exige (`05 §2.1`).
**Impacto**: sin la tabla puente no hay catálogo ni líneas de pedido migrables.
**Mitigación**: B1 y B2 de `06 §2`, arrancadas antes que el backend. Si no cruzan, el corte se aplaza.

### R4 — Nadie tiene NIT · P0 · M
Ni el modelo antiguo ni applogistica lo guardan (`05 §5`). Sin NIT no hay factura electrónica.
**Mitigación**: carga manual de los 12 clientes activos. No bloquea el corte; bloquea Siigo.

### R5 — El inventario arranca sin pasado · P1 · M
El modelo antiguo no tiene lotes ni movimientos (`02 §4.3`). El histórico es irreconstruible.
**Impacto**: las devoluciones sobre pedidos migrados no pueden proponer lote.
**Mitigación**: `carga_inicial` con lote `L-INICIAL` desde conteo físico (`06 §4`). Asumido y documentado.

### R6 — Pérdida de confianza por precios distintos · P1 · S
El redondeo del frontend antiguo cobró 17.9 como 18 (`02 §5.2`). Al migrar, los totales recalculados no van a cuadrar con los guardados.
**Mitigación**: no "corregir" el histórico. Informe de diferencias firmado por Operaciones (`06 §6`).

### R7 — El tiempo real se perdió · P1 · M
`onSnapshot` es local (`01 §5.9`). Las colas de trabajo y las badges asumen datos frescos.
**Mitigación**: WebSocket en la fase 3 (`03 §4.4`).

### R8 — `/snapshot` completo no escala · P1 · M
11 colecciones enteras en cada inicio de sesión (`01 §1`). Hoy son ~600 pedidos; `movimientos` crece sin techo.
**Mitigación**: colección `saldos` actualizada en transacción y, cuando haga falta, paginación local a `db.js` (`03 §6`).

### R9 — Doble descuento de inventario con Siigo · P1 · M
Si Siigo también maneja stock, cada despacho se descuenta dos veces (`07 §5`).
**Mitigación**: decidir **antes** de integrar. Recomendación: la plataforma es la fuente de verdad.

### R10 — Las contraseñas pueden no migrar · P2 · S
Hash bcrypt de passlib (`02 §1`). Si no es compatible, 35 personas pierden el acceso el día del corte.
**Mitigación**: B6 de `06 §2`. Si falla, restablecimiento forzado avisado con antelación.

### R11 — Dos copias del código fuente · P2 · S
`applogistica/rizos-felices/src` es una copia parcial y desactualizada de `applogistica/src` (le faltan 10 módulos y `registry.jsx` difiere).
**Mitigación**: borrarla antes de que alguien edite la equivocada.

### R12 — Producción se dio por "fase final" pero ya está construida · P2 · S
Plan, NuevaOrden, OrdenDetalle, Calidad, OpReq y helpers están portados y funcionando (`01 §4.11`).
**Impacto**: planear el backend sin ellos dejaría módulos vivos sin respaldo.
**Mitigación**: su modelo de datos entra desde el inicio (`03 §3.4`), aunque la fase se ejecute al final.

## 2. Decisiones que necesito de ti

Las referencia `05` y `06`. No las tomo yo porque son de negocio.

| # | Decisión | Dónde |
|---|---|---|
| **D1** | `unidades_individuales` (múltiplos de 6 para MEN, 12 para SPECIAL) no tiene equivalente. ¿Se conserva la regla? | `05 §1` |
| **D2** | `clientes.tipo` es obligatorio y no se puede derivar. ¿Todos como "Distribuidor" y se corrigen a mano? | `05 §1.2` |
| **D3** | `margenes.descuento` y `margenes.tipo_codigo`: no sé qué significan. ¿Se descartan? | `05 §2` |
| **D4** | Tabla puente `P0xx → SKU` de Shopify. **Bloqueante.** | `05 §2.1` |
| **D5** | Las 24 órdenes nunca procesadas: ¿migrar como pendientes o cerrarlas antes del corte? | `05 §3.1` |
| **D6** | Pedidos migrados sin lote: ¿se acepta que una devolución sobre ellos exija escribir el lote a mano? | `06 §5` |

## 3. Preguntas, de la que más bloquea a la que menos

**1. ¿Existe todavía el artefacto original de claude.ai?**
Las tres vistas sin portar (R1) son el corazón del sistema. Si el artefacto sigue accesible, el contrato se reconstruye con fidelidad en vez de inferirse. Es la pregunta que más trabajo ahorra o cuesta.

**2. ¿Puedes conseguir el CSV de productos de Shopify con los SKU reales?**
Sin eso no hay catálogo, no hay líneas de pedido y no hay migración (D4, R3). Todo el plan se apoya en esto.

**3. ¿Quién carga los NIT y los datos fiscales de los 12 clientes activos?**
Bloquea Siigo por completo (R4). No es trabajo de desarrollo y nadie está asignado.

**4. ¿Se factura al montar el pedido o al despacharlo? ¿Y qué pasa si bodega despacha menos de lo pedido?**
Para la contadora. Cambia el modelo de cartera y la relación factura↔despacho (`07 §4`). Hoy el sistema antiguo ya despacha cantidades distintas a las pedidas.

**5. ¿La plataforma o Siigo es la fuente de verdad del inventario?**
Si es Siigo, los lotes y la liberación de calidad pierden sentido (R9, `07 §5`). Es una decisión de fondo.

**6. ¿Quién se hace responsable de las tres barandas de Mongo?**
Resuelto el motor (MongoDB Atlas, `03 §2`), lo que queda es que validadores JSON Schema, `Decimal128` en montos y transacciones explícitas **no se salteen** bajo presión de entrega. Son justo lo que faltó en la plataforma anterior. Conviene que alguien las revise en cada code review.

**7. ¿Cuántas bodegas van a existir de verdad?**
Hoy el modelo antiguo tiene dos CDI (medellin, guarne) y applogistica trae dos de semilla. Si van a ser más, el alcance por bodega (`04 §A3`) y los traslados importan mucho más.

**8. ¿Quiénes serán los superadmin?**
Los 3 `admin` actuales pasan a superadmin por omisión (`06 §3`). ¿Es correcto, o alguno debería tener menos?

**9. ¿Hay alguien con rol de calidad?**
El rol existe en applogistica y no en el modelo antiguo (`05 §1.3`). Si nadie libera lotes, la producción se traba en `por_liberar`.

**10. ¿Qué fecha de corte buscas?**
El plan son ~14 días desde que B1, B3 y B4 arrancan (`06 §5`). Sin fecha objetivo no puedo priorizar entre lo que es P0 real y lo que puede esperar.
