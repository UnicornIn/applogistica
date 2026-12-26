# Checklist del flujo principal

Recorrido de punta a punta: cliente → pedido → despacho → entrega → factura.
Hazlo en orden, porque cada parte usa lo que dejó la anterior. Toma nota del número del pedido.

**Usuarios:** los de prueba están en `backend/usuarios-prueba.local.md`. Para tener dos roles abiertos a la vez, usa una ventana de incógnito.

## 1. Cliente nuevo y su acceso (superadmin)

- [ ] En **Clientes → Nuevo cliente**, llena nombre, NIT, ciudad, dirección, correo y bodega Medellín.
- [ ] En "Múltiplos por línea", pon un múltiplo a una línea (por ejemplo, 6).
- [ ] En "Pedido mínimo", pon $300.000 sin IVA.
- [ ] Deja marcado "Crear su acceso" y guarda. Aparece una ventana con el correo y la contraseña: cópialos.
- [ ] En la ficha, pestaña **Resumen**, la persona sale en "Acceso a la plataforma".
- [ ] En **Usuarios** aparece la misma persona una sola vez, asignada a ese cliente.
- [ ] Al crear otro cliente con ese mismo correo de acceso, no deja y avisa que ya existe.

## 2. Precios (superadmin)

- [ ] En la ficha, pestaña **Precios**, pon un precio especial a un producto y guarda.
- [ ] El historial de precios muestra el cambio.

## 3. Stock (superadmin)

- [ ] En **Inventario → Registrar carga o ajuste**, escribe un lote para todos y carga 50 unidades de dos productos en Medellín, en un solo registro.
- [ ] El stock de los dos sube 50 y el movimiento sale en **Kardex**.
- [ ] Anota stock, reservado y disponible de uno de ellos en Medellín.

## 4. Pedido (el distribuidor nuevo)

- [ ] Entra con el correo y la contraseña del paso 1.
- [ ] El menú solo muestra Nuevo pedido y Mis pedidos.
- [ ] El producto con precio especial sale con ese precio.
- [ ] Una cantidad que no cumple el múltiplo se marca y no deja pedir.
- [ ] Por debajo del mínimo no deja pedir y dice cuánto falta.
- [ ] Arriba se ven siempre, aunque baje por la lista, su pedido mínimo (y cuánto le falta) y de a cuántas unidades se pide. No ve cuánto stock hay.
- [ ] Pedir más de lo que hay marca la cantidad, avisa que no alcanza (sin decir cuánto hay) y no deja pedir.
- [ ] Haz un pedido válido con 10 unidades del producto que cargaste. Queda en "Recibido".
- [ ] Subtotal + IVA = total.
- [ ] En "Mis pedidos" solo ve los suyos.

## 5. Despacho (bodega Medellín)

- [ ] El pedido sale en "Pedidos por despachar".
- [ ] En **Inventario**: el stock sigue igual, reservado subió 10 y disponible bajó 10.
- [ ] Bodega Guarne **no** ve este pedido.
- [ ] Abre el pedido y pulsa "Empezar a preparar".
- [ ] Baja una cantidad de 10 a 8, escribe la nota y pulsa "Despachar parcial".
- [ ] El total se recalcula con 8 y se ve el lote del que salió.
- [ ] En **Inventario**: el stock bajó 8 y reservado volvió a como estaba.
- [ ] Bodega no tiene botón para marcar la entrega.

## 6. Entrega (el distribuidor nuevo)

- [ ] En "Mis pedidos", pestaña **Despachados**, abre el pedido. La lista siempre abre en "En curso", y un pedido despachado ya no está ahí.
- [ ] Pulsa "Recibí mi pedido". Queda en "Entregado".

## 7. Factura (facturación)

- [ ] El pedido sale en **Por facturar**. Pulsa "Facturar".
- [ ] La factura trae 8 unidades, no 10, y el mismo total del pedido.
- [ ] "Descargar PDF" baja el archivo e "Imprimir" usa una sola hoja.
- [ ] Anula la factura con un motivo. El pedido vuelve a "Por facturar".
- [ ] Factúralo otra vez. Sale con otro número.
- [ ] A un cliente sin NIT, dirección o ciudad no deja facturarle y dice qué falta.

## 8. Cancelación (superadmin)

- [ ] Haz otro pedido para ese cliente y cancélalo con un motivo. Lo reservado queda libre.

## 9. Accesos (superadmin)

- [ ] Desde la ficha del cliente, "Editar o cambiar contraseña": pon una nueva. La anterior deja de servir.
- [ ] Quita "Acceso activo" a esa persona. Ya no puede entrar.

## Lo que todavía no se puede probar

- **Correos:** se ven en el pedido como "Por enviar". El backend los envía solo, cada 30 segundos, si `SMTP_CLAVE` está en `backend/.env`.
- **Siigo:** el número se anota a mano en la factura.
- **Devoluciones y tienda web:** aún no guardan en el servidor. Devoluciones solo la ve el superadmin.
- **Producción:** todavía no descuenta material de empaque.
