/* Facturas contra el servidor (/facturas). El número, los totales y los datos fiscales
   los pone el servidor; la pantalla muestra lo que devuelve. */
import { pedir } from './api.js';
import { refrescarPedidos } from './dbServidor.js';

const ruta = id => `/facturas/${encodeURIComponent(id)}`;

async function despues(r){ await refrescarPedidos(); return r; }

export const crear = (pedidoId, observaciones) =>
  pedir('POST', '/facturas', { cuerpo: { pedidoId, observaciones: observaciones || null } }).then(despues);

export const obtener = id => pedir('GET', ruta(id));

/* Las más recientes primero; `desde`/`hasta` en ms, ambos incluidos. */
export async function listar({ desde, hasta, clienteId } = {}){
  const docs = []; let antes = null;
  do{
    const q = new URLSearchParams({ limite: '200', ...(antes ? { antes } : {}),
      ...(Number.isFinite(desde) ? { desde: new Date(desde).toISOString() } : {}), ...(Number.isFinite(hasta) ? { hasta: new Date(hasta + 1).toISOString() } : {}),
      ...(clienteId ? { clienteId } : {}) });
    const p = await pedir('GET', `/facturas?${q}`);
    docs.push(...p.items); antes = p.siguiente;
  }while(antes && docs.length < 1000);
  return docs;
}

export const registrarSiigo = (id, numero, cufe) =>
  pedir('POST', `${ruta(id)}/siigo`, { cuerpo: { numero, cufe: cufe || null } });
export const anular = (id, motivo) => pedir('POST', `${ruta(id)}/anular`, { cuerpo: { motivo } }).then(despues);
