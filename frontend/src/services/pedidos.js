/* Pedidos contra el servidor (/pedidos). El precio, el IVA, el mínimo y la reserva los
   resuelve el servidor; la pantalla muestra lo que devuelve. */
import { pedir } from './api.js';
import { refrescarPedidos, refrescarInventario } from './dbServidor.js';

const ruta = id => `/pedidos/${encodeURIComponent(id)}`;

async function despues(r){
  await Promise.all([refrescarPedidos(), refrescarInventario()]);
  return r;
}

/* `clave` es la de idempotencia del carrito: un doble clic o un reintento no crea dos pedidos. */
export const crear = (cuerpo, clave) =>
  pedir('POST', '/pedidos', { cuerpo, cabeceras: { 'Idempotency-Key': clave } }).then(despues);

export const obtener = id => pedir('GET', ruta(id));

export const preparar = id => pedir('POST', `${ruta(id)}/preparar`).then(despues);
export const despachar = (id, lineas, nota) =>
  pedir('POST', `${ruta(id)}/despachar`, { cuerpo: { lineas, nota: nota || null } }).then(despues);
export const entregar = id => pedir('POST', `${ruta(id)}/entregar`).then(despues);
export const cancelar = (id, motivo) =>
  pedir('POST', `${ruta(id)}/cancelar`, { cuerpo: { motivo } }).then(despues);
