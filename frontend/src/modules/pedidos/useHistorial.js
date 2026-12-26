import { useEffect, useState } from 'react';
import { L } from '../../lib/data.js';
import { rango } from '../../lib/rango.js';
import { MODO_SERVIDOR } from '../../services/api.js';
import { hayMasPedidos, historialPedidos } from '../../services/dbServidor.js';

/* En memoria están los pedidos más recientes. Si hay más viejos y se elige un cliente o unas
   fechas que no alcanzan a cubrir, se piden al servidor: la lista y los totales tienen que
   estar completos. */
export default function useHistorial(clienteId){
  const recientes = L('pedidos'), [desde, hasta] = rango();
  const masViejo = recientes.reduce((m, p) => Math.min(m, p.fechas?.recibido || Infinity), Infinity);
  const incompleto = MODO_SERVIDOR && hayMasPedidos() && desde <= masViejo;
  const pedir = incompleto && (!!clienteId || desde !== -Infinity || hasta !== Infinity);
  const clave = [clienteId, desde, hasta].join('|');
  const [h, setH] = useState({ clave: null, docs: null });
  useEffect(() => {
    if(!pedir) return;
    let vivo = true;
    historialPedidos({ clienteId, desde, hasta }).then(docs => { if(vivo) setH({ clave, docs }); }, () => { if(vivo) setH({ clave, docs: null }); });
    return () => { vivo = false; };
  }, [clave, clienteId, desde, hasta, pedir, recientes]);
  const mio = pedir && h.clave === clave;
  return { pedidos: mio && h.docs ? h.docs : recientes, cargando: pedir && !mio, parcial: incompleto && !(mio && h.docs) };
}
