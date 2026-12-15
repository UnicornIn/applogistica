/* Datos. Con VITE_API_URL habla con el servidor; sin ella usa la base local de demostración.
   La interfaz es la misma en los dos casos, así que las pantallas no cambian. */
import { MODO_SERVIDOR } from './api.js';
import { db as local } from './dbLocal.js';
import { db as servidor } from './dbServidor.js';

export const db = MODO_SERVIDOR ? servidor : local;
