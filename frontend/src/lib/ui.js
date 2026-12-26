import { S, bump } from './store.js';
import { money, fd } from './format.js';
import { prod } from './data.js';
export const closeModal = () => { S.modal = null; bump(); };
export const openModal = (title, body, opts = {}) => { S.modal = { title, body, wide: !!opts.wide }; bump(); };
export function toast(msg, bad){
  const t = { id: Math.random(), msg, bad }; S.toasts = [...S.toasts, t]; bump();
  setTimeout(() => { S.toasts = S.toasts.filter(x => x.id !== t.id); bump(); }, bad ? 6000 : 3500);
}
/* Los errores del servidor traen código y datos (§6.5). Se muestra el dato útil, no un texto genérico. */
/* El servidor nombra los productos por SKU; en pantalla se lee el nombre. */
const conNombres = msg => msg.replace(/[\w-]+/g, t => prod(t)?.nombre || t);
export const errMsg = e => conNombres(mensajeDe(e));
function mensajeDe(e){
  if(e?.code === 'invalid_argument'){
    if(e.status === 403 || !e.status) return 'No tienes permiso para guardar este cambio o un dato no es válido.';
    const det = e.datos?.errores?.[0];
    if(det) return `${e.message}: ${det.campo} — ${det.mensaje}`;
    if(e.datos?.ids) return `${e.message}: ${e.datos.ids.join(', ')}`;
  }
  const d = e?.datos || {};
  switch(e?.code){
    case 'vigencia_solapada': return `${e.message}${d.listaId ? ` (lista ${d.listaId}, desde ${fd(Date.parse(d.desde))}${d.hasta ? ' hasta ' + fd(Date.parse(d.hasta)) : ', sin fin'})` : ''}.`;
    case 'conflicto_version': return 'Otra persona cambió este registro mientras lo editabas. Recarga y vuelve a intentarlo.';
    // Al distribuidor el servidor no le dice cuánto hay
    case 'stock_insuficiente': return d.disponible == null ? `No hay suficiente ${d.sku || 'stock'} para la cantidad que pediste. Baja la cantidad o escríbenos.` : `No hay suficiente ${d.sku || 'stock'}: pediste ${d.pedido ?? '?'} y hay ${d.disponible ?? 0} disponibles.`;
    case 'pedido_minimo': return `El pedido no alcanza el mínimo de ${money(d.minimo, d.moneda)} ${d.conIva ? 'con' : 'sin'} IVA: faltan ${money(d.faltante, d.moneda)}.`;
    case 'precio_desactualizado': return `El precio de ${d.sku || 'un producto'} cambió a ${money(d.precioVigente, d.moneda)}. Revisa el pedido y confirma.`;
    case 'negativo_no_permitido': return e.message;
    case 'demasiados_intentos': return e.message;
    default:
  }
  return e?.message || 'No se pudo guardar. Intenta de nuevo.';
}
export async function run(fn, ok){ try{ await fn(); if(ok) toast(ok); return true; }catch(err){ console.error(err); toast(errMsg(err), true); return false; } }
export const go = (v, param = null, tab = null) => { S.view = v; S.param = param; S.tab = tab; S.modal = null; window.scrollTo(0, 0); bump(); };
/* Recuerda de dónde se vino (vista y su parámetro) para que Volver regrese ahí. */
const abrir = (v, id) => { if(S.view !== v){ S.back = S.view; S.backParam = S.param; } go(v, id); };
export const openPedido = id => abrir('pedido', id);
export const openFactura = id => abrir('factura', id);
export const volver = def => go(S.back || def, S.back ? S.backParam : null);
