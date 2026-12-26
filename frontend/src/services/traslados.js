/* Traslados contra el servidor (/traslados): él aparta, saca y entra el stock. */
import { pedir, nuevaClave } from './api.js';
import { refrescarOperacion, refrescarInventario } from './dbServidor.js';

const despues = async r => { await Promise.all([refrescarOperacion(), refrescarInventario()]); return r; };
const mover = paso => id => pedir('POST', `/traslados/${encodeURIComponent(id)}/${paso}`).then(despues);

export const crear = d => pedir('POST', '/traslados', { cuerpo: d, cabeceras: { 'Idempotency-Key': nuevaClave() } }).then(despues);
export const despachar = mover('despachar');
export const recibir = mover('recibir');
export const cancelar = mover('cancelar');
