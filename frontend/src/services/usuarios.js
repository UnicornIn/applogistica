/* Usuarios y contraseñas contra el servidor. La contraseña nunca viaja en el documento del
   usuario: se asigna aparte (/auth/usuarios/{id}/clave) y el servidor guarda solo su hash. */
import { pedir, nuevaClave } from './api.js';
import { refrescarMaestros } from './dbServidor.js';

export async function crearUsuario(datos, clave){
  const u = await pedir('POST', '/usuarios', { cuerpo: datos, cabeceras: { 'Idempotency-Key': nuevaClave() } });
  await asignarClave(u.id, clave);
  await refrescarMaestros();
  return u;
}

export async function editarUsuario(id, datos, version){
  const u = await pedir('PUT', `/usuarios/${encodeURIComponent(id)}`, { cuerpo: datos, cabeceras: { 'If-Match': String(version) } });
  await refrescarMaestros();
  return u;
}

export const asignarClave = (id, clave) => pedir('POST', `/auth/usuarios/${encodeURIComponent(id)}/clave`, { cuerpo: { clave } });
export const cambiarMiClave = (actual, nueva) => pedir('POST', '/auth/clave', { cuerpo: { actual, nueva } });

/* Contraseña temporal legible para dictar o copiar: sin 0/O ni 1/l. */
export function claveTemporal(){
  const abc = 'abcdefghjkmnpqrstuvwxyzABCDEFGHJKLMNPQRSTUVWXYZ23456789';
  const r = crypto.getRandomValues(new Uint32Array(14));
  const s = Array.from(r, n => abc[n % abc.length]).join('');
  return `${s.slice(0, 5)}-${s.slice(5, 10)}-${s.slice(10)}`;
}
