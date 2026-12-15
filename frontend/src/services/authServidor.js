/* Autenticación real contra el servidor (/auth). */
import { S } from '../lib/store.js';
import { pedir, renovar, setToken } from './api.js';

const aCuenta = u => ({ id: u.id, name: u.nombre, email: u.email, owner: !!u.esSuperadmin, rolId: u.rolId, permisos: u.permisos });

export const ACCOUNTS = []; // en modo servidor no hay cuentas de demostración

export async function login(email, clave){
  try{
    const s = await pedir('POST', '/auth/login', { cuerpo: { email, clave } });
    setToken(s.tokenAcceso);
    return aCuenta(s.usuario);
  }catch(e){
    if(e.code === 'no_autenticado') return null; // credenciales inválidas: el formulario muestra su mensaje
    throw e;
  }
}

/* Al recargar la página el token en memoria se pierde: se recupera con la cookie de renovación. */
export async function restore(){
  try{ const s = await renovar(); return aCuenta(s.usuario); }
  catch{ return null; }
}

export async function logout(){
  try{ await pedir('POST', '/auth/logout'); }catch{ /* la sesión local se cierra igual */ }
  setToken(null);
}

const usuarios = () => S.D.usuarios || [];
export const profiles = ids => Object.fromEntries(ids.map(i => [i, { name: usuarios().find(u => u.id === i)?.nombre }]));
export const search = q => usuarios()
  .filter(u => !u.esSuperadmin && ((u.nombre || '') + (u.email || '')).toLowerCase().includes((q || '').toLowerCase()))
  .map(u => ({ id: u.id, name: u.nombre }));
