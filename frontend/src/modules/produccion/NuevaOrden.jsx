import { useState } from 'react';
import { activos, bodegas, cfg } from '../../lib/data.js';
import { N } from '../../lib/format.js';
import { openModal, closeModal, toast, run, go } from '../../lib/ui.js';
import * as produccion from '../../services/produccion.js';
import { defLote } from './helpers.js';

function Form({ sku0, q0 }){
  const ps = activos(), bs = bodegas().filter(b => b.activo !== false);
  const [sku, setSku] = useState(sku0); const [cantidad, setCantidad] = useState(q0 || '');
  const [bodegaId, setBodega] = useState(cfg().bodegaPlanta || '');
  const [lote, setLote] = useState(defLote(sku0)); const [nota, setNota] = useState('');
  const [enviando, setEnviando] = useState(false);
  const cambiarSku = v => { if(lote === defLote(sku)) setLote(defLote(v)); setSku(v); };
  const submit = async e => {
    e.preventDefault(); if(enviando) return;
    setEnviando(true);
    const ok = await run(() => produccion.crear({ sku, bodegaId, cantidad: Math.floor(N(cantidad)), lote: lote.trim(), nota: nota.trim() || null }),
      'Orden creada. Ya está en Liberación de lotes.');
    setEnviando(false);
    if(ok){ closeModal(); go('produccion'); }
  };
  return (
    <form onSubmit={submit}>
      <div className="grid2">
        <div><label htmlFor="op-s">Producto</label>
          <select id="op-s" value={sku} onChange={e => cambiarSku(e.target.value)}>{ps.map(p => <option key={p.id} value={p.id}>{p.nombre}</option>)}</select></div>
        <div><label htmlFor="op-b">Bodega a la que entra</label>
          <select id="op-b" value={bodegaId} onChange={e => setBodega(e.target.value)} required>
            <option value="">Elige la bodega</option>{bs.map(b => <option key={b.id} value={b.id}>{b.nombre}</option>)}</select></div>
        <div><label htmlFor="op-q">Cantidad planeada</label><input id="op-q" type="number" min="1" step="1" value={cantidad} onChange={e => setCantidad(e.target.value)} required /></div>
        <div><label htmlFor="op-l">Lote</label><input id="op-l" value={lote} maxLength={60} onChange={e => setLote(e.target.value)} required /></div>
      </div>
      <label htmlFor="op-n">Nota</label><input id="op-n" value={nota} maxLength={500} onChange={e => setNota(e.target.value)} />
      <div className="help">Al producirla, registra en Liberación de lotes cuántas unidades salieron. Hasta entonces no suma al inventario.</div>
      <div className="btns"><button className="btn pk" type="submit" disabled={enviando}>{enviando ? 'Creando…' : 'Crear orden'}</button></div>
    </form>
  );
}
export function openNuevaOrden(sku, q){
  const ps = activos(); if(!ps.length){ toast('El catálogo está vacío.', true); return; }
  if(!bodegas().length){ toast('Primero crea una bodega en Configuración.', true); return; }
  openModal('Nueva orden de producción', <Form sku0={sku || ps[0].id} q0={q} />, { wide: true });
}
