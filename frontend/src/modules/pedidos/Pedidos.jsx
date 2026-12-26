import { useEffect, useState } from 'react';
import { S, bump } from '../../lib/store.js';
import { ACTIVE } from '../../lib/constants.js';
import { L, cli, bodegas, esInternacional } from '../../lib/data.js';
import { inR } from '../../lib/rango.js';
import { N, money } from '../../lib/format.js';
import { go } from '../../lib/ui.js';
import { Head, Empty } from '../../components/ui.jsx';
import DateBar from '../../components/DateBar.jsx';
import PedidosTable from './PedidosTable.jsx';
import { MODO_SERVIDOR } from '../../services/api.js';
import { hayMasPedidos, historialCliente } from '../../services/dbServidor.js';

const FILTROS = {
  activos:    ['En curso',    p => ACTIVE.includes(p.estado)],
  despachado: ['Despachados', p => p.estado === 'despachado'],
  entregado:  ['Entregados',  p => p.estado === 'entregado' || p.estado === 'facturado'],
  cancelado:  ['Cancelados',  p => p.estado === 'cancelado'],
  todos:      ['Todos',       () => true]
};

/* La lista trae los pedidos más recientes. Si hay más viejos y se elige un cliente, se
   piden todos los suyos: el historial y los totales tienen que estar completos. */
function useHistorial(clienteId){
  const recientes = L('pedidos');
  const pedir = MODO_SERVIDOR && !!clienteId && hayMasPedidos();
  const [h, setH] = useState({ clienteId: '', docs: null, error: false });
  useEffect(() => {
    if(!pedir) return;
    let vivo = true;
    historialCliente(clienteId).then(docs => { if(vivo) setH({ clienteId, docs, error: false }); }, () => { if(vivo) setH({ clienteId, docs: null, error: true }); });
    return () => { vivo = false; };
  }, [clienteId, pedir, recientes]);
  const mio = pedir && h.clienteId === clienteId;
  return { pedidos: mio && h.docs ? h.docs : recientes, cargando: pedir && !mio, parcial: MODO_SERVIDOR && hayMasPedidos() && !(mio && h.docs) };
}

/* Cuánto suman los pedidos, por moneda: pesos y dólares nunca se mezclan. */
function porMoneda(list){
  const m = new Map();
  for(const p of list){
    const k = p.moneda || 'COP', t = m.get(k) || { moneda: k, n: 0, subtotal: 0, impuestos: 0, total: 0 };
    t.n++; t.subtotal += N(p.subtotal); t.impuestos += N(p.impuestos); t.total += N(p.total); m.set(k, t);
  }
  return [...m.values()].sort((a, b) => a.moneda.localeCompare(b.moneda));
}

function Filtros(){
  const poner = d => { Object.assign(S, d); bump(); };
  const clientes = L('clientes').filter(x => !S.pedTipo || esInternacional(x) === (S.pedTipo === 'int')).sort((a, b) => a.nombre.localeCompare(b.nombre));
  const tipo = t => { const x = cli(S.pedCli); poner({ pedTipo: t, ...(x && t && esInternacional(x) !== (t === 'int') ? { pedCli: '' } : {}) }); };
  return (
    <div className="bar filtros" role="group" aria-label="Filtros de pedidos">
      <div className="seg">{[['', 'Todos'], ['nac', 'Nacional'], ['int', 'Internacional']].map(([k, t]) => <button key={k} className={S.pedTipo === k ? 'on' : ''} aria-pressed={S.pedTipo === k} onClick={() => tipo(k)}>{t}</button>)}</div>
      {/* Al elegir un cliente se muestra todo su historial, no solo lo que está en curso */}
      <select aria-label="Distribuidor o sede" value={S.pedCli} onChange={e => poner({ pedCli: e.target.value, ...(e.target.value ? { pedFiltro: 'todos' } : {}) })}>
        <option value="">Todos los distribuidores y sedes</option>{clientes.map(x => <option key={x.id} value={x.id}>{x.nombre}</option>)}</select>
      <select aria-label="Bodega" value={S.pedBod} onChange={e => poner({ pedBod: e.target.value })}>
        <option value="">Todas las bodegas</option>{bodegas().map(b => <option key={b.id} value={b.id}>{b.nombre}</option>)}</select>
      {(S.pedTipo || S.pedCli || S.pedBod) && <button className="btn sm" onClick={() => poner({ pedTipo: '', pedCli: '', pedBod: '' })}>Quitar filtros</button>}
    </div>
  );
}

export default function Pedidos({ c }){
  const esDist = c.rol === 'distribuidor';
  const { pedidos, cargando, parcial } = useHistorial(esDist ? '' : S.pedCli);
  let P = pedidos.filter(p => inR(p.fechas?.recibido));
  if(esDist) P = P.filter(p => p.clienteId === c.clienteId);
  else P = P.filter(p => (!S.pedCli || p.clienteId === S.pedCli) && (!S.pedBod || p.bodega === S.pedBod)
    && (!S.pedTipo || esInternacional(cli(p.clienteId), p.moneda) === (S.pedTipo === 'int')));

  const f = FILTROS[S.pedFiltro] ? S.pedFiltro : 'activos';
  const list = P.filter(FILTROS[f][1]).sort((a, b) => (b.fechas?.recibido || 0) - (a.fechas?.recibido || 0));
  // Un cancelado no generó nada: solo suma cuando se están mirando los cancelados
  const cancelados = list.filter(p => p.estado === 'cancelado').length;
  const totales = porMoneda(f === 'cancelado' ? list : list.filter(p => p.estado !== 'cancelado'));
  const nuevo = (txt) => <button className="btn pk" onClick={() => go('nuevo')}>{txt}</button>;

  return (<>
    <Head t={esDist ? 'Mis pedidos' : 'Pedidos'} sub={c.rol === 'admin' ? 'Cada pedido llega directo a la bodega asignada al cliente.' : ''} right={esDist || c.rol === 'admin' ? nuevo('Nuevo pedido') : null} />
    {!esDist && <Filtros />}
    <DateBar label="Fecha del pedido" />
    <div className="tabs" role="tablist">
      {Object.entries(FILTROS).map(([k, [t, fn]]) => (
        <button key={k} role="tab" aria-selected={k === f} className={k === f ? 'on' : ''} onClick={() => { S.pedFiltro = k; bump(); }}>
          {t} <span className="sub">{P.filter(fn).length}</span>
        </button>
      ))}
    </div>
    {cargando ? <p className="sub">Cargando todo el historial…</p> : totales.map(t => (
      <div key={t.moneda} className="kv totales">
        <div><span>{f === 'cancelado' ? 'Pedidos cancelados' : 'Pedidos'}{totales.length > 1 ? ` en ${t.moneda}` : ''}</span><b>{t.n}</b></div>
        <div><span>Subtotal sin IVA</span><b>{money(t.subtotal, t.moneda)}</b></div>
        <div><span>IVA</span><b>{money(t.impuestos, t.moneda)}</b></div>
        <div><span>{f === 'cancelado' ? 'Total cancelado' : 'Total generado'}</span><b className="gr">{money(t.total, t.moneda)}</b></div>
      </div>))}
    {f !== 'cancelado' && cancelados > 0 && <p className="sub">{cancelados === 1 ? 'Hay 1 pedido cancelado que no suma' : `Hay ${cancelados} pedidos cancelados que no suman`} en el total.</p>}
    {parcial && !cargando && <div className="note bk">Aquí están solo los pedidos más recientes, así que los totales no incluyen los más viejos.{esDist ? '' : ' Elige un distribuidor para ver todo su historial.'}</div>}
    {list.length ? <PedidosTable list={list} c={c} /> : <Empty btn={esDist ? nuevo('Hacer un pedido') : null}>No hay pedidos con estos filtros.</Empty>}
  </>);
}
