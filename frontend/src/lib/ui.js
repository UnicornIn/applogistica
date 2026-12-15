import { S, bump } from './store.js';
export const closeModal = () => { S.modal = null; bump(); };
export const openModal = (title, body, opts = {}) => { S.modal = { title, body, wide: !!opts.wide }; bump(); };
export function toast(msg, bad){
  const t = { id: Math.random(), msg, bad }; S.toasts = [...S.toasts, t]; bump();
  setTimeout(() => { S.toasts = S.toasts.filter(x => x.id !== t.id); bump(); }, bad ? 6000 : 3500);
}
/* Los errores del servidor traen código y datos (§6.5). Se muestra el dato útil, no un texto genérico. */
export function errMsg(e){
  if(e?.code === 'invalid_argument'){
    if(e.status === 403 || !e.status) return 'No tienes permiso para guardar este cambio o un dato no es válido.';
    const det = e.datos?.errores?.[0];
    if(det) return `${e.message}: ${det.campo} — ${det.mensaje}`;
    if(e.datos?.ids) return `${e.message}: ${e.datos.ids.join(', ')}`;
  }
  return e?.message || 'No se pudo guardar. Intenta de nuevo.';
}
export async function run(fn, ok){ try{ await fn(); if(ok) toast(ok); return true; }catch(err){ console.error(err); toast(errMsg(err), true); return false; } }
export const go = (v, param = null, tab = null) => { S.view = v; S.param = param; S.tab = tab; S.modal = null; window.scrollTo(0, 0); bump(); };
export const openPedido = id => { if(S.view !== 'pedido') S.back = S.view; go('pedido', id); };
