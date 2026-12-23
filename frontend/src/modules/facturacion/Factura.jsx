/* Factura de venta: emisor, comprador con sus datos fiscales congelados, líneas, IVA y
   totales. Se descarga en PDF (facturaPdf.js) o se imprime tal cual.
   Hasta que exista la conexión con Siigo, facturación la emite allá a mano y registra
   aquí el número que le dio la DIAN. */
import { useEffect, useState } from 'react';
import { N, money, fd, fdt } from '../../lib/format.js';
import { run, openPedido, volver as regresar } from '../../lib/ui.js';
import { Head, Table } from '../../components/ui.jsx';
import { MODO_SERVIDOR } from '../../services/api.js';
import * as facturas from '../../services/facturas.js';
import { descargarFactura, documentoCliente } from './facturaPdf.js';

const EMITE = ['admin', 'facturacion'];
const FORMA = { contado: 'Contado', credito: 'Crédito' };
const ts = iso => (iso ? Date.parse(iso) : null);

function Siigo({ f, listo }){
  const [numero, setNumero] = useState('');
  const [cufe, setCufe] = useState('');
  const enviar = async () => { if(await run(() => facturas.registrarSiigo(f.id, numero.trim(), cufe.trim()), 'Número de Siigo registrado.')) listo(); };
  return (<div className="card no-print" style={{ marginTop: 18 }}>
    <h3 style={{ marginTop: 0 }}>Emitir en Siigo</h3>
    <p className="help">Mientras se conecta Siigo, crea esta factura allá con los mismos datos y anota aquí el número que te dio. Queda guardado quién y cuándo lo registró.</p>
    <div className="grid3" style={{ alignItems: 'end' }}>
      <div><label htmlFor="fs-n">Número en Siigo</label><input id="fs-n" value={numero} onChange={e => setNumero(e.target.value)} placeholder="Ej.: FE-1234" /></div>
      <div><label htmlFor="fs-c">CUFE (opcional)</label><input id="fs-c" value={cufe} onChange={e => setCufe(e.target.value)} /></div>
      <div className="btns"><button className="btn pk" disabled={!numero.trim()} onClick={enviar}>Registrar número</button></div>
    </div>
  </div>);
}

function Anular({ f, listo }){
  const [motivo, setMotivo] = useState('');
  const enviar = async () => { if(await run(() => facturas.anular(f.id, motivo.trim()), 'Factura anulada. El pedido volvió a Por facturar.')) listo(); };
  return (<div className="grid2 no-print" style={{ alignItems: 'end', marginTop: 18 }}>
    <div><label htmlFor="fa-m">Motivo de la anulación</label><input id="fa-m" value={motivo} onChange={e => setMotivo(e.target.value)} minLength={3} />
      {f.siigo?.estado === 'emitida' && <div className="help">Ya está emitida en Siigo: allá se anula con una nota crédito.</div>}</div>
    <div className="btns"><button className="btn" disabled={motivo.trim().length < 3} onClick={enviar}>Anular factura</button></div>
  </div>);
}

export default function Factura({ c, param }){
  const [f, setF] = useState(null);
  const [error, setError] = useState(null);
  const [vuelta, setVuelta] = useState(0);
  const [bajando, setBajando] = useState(false);
  useEffect(() => {
    if(!MODO_SERVIDOR || !param) return;
    let vivo = true;
    facturas.obtener(param).then(d => { if(vivo){ setF(d); setError(null); } }, e => { if(vivo) setError(e.message); });
    return () => { vivo = false; };
  }, [param, vuelta]);

  const volver = <button className="btn" onClick={() => regresar('facturacion')}>Volver</button>;
  if(!MODO_SERVIDOR) return <><Head t="Factura" right={volver} /><div className="note bk">Las facturas necesitan el servidor.</div></>;
  if(error) return <><Head t="Factura" right={volver} /><div className="note bk">{error}</div></>;
  if(!f || f.id !== param) return <><Head t="Factura" right={volver} /><p className="sub">Cargando…</p></>;

  const listo = () => setVuelta(v => v + 1);
  const m = f.moneda, cl = f.cliente || {}, em = f.emisor || {}, vigente = f.estado === 'vigente';
  const emite = EMITE.includes(c.rol);
  const doc = documentoCliente(cl);
  const descargar = async () => { setBajando(true); await run(() => descargarFactura(f)); setBajando(false); };
  const acciones = <>{volver}<button className="btn" onClick={() => window.print()}>Imprimir</button><button className="btn pk" disabled={bajando} onClick={descargar}>{bajando ? 'Preparando…' : 'Descargar PDF'}</button></>;

  return (<div className="factura">
    <Head t={`Factura ${f.id}`} sub={`${cl.nombre} · ${vigente ? (f.siigo?.estado === 'emitida' ? `Emitida en Siigo ${f.siigo.numero}` : 'Pendiente de emitir en Siigo') : 'Anulada'}`} right={acciones} />
    {!vigente && <div className="note bk">Anulada el {fdt(ts(f.anulacion?.en))} por {f.anulacion?.porNombre || '—'}: {f.anulacion?.motivo}</div>}

    <div className="card fac-hoja">
      <div className="fac-cab">
        <div>
          <b className="fac-emisor">{em.razonSocial || 'Rizos Felices'}</b>
          {em.nit && <div>NIT {em.nit}</div>}
          {(em.direccion || em.ciudad) && <div>{[em.direccion, em.ciudad].filter(Boolean).join(', ')}</div>}
          {(em.telefono || em.email) && <div className="sub">{[em.telefono, em.email].filter(Boolean).join(' · ')}</div>}
          {!em.razonSocial && emite && <div className="help no-print">Los datos de la empresa se configuran en Configuración.</div>}
        </div>
        <div className="fac-num">
          <span className="sub">Factura de venta</span>
          <b>{f.id}</b>
          {f.siigo?.numero && <div>Siigo: {f.siigo.numero}</div>}
          {f.siigo?.cufe && <div className="sub fac-cufe">CUFE {f.siigo.cufe}</div>}
        </div>
      </div>

      <div className="kv">
        <div><span>Cliente</span><b>{cl.razonSocial || cl.nombre}</b></div>
        <div><span>Documento</span><b>{doc || '—'}</b></div>
        <div><span>Dirección</span><b>{[cl.direccion, cl.ciudad].filter(Boolean).join(', ') || '—'}</b></div>
        <div><span>Correo de facturación</span><b>{cl.emailFacturacion || cl.email || '—'}</b></div>
        <div><span>Fecha</span><b>{fd(ts(f.fecha))}</b></div>
        <div><span>Vence</span><b>{fd(ts(f.fechaVencimiento))}</b></div>
        <div><span>Forma de pago</span><b>{FORMA[f.formaPago] || f.formaPago}{f.plazoDias ? ` a ${f.plazoDias} días` : ''}</b></div>
        <div><span>Pedido</span><b><a href="#" className="no-print-link" onClick={ev => { ev.preventDefault(); openPedido(f.pedidoId); }}>{f.pedidoId}</a></b></div>
      </div>

      <Table heads={['Código', 'Descripción', ['Cantidad', 'r'], [`Precio unitario (${m})`, 'r'], ['IVA', 'r'], ['Valor IVA', 'r'], ['Total', 'r']]}
        rows={f.items.map(i => <tr key={i.sku}><td className="nowrap">{i.codigo}</td><td>{i.descripcion}</td><td className="r">{i.cant}</td>
          <td className="r">{money(i.precio, m)}</td><td className="r">{N(i.ivaPct)}%</td><td className="r">{money(i.impuestoLinea, m)}</td><td className="r">{money(i.totalLinea, m)}</td></tr>)}
        foot={<tfoot>
          <tr><td colSpan={6} className="r">Subtotal</td><td className="r">{money(f.subtotal, m)}</td></tr>
          <tr><td colSpan={6} className="r">IVA</td><td className="r">{money(f.impuestos, m)}</td></tr>
          <tr><td colSpan={6} className="r"><b>Total a pagar</b></td><td className="r"><b>{money(f.total, m)}</b></td></tr>
        </tfoot>} />
      {f.observaciones && <p><span className="sub">Observaciones: </span>{f.observaciones}</p>}
      <p className="sub fac-pie">Generada el {fdt(ts(f.creadaEn))} por {f.creadoPorNombre || '—'}.{f.siigo?.estado !== 'emitida' && ' Documento interno: la factura electrónica válida ante la DIAN es la que emite Siigo.'}</p>
    </div>

    {emite && vigente && f.siigo?.estado !== 'emitida' && <Siigo f={f} listo={listo} />}
    {vigente && ['admin', 'facturacion'].includes(c.rol) && <Anular f={f} listo={listo} />}
  </div>);
}
