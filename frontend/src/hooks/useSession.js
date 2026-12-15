import { useEffect, useState } from 'react';
import { S } from '../lib/store.js';
import { restore, logout } from '../services/auth.js';
import { onSesionExpirada } from '../services/api.js';
import { toast } from '../lib/ui.js';

/* Cuenta activa + cierre de sesión. Al cargar intenta recuperar la sesión anterior. */
export default function useSession(){
  const [acct, setAcct] = useState(null);
  const [restoring, setRestoring] = useState(true);

  const limpiar = () => { S.view = null; S.preview = null; S.D = {}; setAcct(null); };
  const signOut = async () => { await logout(); limpiar(); };

  useEffect(() => {
    let vivo = true;
    restore().then(a => { if(vivo){ setAcct(a); setRestoring(false); } });
    onSesionExpirada(() => { limpiar(); toast('Tu sesión expiró. Vuelve a iniciar sesión.', true); });
    return () => { vivo = false; };
  }, []);

  return { acct, setAcct, signOut, restoring };
}
