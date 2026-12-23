import { useEffect, useState } from 'react';
import { MODO_SERVIDOR } from '../services/api.js';
import { kardex } from '../services/inventario.js';

/* Kardex del servidor para los filtros dados. En modo demostración devuelve null
   y la vista sigue calculando sobre el libro local. */
export default function useKardex(bodegaId, clase, item, desde, hasta, version){
  const [res, setRes] = useState({ clave: null, datos: null });
  const clave = [bodegaId, clase, item, desde, hasta].join('|');
  useEffect(() => {
    if(!MODO_SERVIDOR || !bodegaId) return;
    let vivo = true;
    kardex({ bodegaId, clase, item, desde, hasta })
      .then(k => { if(vivo) setRes({ clave, datos: k }); })
      .catch(e => { if(vivo) setRes({ clave, datos: { error: e.message, filas: [] } }); });
    return () => { vivo = false; };
  }, [clave, bodegaId, clase, item, desde, hasta, version]);
  if(!MODO_SERVIDOR) return null;
  // Mientras llegan los filtros nuevos se siguen mostrando los anteriores
  return { ...(res.datos || { filas: [] }), cargando: res.clave !== clave };
}
