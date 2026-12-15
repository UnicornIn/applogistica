/* Cliente HTTP del servidor.
   - El token de acceso vive solo en memoria: nunca en localStorage, donde un script inyectado podría leerlo.
   - El de renovación vive en una cookie HttpOnly que el navegador manda solo a /auth.
   - Ante un 401 se renueva una vez y se reintenta; si no se puede, se avisa con onSesionExpirada. */

export const API = (import.meta.env.VITE_API_URL || '').replace(/\/$/, '');
export const MODO_SERVIDOR = !!API;

let token = null;
let renovando = null;
let alExpirar = () => {};

export const setToken = t => { token = t; };
export const onSesionExpirada = f => { alExpirar = f; };

/* Error con el código y los datos del servidor: { error: { codigo, mensaje, datos } } */
export class ErrorApi extends Error {
  constructor(status, cuerpo){
    const e = cuerpo?.error || {};
    super(e.mensaje || `Error ${status}`);
    this.status = status;
    this.code = e.codigo || 'interno';
    this.datos = e.datos || {};
  }
}

async function crudo(metodo, ruta, { cuerpo, cabeceras } = {}){
  const h = { ...cabeceras };
  if(cuerpo !== undefined) h['Content-Type'] = 'application/json';
  if(token) h.Authorization = 'Bearer ' + token;
  let r;
  try{
    r = await fetch(API + ruta, { method: metodo, headers: h, credentials: 'include', body: cuerpo === undefined ? undefined : JSON.stringify(cuerpo) });
  }catch{
    throw Object.assign(new Error('Sin conexión con el servidor. Revisa tu red e intenta de nuevo.'), { code: 'sin_conexion' });
  }
  if(r.status === 204) return { r, datos: null };
  const datos = await r.json().catch(() => null);
  return { r, datos };
}

/* Renovación compartida: si varias peticiones vencen a la vez, se renueva una sola vez. */
export function renovar(){
  renovando ||= crudo('POST', '/auth/refresh')
    .then(({ r, datos }) => { if(!r.ok) throw new ErrorApi(r.status, datos); token = datos.tokenAcceso; return datos; })
    .finally(() => { renovando = null; });
  return renovando;
}

export async function pedir(metodo, ruta, opciones = {}){
  let { r, datos } = await crudo(metodo, ruta, opciones);
  if(r.status === 401 && !ruta.startsWith('/auth/')){
    try{ await renovar(); }catch{ token = null; alExpirar(); throw new ErrorApi(401, datos); }
    ({ r, datos } = await crudo(metodo, ruta, opciones));
  }
  if(!r.ok) throw new ErrorApi(r.status, datos);
  return datos;
}

export const nuevaClave = () => (crypto.randomUUID ? crypto.randomUUID() : Date.now().toString(36) + Math.random().toString(36).slice(2));
