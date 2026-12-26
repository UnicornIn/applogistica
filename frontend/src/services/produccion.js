/* Órdenes de producción y liberación de lotes contra el servidor (/producciones). */
import { pedir, nuevaClave } from './api.js';
import { refrescarOperacion, refrescarInventario } from './dbServidor.js';

const despues = async r => { await Promise.all([refrescarOperacion(), refrescarInventario()]); return r; };
const paso = (id, accion, cuerpo) => pedir('POST', `/producciones/${encodeURIComponent(id)}/${accion}`, cuerpo ? { cuerpo } : {}).then(despues);

export const crear = d => pedir('POST', '/producciones', { cuerpo: d, cabeceras: { 'Idempotency-Key': nuevaClave() } }).then(despues);
export const liberar = (id, cantidad, observacion) => paso(id, 'liberar', { cantidad, observacion: observacion || null });
export const corregir = (id, cantidad, motivo) => paso(id, 'corregir', { cantidad, motivo });
export const rechazar = (id, motivo) => paso(id, 'rechazar', { motivo });
export const cancelar = id => paso(id, 'cancelar');
