/* Precios contra el servidor (/precios). El servidor resuelve el precio, el IVA y los
   totales; la pantalla solo los muestra. En modo demostración no se usa. */
import { pedir, nuevaClave } from './api.js';
import { refrescarMaestros } from './dbServidor.js';

const q = o => new URLSearchParams(Object.entries(o).filter(([, v]) => v != null && v !== '')).toString();
const ifMatch = v => (v != null ? { 'If-Match': String(v) } : {});

export const fichaCliente = id => pedir('GET', `/precios/clientes/${encodeURIComponent(id)}`);

export const guardarEspeciales = (clienteId, precios, motivo, version) =>
  pedir('PUT', `/precios/clientes/${encodeURIComponent(clienteId)}/especiales`,
    { cuerpo: { precios, motivo: motivo || null }, cabeceras: ifMatch(version) });

export const lista = id => pedir('GET', `/precios/listas/${encodeURIComponent(id)}`);

export async function crearLista(d){
  const r = await pedir('POST', '/precios/listas', { cuerpo: d, cabeceras: { 'Idempotency-Key': nuevaClave() } });
  await refrescarMaestros();
  return r;
}

export async function editarLista(id, d, version){
  const r = await pedir('PUT', `/precios/listas/${encodeURIComponent(id)}`, { cuerpo: d, cabeceras: ifMatch(version) });
  await refrescarMaestros();
  return r;
}

export const asignaciones = filtro => pedir('GET', `/precios/asignaciones?${q(filtro)}`).then(r => r.items);
export const asignar = d => pedir('POST', '/precios/asignaciones', { cuerpo: d });
export const cerrarAsignacion = id => pedir('POST', `/precios/asignaciones/${id}/cerrar`, { cuerpo: {} });
export const borrarAsignacion = id => pedir('DELETE', `/precios/asignaciones/${id}`);

export const historial = filtro => pedir('GET', `/precios/historial?${q(filtro)}`).then(r => r.items);

/* Previsualización del carrito: precio, IVA y totales tal como los cobraría el servidor. */
export const cotizar = (clienteId, items) => pedir('POST', '/precios/cotizar', { cuerpo: { clienteId, items } });
