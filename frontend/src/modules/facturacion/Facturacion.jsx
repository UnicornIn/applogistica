import { useEffect, useState } from 'react';
import { S, bump } from '../../lib/store.js';
import { L, cfg, cli, bodName } from '../../lib/data.js';
import { inR, rango } from '../../lib/rango.js';
import { N, money, fd, fdt } from '../../lib/format.js';
import { openPedido, openFactura, run } from '../../lib/ui.js';
import { MODO_SERVIDOR } from '../../services/api.js';
import * as facturas from '../../services/facturas.js';
import { Head, Table, Empty } from '../../components/ui.jsx';
import DateBar from '../../components/DateBar.jsx';
import { openDev } from '../devoluciones/DevolucionDetalle.jsx';
import { veDevoluciones } from '../../lib/access.js';
import { porFacturar, facturado } from '../../lib/constants.js';

const Fila = ({ onOpen, children }) => (
  <tr className="click" tabIndex={0} onClick={onOpen} onKeyDown={e => { if(e.key === 'Enter' || e.key === ' '){ e.preventDefault(); onOpen(); } }}>{children}</tr>
);

function NotasCredito({ D }){
  const cola = D.filter(d => d.estado === 'recibida').sort((a, b) => (a.fechas?.recibida || 0) - (b.fechas?.recibida || 0));
  const hist = D.filter(d => d.estado === 'cerrada' && inR(d.fechas?.cerrada)).sort((a, b) => (b.fechas?.cerrada || 0) - (a.fechas?.cerrada || 0));
  return (<>
    {cola.length ? <Table heads={['Devolución', 'Cliente', 'Pedido', 'Recibida', ['Valor', 'r']]}
      rows={cola.map(d => <Fila key={d.id} onOpen={() => openDev(d.id)}><td><b>{d.id}</b></td><td>{cli(d.clienteId)?.nombre || '—'}</td><td>{d.pedidoId}</td><td className="nowrap">{fdt(d.fechas?.recibida)}</td><td className="r">{money(d.valor)}</td></Fila>)} />
      : <Empty>No hay notas crédito pendientes.</Empty>}
    <h3>Notas crédito emitidas</h3>
    <DateBar label="Fecha" />
    {hist.length ? <Table heads={['Nota crédito', 'Devolución', 'Cliente', 'Fecha', ['Valor', 'r']]}
      rows={hist.map(d => <Fila key={d.id} onOpen={() => openDev(d.id)}><td><b>{d.notaCredito?.numero || '—'}</b></td><td>{d.id}</td><td>{cli(d.clienteId)?.nombre || '—'}</td><td>{fd(d.notaCredito?.fecha)}</td><td className="r">{money(d.valor)}</td></Fila>)} />
      : <Empty>No hay notas crédito en estas fechas.</Empty>}
  </>);
}

const SIIGO = f => f.estado === 'anulada' ? 'Anulada' : f.siigo?.estado === 'emitida' ? `Siigo ${f.siigo.numero}` : 'Por emitir en Siigo';

/* Con servidor: se factura desde aquí mismo y el histórico sale de /facturas. */
function FacturasServidor({ P }){
  const [F, setF] = useState(null);
  const [vuelta, setVuelta] = useState(0);
  const [desde, hasta] = rango();
  useEffect(() => {
    let vivo = true;
    facturas.listar({ desde, hasta }).then(d => { if(vivo) setF(d); }, () => { if(vivo) setF([]); });
    return () => { vivo = false; };
  }, [vuelta, P.length, desde, hasta]);
  const facturar = async p => { let f; if(await run(async () => { f = await facturas.crear(p.id); }, `Factura generada para ${p.id}.`)){ setVuelta(v => v + 1); openFactura(f.id); } };
  const cola = P.filter(porFacturar).sort((a, b) => (a.fechas?.despachado || 0) - (b.fechas?.despachado || 0));
  const hist = (F || []).filter(f => inR(Date.parse(f.fecha)));
  const vig = hist.filter(f => f.estado === 'vigente'), tot = vig.reduce((s, f) => s + N(f.total), 0);
  const porEmitir = vig.filter(f => f.siigo?.estado !== 'emitida').length;
  return (<>
    {cola.length ? <Table heads={['Pedido', 'Cliente', 'Despachado', ['Total', 'r'], '']}
      rows={cola.map(p => <Fila key={p.id} onOpen={() => openPedido(p.id)}><td><b>{p.id}</b></td><td>{cli(p.clienteId)?.nombre || p.clienteNombre || '—'}</td><td className="nowrap">{fdt(p.fechas?.despachado)}</td><td className="r">{money(p.total, p.moneda)}</td>
        <td className="r"><button className="btn sm pk" onClick={ev => { ev.stopPropagation(); facturar(p); }}>Facturar</button></td></Fila>)} />
      : <Empty>No hay pedidos por facturar.</Empty>}
    <h3>Facturas</h3>
    <DateBar label="Fecha de factura" />
    {F === null ? <p className="sub">Cargando…</p> : hist.length ? <>
      <p className="sub">{vig.length} vigentes por {money(tot)}{porEmitir ? ` · ${porEmitir} por emitir en Siigo` : ''}</p>
      <Table heads={['Factura', 'Pedido', 'Cliente', 'Fecha', 'Vence', ['Total', 'r'], 'Siigo']}
        rows={hist.map(f => <Fila key={f.id} onOpen={() => openFactura(f.id)}><td><b>{f.id}</b></td><td>{f.pedidoId}</td><td>{f.cliente?.nombre || '—'}</td><td className="nowrap">{fd(Date.parse(f.fecha))}</td><td className="nowrap">{fd(Date.parse(f.fechaVencimiento))}</td>
          <td className="r">{f.estado === 'anulada' ? <s>{money(f.total, f.moneda)}</s> : money(f.total, f.moneda)}</td><td><span className={'chip' + (f.estado === 'anulada' ? '' : f.siigo?.estado === 'emitida' ? ' pk' : ' bk')}>{SIIGO(f)}</span></td></Fila>)} /></>
      : <Empty>No hay facturas en estas fechas.</Empty>}
  </>);
}

function Facturas({ P }){
  if(MODO_SERVIDOR) return <FacturasServidor P={P} />;
  const cola = P.filter(porFacturar).sort((a, b) => (a.fechas?.despachado || 0) - (b.fechas?.despachado || 0));
  const hist = P.filter(p => facturado(p) && inR(p.factura?.fecha || p.fechas?.facturado)).sort((a, b) => (b.fechas?.facturado || 0) - (a.fechas?.facturado || 0));
  const tot = hist.reduce((s, p) => s + N(p.total), 0);
  return (<>
    {cola.length ? <Table heads={['Pedido', 'Cliente', 'NIT', 'Despachado', ['Total', 'r'], 'Bodega']}
      rows={cola.map(p => <Fila key={p.id} onOpen={() => openPedido(p.id)}><td><b>{p.id}</b></td><td>{cli(p.clienteId)?.nombre || '—'}</td><td>{cli(p.clienteId)?.nit || '—'}</td><td className="nowrap">{fdt(p.fechas?.despachado)}</td><td className="r">{money(p.total)}</td><td>{bodName(p.bodega)}</td></Fila>)} />
      : <Empty>No hay pedidos por facturar.</Empty>}
    <h3>Facturados</h3>
    <DateBar label="Fecha de factura" />
    {hist.length ? <>
      <p className="sub">{hist.length} facturas por {money(tot)}</p>
      <Table heads={['Factura', 'Pedido', 'Cliente', 'Fecha', ['Total', 'r']]}
        rows={hist.map(p => <Fila key={p.id} onOpen={() => openPedido(p.id)}><td><b>{p.factura?.numero || '—'}</b></td><td>{p.id}</td><td>{cli(p.clienteId)?.nombre || '—'}</td><td>{fd(p.factura?.fecha)}</td><td className="r">{money(p.total)}</td></Fila>)} /></>
      : <Empty>No hay facturas en estas fechas.</Empty>}
  </>);
}

export default function Facturacion(){
  const P = L('pedidos'), D = L('devoluciones'), conNC = veDevoluciones(), t = conNC ? S.facTab : 'pedidos', mail = cfg().correoFacturacion;
  const nP = P.filter(porFacturar).length, nD = D.filter(d => d.estado === 'recibida').length;
  const tab = (k, txt, n) => <button role="tab" className={t === k ? 'on' : ''} aria-selected={t === k} onClick={() => { S.facTab = k; bump(); }}>{txt} <span className="sub">{n}</span></button>;
  return (<>
    <Head t="Por facturar" sub={`Pedidos despachados que esperan factura${conNC ? ' y devoluciones recibidas que esperan nota crédito en Siigo' : ''}.${mail ? ` Los avisos por correo van a ${mail}.` : ''}`} />
    {conNC && <div className="tabs" role="tablist">{tab('pedidos', 'Facturas', nP)}{tab('nc', 'Notas crédito', nD)}</div>}
    {t === 'nc' ? <NotasCredito D={D} /> : <Facturas P={P} />}
  </>);
}
