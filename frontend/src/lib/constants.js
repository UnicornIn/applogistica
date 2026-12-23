// saldos y disponible solo llegan con servidor; en modo demostración quedan vacías
export const COLS = ['config','productos','insumos','clientes','usuarios','solicitudes','pedidos','movimientos','traslados','devoluciones','producciones','saldos','disponible','listasPrecio'];
export const ICON = {inicio:'🏠',pedidos:'🧾',pedido:'🧾',nuevo:'🛒',inventario:'📦',kardex:'📒',traslados:'🚚',devoluciones:'↩️',preparar:'📋',plan:'📈',produccion:'🏭',calidad:'✅',facturacion:'💵',factura:'💵',clientes:'👥',listas:'🏷️',cliente:'👤',catalogo:'🧴',shopify:'🛍️',usuarios:'🔑',config:'⚙️'};
export const ROLES = {admin:'Super admin',distribuidor:'Distribuidor',bodega:'Bodega',planta:'Planta',calidad:'Calidad',facturacion:'Facturación'};
// Dos ejes (§4.1): `estado` es el logístico y `estadoPago` el de facturación y cobro.
// 'facturado' como estado logístico solo existe en datos viejos del modo demostración.
export const EST = {recibido:'Recibido',asignado:'Recibido',preparacion:'En preparación',despachado:'Despachado',entregado:'Entregado',facturado:'Facturado',cancelado:'Cancelado'};
export const FLOW = ['recibido','preparacion','despachado','entregado'];
export const PAGO = {sin_facturar:'Sin facturar',facturado:'Facturado',parcial:'Abono parcial',pagado:'Pagado',anulado:'Anulado',legado:'Histórico'};
export const SALIO = ['despachado','entregado','facturado'];
export const facturado = p => p.estadoPago === 'facturado' || p.estado === 'facturado';
export const porFacturar = p => ['despachado','entregado'].includes(p.estado) && !facturado(p) && (p.estadoPago || 'sin_facturar') === 'sin_facturar';
export const flowIdx = e => FLOW.indexOf(e==='asignado'?'recibido':e);
export const ACTIVE = ['recibido','asignado','preparacion'];
export const TIPOS_CLI = ['Distribuidor','Peluquería o salón','Centro de experiencia','Tienda'];
export const MOV = {carga_inicial:'Carga inicial',ajuste_manual:'Ajuste manual',ajuste_conteo:'Ajuste',despacho_pedido:'Despacho de pedido',traslado_salida:'Traslado enviado',traslado_entrada:'Traslado recibido',devolucion:'Devolución recibida',produccion_entrada:'Lote liberado',consumo_insumos:'Consumo de empaque',entrada_insumos:'Entrada de empaque',venta_web:'Venta tienda web'};
export const PRESETS = [['todo','Todo'],['hoy','Hoy'],['7','Últimos 7 días'],['mes','Este mes'],['mesant','Mes anterior']];
