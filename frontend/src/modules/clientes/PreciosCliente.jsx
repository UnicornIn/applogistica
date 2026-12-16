/* Pestaña de precios del cliente contra el servidor (§3.5c).
   Muestra por producto el PVP, el precio con descuento general, el especial y el precio
   efectivo que el servidor le va a cobrar, con su origen. Desde aquí se asignan listas. */
import { useEffect, useState } from 'react';
import { L } from '../../lib/data.js';
import { N, money, fd, toDI, inicioDia, finDia } from '../../lib/format.js';
import { run, openModal } from '../../lib/ui.js';
import { Table, Empty } from '../../components/ui.jsx';
import * as precios from '../../services/precios.js';

const ORIGEN = { lista: 'Lista', especial: 'Especial', descuento: 'Descuento general', pvp: 'PVP' };

function Historial({ clienteId }){
  const [filas, setFilas] = useState(null);
  useEffect(() => { precios.historial({ clienteId }).then(setFilas, () => setFilas([])); }, [clienteId]);
  if(!filas) return <p className="sub">Cargando…</p>;
  if(!filas.length) return <Empty>Todavía no hay cambios de precio.</Empty>;
  const nombre = sku => L('productos').find(p => p.id === sku)?.nombre || sku;
  return <Table heads={['Fecha', 'Lista', 'Producto', ['Antes', 'r'], ['Después', 'r'], 'Quién', 'Motivo']}
    rows={filas.map(c => <tr key={c.id}><td>{fd(Date.parse(c.creadoEn))}</td><td>{c.listaId}</td><td>{nombre(c.sku)}{c.cantMinima > 1 ? <div className="sub">desde {c.cantMinima} und</div> : null}</td>
      <td className="r">{c.precioAntes == null ? '—' : N(c.precioAntes).toLocaleString('es-CO')}</td>
      <td className="r">{c.precioDespues == null ? 'Retirado' : N(c.precioDespues).toLocaleString('es-CO')}</td>
      <td>{L('usuarios').find(u => u.id === c.usuarioId)?.nombre || c.usuarioId}</td><td>{c.motivo || '—'}</td></tr>)} />;
}

function Asignaciones({ ficha, recargar }){
  const [ahora] = useState(() => Date.now());
  const listas = L('listasPrecio').filter(l => l.moneda === ficha.moneda && l.activa !== false);
  const asignar = async ev => {
    ev.preventDefault(); const f = ev.currentTarget.elements;
    const desde = inicioDia(f.desde.value), hoy = f.desde.value === toDI(ahora);
    const ok = await run(() => precios.asignar({
      clienteId: ficha.clienteId, listaId: f.lista.value, prioridad: N(f.prioridad.value),
      desde: hoy ? null : desde,  // hoy = desde ya, para que rija en este momento
      hasta: finDia(f.hasta.value),
    }), 'Lista asignada.');
    if(ok) recargar();
  };
  const cerrar = async a => { if(await run(() => precios.cerrarAsignacion(a.id), 'La lista dejó de regir para este cliente.')) recargar(); };
  const borrar = async a => { if(await run(() => precios.borrarAsignacion(a.id), 'Asignación borrada.')) recargar(); };
  const nombre = a => a.listaNombre || a.listaId;
  return (<>
    <h3>Listas asignadas</h3>
    {ficha.asignaciones.length
      ? <Table heads={['Lista', ['Prioridad', 'r'], 'Desde', 'Hasta', 'Estado', '']}
          rows={ficha.asignaciones.map(a => {
            const futura = a.programada;
            return <tr key={a.id}><td>{nombre(a)}<div className="sub">{a.listaId}{a.listaMoneda && a.listaMoneda !== ficha.moneda ? ` · en ${a.listaMoneda}, no aplica` : ''}</div></td>
              <td className="r">{a.prioridad}</td><td>{fd(Date.parse(a.desde))}</td><td>{a.hasta ? fd(Date.parse(a.hasta) - 1) : 'Sin fin'}</td>
              <td>{a.vigente ? 'Vigente' : futura ? 'Programada' : 'Terminada'}</td>
              <td className="r">{a.vigente && <button className="btn sm" onClick={() => cerrar(a)}>Terminar hoy</button>}{futura && <button className="btn sm" onClick={() => borrar(a)}>Borrar</button>}</td></tr>;
          })} />
      : <p className="sub">Sin listas asignadas: se usan sus precios especiales y, si no hay, el descuento general.</p>}
    {listas.length
      ? <form onSubmit={asignar} className="grid3" style={{ alignItems: 'end', marginTop: 10 }}>
          <div><label htmlFor="pa-l">Asignar lista en {ficha.moneda}</label><select id="pa-l" name="lista" required>{listas.map(l => <option key={l.id} value={l.id}>{l.nombre} ({l.id})</option>)}</select></div>
          <div><label htmlFor="pa-p">Prioridad (mayor gana)</label><input id="pa-p" name="prioridad" type="number" min="0" max="100" defaultValue="0" /></div>
          <div><label htmlFor="pa-d">Desde</label><input id="pa-d" name="desde" type="date" defaultValue={toDI(ahora)} /></div>
          <div><label htmlFor="pa-h">Hasta (opcional)</label><input id="pa-h" name="hasta" type="date" /></div>
          <div><button className="btn" type="submit">Asignar</button></div>
        </form>
      : <p className="help">No hay listas activas en {ficha.moneda}. Créalas en Maestros, Listas de precio.</p>}
  </>);
}

export default function PreciosCliente({ x }){
  const [ficha, setFicha] = useState(null);
  const [error, setError] = useState(null);
  const [vuelta, setVuelta] = useState(0);
  const recargar = () => setVuelta(v => v + 1);
  useEffect(() => {
    let vivo = true;
    precios.fichaCliente(x.id).then(f => { if(vivo){ setFicha(f); setError(null); } }, e => { if(vivo) setError(e.message); });
    return () => { vivo = false; };
  }, [x.id, vuelta]);

  if(error) return <div className="note bk">No se pudieron cargar los precios: {error}</div>;
  if(!ficha) return <p className="sub">Cargando precios…</p>;
  const m = ficha.moneda;

  const guardar = async ev => {
    ev.preventDefault(); const f = ev.currentTarget.elements, nuevos = {};
    ficha.productos.forEach(p => { const v = f['p_' + p.sku]?.value; if(v !== undefined && v !== '') nuevos[p.sku] = v; });
    const ok = await run(() => precios.guardarEspeciales(x.id, nuevos, f.motivo.value.trim(), ficha.versionPropia), 'Precios guardados.');
    if(ok){ f.motivo.value = ''; recargar(); }
  };

  return (<>
    <p className="sub">Compra en <b>{m}</b> · {ficha.aplicaIva ? 'paga IVA' : 'no paga IVA'} · descuento general {N(ficha.descuentoPct)}%.
      {ficha.monedaPvp !== m && <> Como el PVP está en {ficha.monedaPvp}, un producto sin lista ni precio especial no tiene precio para este cliente.</>}</p>
    <Asignaciones ficha={ficha} recargar={recargar} />
    <h3>Precios por producto</h3>
    <p className="help">El precio efectivo es el que el servidor va a cobrar por una unidad: primero la lista asignada de mayor prioridad, luego el precio especial, luego el descuento general. Los precios no incluyen IVA.</p>
    <form onSubmit={guardar}>
      <Table heads={['Producto', ['PVP', 'r'], ['Con descuento', 'r'], [`Especial (${m})`, 'r'], ['Precio efectivo', 'r'], 'De dónde sale']}
        rows={ficha.productos.map(p => <tr key={p.sku}>
          <td>{p.nombre}{p.activo ? null : <span className="sub"> (inactivo)</span>}<div className="sub">{p.sku}</div></td>
          <td className="r">{p.pvp == null ? '—' : money(p.pvp, ficha.monedaPvp)}</td>
          <td className="r">{p.conDescuento == null ? '—' : money(p.conDescuento, m)}</td>
          <td className="r"><input type="number" min="0" step="any" name={'p_' + p.sku} defaultValue={p.especial ?? ''} aria-label={'Precio especial ' + p.nombre} /></td>
          <td className="r">{p.efectivo ? money(p.efectivo.precio, m) : <span className="sub">Sin precio</span>}</td>
          <td>{p.efectivo ? ORIGEN[p.efectivo.origen] : '—'}{p.efectivo?.listaPrecioId && p.efectivo.origen === 'lista' ? <div className="sub">{p.efectivo.listaPrecioId}</div> : null}</td>
        </tr>)} />
      <div className="grid2" style={{ alignItems: 'end' }}>
        <div><label htmlFor="pc-m">Motivo del cambio</label><input id="pc-m" name="motivo" placeholder="Ej.: negociación anual 2027" minLength={3} /></div>
        <div className="btns"><button className="btn" type="button" onClick={() => openModal('Historial de precios', <Historial clienteId={x.id} />, { wide: true })}>Ver historial</button><button className="btn pk" type="submit">Guardar precios especiales</button></div>
      </div>
    </form>
  </>);
}
