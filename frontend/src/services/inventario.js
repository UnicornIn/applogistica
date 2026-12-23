/* Inventario contra el servidor (/inventario). En modo demostración no se usa:
   lib/inventory.js sigue calculando sobre el libro local. */
import { pedir, nuevaClave } from './api.js';
import { refrescarInventario } from './dbServidor.js';

const ENDPOINT = {
  carga_inicial: 'carga-inicial',
  ajuste_manual: 'ajuste',
  ajuste_conteo: 'ajuste',
  entrada_insumos: 'entrada-insumos',
};

/* Registra un movimiento manual. Los que nacen de pedidos, traslados,
   devoluciones o producción los genera el servidor en sus propios endpoints. */
export async function registrarMovimiento(tipo, bodega, lineas, nota){
  const ruta = ENDPOINT[tipo];
  if(!ruta) throw Object.assign(new Error('Este movimiento lo registra su propio módulo, que todavía no está conectado al servidor.'), { code: 'no_disponible' });
  // Lote vacío o "-": el servidor pone L-INICIAL en cargas y "-" en insumos sin lote
  const limpias = lineas.map(l => ({
    ...(tipo === 'entrada_insumos' ? {} : { clase: l.clase }),
    item: l.item, lote: l.lote && l.lote !== '-' ? l.lote : (ruta === 'ajuste' ? '-' : null), cant: l.cant,
  }));
  const cuerpo = ruta === 'ajuste'
    ? { bodegaId: bodega, tipo, motivo: nota || '', lineas: limpias }
    : { bodegaId: bodega, lineas: limpias, nota: nota || null };
  const r = await pedir('POST', `/inventario/${ruta}`, { cuerpo, cabeceras: { 'Idempotency-Key': nuevaClave() } });
  await refrescarInventario();
  return r;
}

/* Kardex calculado en el servidor: saldo inicial antes de `desde` y saldo corrido por línea. */
export async function kardex({ bodegaId, clase, item, desde, hasta }){
  const q = new URLSearchParams({ bodegaId, clase });
  if(item) q.set('item', item);
  if(Number.isFinite(desde)) q.set('desde', new Date(desde).toISOString());
  if(Number.isFinite(hasta)) q.set('hasta', new Date(hasta + 1).toISOString());
  return pedir('GET', `/inventario/kardex?${q}`);
}
