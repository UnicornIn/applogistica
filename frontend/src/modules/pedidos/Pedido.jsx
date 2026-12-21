/* Detalle del pedido (§3.5e): líneas con precio e IVA congelados, los tres totales juntos,
   lotes despachados, avisos al cliente y las acciones que permite su estado. */
import { useEffect, useState } from 'react';
import { cli, bodName } from '../../lib/data.js';
import { EST, PAGO, porFacturar } from '../../lib/constants.js';
import { N, money, fdt } from '../../lib/format.js';
import { run, openFactura, volver as regresar } from '../../lib/ui.js';
import { Head, Table, Empty, Pipe, EstChip, Uname } from '../../components/ui.jsx';
import { MODO_SERVIDOR } from '../../services/api.js';
import * as pedidos from '../../services/pedidos.js';
import * as facturas from '../../services/facturas.js';

const MOVER = ['admin', 'bodega'];
const CORREO = { pendiente: 'Por enviar', enviando: 'Enviando', enviado: 'Enviado', fallido: 'No se pudo enviar', rebotado: 'Rebotó' };
/* Bodega sabe cuándo salió el pedido, no cuándo llegó: la entrega la confirma quien la ve. */
const ENTREGA = { admin: 'Marcar como entregado', distribuidor: 'Recibí mi pedido' };

function Despachar({ p, listo }){
  const [cants, setCants] = useState(() => Object.fromEntries(p.items.map(i => [i.sku, i.cant])));
  const [nota, setNota] = useState('');
  const parcial = p.items.some(i => N(cants[i.sku]) < i.cant);
  const enviar = async () => {
    const lineas = p.items.map(i => ({ sku: i.sku, cant: Math.max(0, Math.floor(N(cants[i.sku]))) }));
    if(await run(() => pedidos.despachar(p.id, lineas, nota), parcial ? 'Despacho parcial registrado. Se avisó al cliente.' : 'Pedido despachado.')) listo();
  };
  return (<div className="card" style={{ marginTop: 18 }}>
    <h3 style={{ marginTop: 0 }}>Despachar</h3>
    <p className="help">Los lotes salen del más antiguo al más nuevo. Si algo no sale completo, baja la cantidad: la diferencia vuelve a quedar disponible y el pedido se cierra con lo que salió.</p>
    <Table heads={['Producto', ['Pedido', 'r'], ['Sale', 'r']]}
      rows={p.items.map(i => <tr key={i.sku}><td>{i.nombreSnapshot || i.sku}<div className="sub">{i.sku}</div></td><td className="r">{i.cant}</td>
        <td className="r"><input type="number" min="0" max={i.cant} step="1" style={{ width: 90 }} value={cants[i.sku]} onChange={e => setCants({ ...cants, [i.sku]: e.target.value })} aria-label={'Sale ' + i.sku} /></td></tr>)} />
    <label htmlFor="dp-n">Nota del despacho {parcial ? '(qué faltó y por qué)' : '(opcional)'}</label>
    <input id="dp-n" value={nota} onChange={e => setNota(e.target.value)} />
    <div className="btns"><button className="btn pk" onClick={enviar}>{parcial ? 'Despachar parcial' : 'Despachar todo'}</button></div>
  </div>);
}

const FACTURA = ['admin', 'facturacion'];

/* Genera la factura con lo que salió de bodega y abre la factura para imprimirla o emitirla. */
function Facturar({ p }){
  const [obs, setObs] = useState('');
  const enviar = async () => { let f; if(await run(async () => { f = await facturas.crear(p.id, obs.trim()); }, 'Factura generada.')) openFactura(f.id); };
  return (<div className="card" style={{ marginTop: 18 }}>
    <h3 style={{ marginTop: 0 }}>Facturar</h3>
    <p className="help">Se factura lo que salió de bodega, con los precios e IVA del pedido y los datos fiscales que tenga hoy el cliente. El número es el consecutivo interno; el de Siigo se anota después en la factura.</p>
    <div className="grid2" style={{ alignItems: 'end' }}>
      <div><label htmlFor="fc-o">Observaciones (opcional)</label><input id="fc-o" value={obs} onChange={e => setObs(e.target.value)} /></div>
      <div className="btns"><button className="btn pk" onClick={enviar}>Generar factura</button></div>
    </div>
  </div>);
}

function Cancelar({ p, listo }){
  const [motivo, setMotivo] = useState('');
  const enviar = async () => { if(await run(() => pedidos.cancelar(p.id, motivo.trim()), 'Pedido cancelado. El stock apartado quedó libre.')) listo(); };
  return (<div className="grid2" style={{ alignItems: 'end', marginTop: 18 }}>
    <div><label htmlFor="cn-m">Motivo de la cancelación</label><input id="cn-m" value={motivo} onChange={e => setMotivo(e.target.value)} minLength={3} /></div>
    <div className="btns"><button className="btn" disabled={motivo.trim().length < 3} onClick={enviar}>Cancelar pedido</button></div>
  </div>);
}

export default function Pedido({ c, param }){
  const [p, setP] = useState(null);
  const [error, setError] = useState(null);
  const [vuelta, setVuelta] = useState(0);
  useEffect(() => {
    if(!MODO_SERVIDOR || !param) return;
    let vivo = true;
    pedidos.obtener(param).then(d => { if(vivo){ setP(d); setError(null); } }, e => { if(vivo) setError(e.message); });
    return () => { vivo = false; };
  }, [param, vuelta]);

  const volver = <button className="btn" onClick={() => regresar('pedidos')}>Volver</button>;
  if(!MODO_SERVIDOR) return <><Head t="Pedido" right={volver} /><div className="note bk">El detalle de pedidos necesita el servidor.</div></>;
  if(error) return <><Head t="Pedido" right={volver} /><div className="note bk">{error}</div></>;
  if(!p || p.id !== param) return <><Head t="Pedido" right={volver} /><p className="sub">Cargando…</p></>;

  const listo = () => setVuelta(v => v + 1);
  const m = p.moneda, mueve = MOVER.includes(c.rol), solicitada = p.cantidadSolicitada || {};
  const fecha = k => p.fechas?.[k] ? fdt(Date.parse(p.fechas[k])) : null;
  const kv = [
    ['Cliente', cli(p.clienteId)?.nombre || p.clienteNombre || p.clienteId], ['Bodega', bodName(p.bodegaId)],
    ['Recibido', fecha('recibido')], ['En preparación', fecha('preparacion')], ['Despachado', fecha('despachado')],
    ['Entregado', fecha('entregado')], ['Cancelado', fecha('cancelado')],
    ['Facturación', PAGO[p.estadoPago] || p.estadoPago],
    ['Factura', p.facturaId && <a key="f" href="#" onClick={ev => { ev.preventDefault(); openFactura(p.facturaId); }}>{p.facturaId}</a>], ['Dirección de entrega', p.direccionEntrega],
    ['Nota', p.nota], ['Nota del despacho', p.notaDespacho], ['Motivo de cancelación', p.motivoCancelacion],
  ].filter(([, v]) => v);

  return (<>
    <Head t={p.id} sub={`${cli(p.clienteId)?.nombre || p.clienteNombre || ''} · ${EST[p.estado] || p.estado}`} right={volver} />
    <Pipe estado={p.estado} big /> <EstChip e={p.estado} />
    <div className="kv" style={{ marginTop: 18 }}>
      {kv.map(([a, b]) => <div key={a}><span>{a}</span><b>{b}</b></div>)}
      <div><span>Creado por</span><b>{p.creadoPorNombre || <Uname id={p.creadoPor} />}</b></div>
    </div>
    <h3>Productos</h3>
    <Table heads={['Producto', ['Cantidad', 'r'], [`Precio sin IVA (${m})`, 'r'], ['IVA', 'r'], ['Subtotal', 'r']]}
      rows={p.items.map(i => <tr key={i.sku}><td>{i.nombreSnapshot || i.sku}<div className="sub">{i.sku}</div></td>
        <td className="r">{i.cant}{solicitada[i.sku] != null && <div className="sub">de {solicitada[i.sku]} pedidas</div>}</td>
        <td className="r">{money(i.precio, m)}</td><td className="r">{N(i.ivaPct)}%</td><td className="r">{money(i.subtotalLinea, m)}</td></tr>)}
      foot={<tfoot>
        <tr><td colSpan={4} className="r">Subtotal</td><td className="r">{money(p.subtotal, m)}</td></tr>
        <tr><td colSpan={4} className="r">IVA</td><td className="r">{money(p.impuestos, m)}</td></tr>
        <tr><td colSpan={4} className="r"><b>Total</b></td><td className="r"><b>{money(p.total, m)}</b></td></tr>
      </tfoot>} />
    {Object.keys(solicitada).length > 0 && <div className="note">Despacho parcial: el pedido se cerró con lo que salió y eso es lo que se factura. La diferencia no queda pendiente.</div>}
    {p.despacho?.length > 0 && <><h3>Lotes despachados</h3>
      <Table heads={['Producto', 'Lote', ['Cantidad', 'r']]} rows={p.despacho.map((d, k) => <tr key={k}><td>{p.items.find(i => i.sku === d.sku)?.nombreSnapshot || d.sku}<div className="sub">{d.sku}</div></td><td>{d.lote}</td><td className="r">{d.cant}</td></tr>)} /></>}
    {p.correos?.length > 0 && <><h3>Correos</h3>
      <Table heads={['Aviso', 'Para', 'Estado', 'Fecha']} rows={p.correos.map((x, k) => <tr key={k}><td>{x.asunto}</td><td>{x.destinatario}</td><td>{CORREO[x.estado] || x.estado}</td><td>{fdt(Date.parse(x.creadoEn))}</td></tr>)} /></>}

    {mueve && p.estado === 'recibido' && <div className="btns" style={{ justifyContent: 'flex-start' }}>
      <button className="btn" onClick={async () => { if(await run(() => pedidos.preparar(p.id), 'Pedido en preparación.')) listo(); }}>Empezar a preparar</button></div>}
    {mueve && ['recibido', 'preparacion'].includes(p.estado) && <Despachar key={p.version} p={p} listo={listo} />}
    {ENTREGA[c.rol] && p.estado === 'despachado' && <div className="btns" style={{ justifyContent: 'flex-start' }}>
      <button className="btn pk" onClick={async () => { if(await run(() => pedidos.entregar(p.id), 'Pedido entregado.')) listo(); }}>{ENTREGA[c.rol]}</button></div>}
    {FACTURA.includes(c.rol) && porFacturar(p) && <Facturar p={p} />}
    {c.rol === 'admin' && ['recibido', 'preparacion'].includes(p.estado) && <Cancelar p={p} listo={listo} />}
    {!p.items.length && <Empty>Sin productos.</Empty>}
  </>);
}
