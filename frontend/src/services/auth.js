/* Autenticación. Con VITE_API_URL habla con el servidor; sin ella usa las cuentas de demostración.
   Las pantallas importan solo de aquí y no saben cuál de las dos está activa. */
import { MODO_SERVIDOR } from './api.js';
import * as local from './authLocal.js';
import * as servidor from './authServidor.js';

const impl = MODO_SERVIDOR ? servidor : local;

export const ACCOUNTS = impl.ACCOUNTS;
export const login = (email, clave) => impl.login(email, clave);
export const logout = () => impl.logout();
export const restore = async () => (MODO_SERVIDOR ? servidor.restore() : local.currentAccount());
export const profiles = ids => impl.profiles(ids);
export const search = q => impl.search(q);
