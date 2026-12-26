import { useState } from 'react';
import { L, bodName, prodName } from '../../lib/data.js';
import { ctx, isRealAdmin } from '../../lib/access.js';
import { N, num, fdt } from '../../lib/format.js';
import { openModal, closeModal, toast, run } from '../../lib/ui.js';
import { Table, Uname } from '../../components/ui.jsx';
import * as produccion from '../../services/produccion.js';
import { OP_EST } from './helpers.js';

const diferencia = (real, plan) => {
  const d = N(real) - N(plan);
  return d === 0 ? 'Salió lo planeado.' : `${num(Math.abs(d))} ${d < 0 ? 'menos' : 'más'} de lo planeado.`;
};

function Liberar({ o }){
  const [cant, setCant] = useState(o.cantidad); const [obs, setObs] = useState(''); const [ocupado, setOcupado] = useState(false);
  const n = Math.floor(N(cant));
  const hacer = async (fn, ok) => { if(ocupado) return; setOcupado(true); const bien = await run(fn, ok); setOcupado(false); if(bien) closeModal(); };
  const liberar = e => { e.preventDefault(); hacer(() => produccion.liberar(o.id, n, obs.trim()), `Lote ${o.lote} liberado: ${num(n)} unidades en ${bodName(o.bodegaId)}.`); };
  const rechazar = () => {
    const m = obs.trim(); if(m.length < 3){ toast('Escribe el motivo del rechazo en Observación.', true); document.getElementById('ol-r')?.focus(); return; }
    hacer(() => produccion.rechazar(o.id, m), 'Lote rechazado. No entra al inventario.');
  };
  return (<><h3>Registrar lo que salió</h3>
    <form onSubmit={liberar}>
      <div className="grid2">
        <div><label htmlFor="ol-q">Unidades que salieron</label><input id="ol-q" type="number" min="1" step="1" value={cant} onChange={e => setCant(e.target.value)} required />
          <div className="help">{n > 0 && diferencia(n, o.cantidad)} Entran a {bodName(o.bodegaId)}.</div></div>
        <div><label htmlFor="ol-r">Observación o motivo de rechazo</label><input id="ol-r" value={obs} maxLength={500} onChange={e => setObs(e.target.value)} /></div>
      </div>
      <div className="btns"><button className="btn pk" type="submit" disabled={ocupado}>Liberar lote</button><button className="btn" type="button" disabled={ocupado} onClick={rechazar}>Rechazar lote</button></div>
    </form></>);
}

function Corregir({ o }){
  const [abierto, setAbierto] = useState(false);
  const [cant, setCant] = useState(o.cantidadLiberada); const [motivo, setMotivo] = useState(''); const [ocupado, setOcupado] = useState(false);
  if(!abierto) return <div className="btns"><button className="btn" onClick={() => setAbierto(true)}>Corregir la cantidad</button></div>;
  const guardar = async e => {
    e.preventDefault(); if(ocupado) return; setOcupado(true);
    const ok = await run(() => produccion.corregir(o.id, Math.floor(N(cant)), motivo.trim()), 'Cantidad corregida. El inventario ya quedó ajustado.');
    setOcupado(false); if(ok) closeModal();
  };
  return (<><h3>Corregir la cantidad</h3>
    <form onSubmit={guardar}>
      <div className="grid2">
        <div><label htmlFor="oc-q">Unidades que salieron</label><input id="oc-q" type="number" min="0" step="1" value={cant} onChange={e => setCant(e.target.value)} required /><div className="help">La diferencia se suma o se resta en {bodName(o.bodegaId)}.</div></div>
        <div><label htmlFor="oc-m">Motivo</label><input id="oc-m" value={motivo} minLength={3} maxLength={500} onChange={e => setMotivo(e.target.value)} required /></div>
      </div>
      <div className="btns"><button className="btn pk" type="submit" disabled={ocupado || Math.floor(N(cant)) === o.cantidadLiberada}>Guardar corrección</button></div>
    </form></>);
}

function Detalle({ id }){
  const o = L('producciones').find(x => x.id === id); if(!o) return null;
  const c = ctx(), puede = isRealAdmin(c) || c.rol === 'planta', cal = isRealAdmin(c) || c.rol === 'calidad', f = o.fechas || {};
  const cancelar = async () => { if(await run(() => produccion.cancelar(o.id), 'Orden cancelada.')) closeModal(); };
  return (<>
    <div className="kv">
      <div><span>Producto</span><b>{prodName(o.sku)}</b></div><div><span>Lote</span><b>{o.lote}</b></div>
      <div><span>Bodega</span><b>{bodName(o.bodegaId)}</b></div><div><span>Estado</span><b>{OP_EST[o.estado]}</b></div>
      <div><span>Planeado</span><b>{num(o.cantidad)}</b></div>
      {o.cantidadLiberada != null && <div><span>Salieron</span><b>{num(o.cantidadLiberada)}</b><div className="sub">{diferencia(o.cantidadLiberada, o.cantidad)}</div></div>}
    </div>
    {o.nota && <div className="note">{o.nota}</div>}
    {o.observacion && <div className="note">{o.observacion}</div>}
    {o.motivoRechazo && <div className="err">Rechazado: {o.motivoRechazo}</div>}
    <p className="sub">Creada {fdt(f.planeada)}{f.liberada ? ` · Liberada ${fdt(f.liberada)}` : ''}{f.rechazada ? ` · Rechazada ${fdt(f.rechazada)}` : ''}{f.cancelada ? ` · Cancelada ${fdt(f.cancelada)}` : ''}</p>
    {o.correcciones?.length > 0 && <><h3>Correcciones</h3>
      <Table heads={['Fecha', ['Antes', 'r'], ['Después', 'r'], 'Motivo', 'Por']} rows={o.correcciones.map((x, i) => (
        <tr key={i}><td className="nowrap">{fdt(x.fecha)}</td><td className="r">{num(x.antes)}</td><td className="r">{num(x.despues)}</td><td>{x.motivo}</td><td><Uname id={x.usuarioId} /></td></tr>))} /></>}
    {cal && o.estado === 'por_liberar' && <Liberar o={o} />}
    {cal && o.estado === 'liberada' && <Corregir key={o.cantidadLiberada} o={o} />}
    {puede && o.estado === 'por_liberar' && <div className="btns"><button className="btn ghost" onClick={cancelar}>Cancelar orden</button></div>}
  </>);
}
export const openOp = id => { if(L('producciones').some(x => x.id === id)) openModal(`Orden ${id}`, <Detalle id={id} />, { wide: true }); };
