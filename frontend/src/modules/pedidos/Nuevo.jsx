/* Carrito (§3.5e). La pantalla arma las cantidades; el precio, el IVA y los totales los
   calcula el servidor con /precios/cotizar, y al enviar se vuelven a resolver. Si un precio
   cambió entre la vista y el envío, el servidor lo dice y aquí se muestra antes de crear. */
import { useEffect, useState } from 'react';
import { S, bump } from '../../lib/store.js';
import { L, cli, activos, bodName } from '../../lib/data.js';
import { N, money } from '../../lib/format.js';
import { go, errMsg, toast, openPedido } from '../../lib/ui.js';
import { Head, Table, Empty } from '../../components/ui.jsx';
import { MODO_SERVIDOR, nuevaClave } from '../../services/api.js';
import { cotizar } from '../../services/precios.js';
import * as pedidos from '../../services/pedidos.js';
import { refrescarInventario } from '../../services/dbServidor.js';

const lineasDe = cart => Object.entries(cart).filter(([, n]) => n > 0).map(([sku, cant]) => ({ sku, cant }));

function useCotizacion(clienteId, cart){
  const [res, setRes] = useState({ clave: '', cot: null, error: null });
  const clave = clienteId + '|' + JSON.stringify(lineasDe(cart));
  useEffect(() => {
    const items = lineasDe(cart);
    if(!clienteId || !items.length) return;
    let vivo = true;
    const t = setTimeout(() => {
      cotizar(clienteId, items).then(
        cot => { if(vivo) setRes({ clave, cot, error: null }); },
        e => { if(vivo) setRes({ clave, cot: null, error: errMsg(e) }); });
    }, 350);
    return () => { vivo = false; clearTimeout(t); };
  }, [clave]); // eslint-disable-line react-hooks/exhaustive-deps
  const vacio = !clienteId || !lineasDe(cart).length;
  return { cot: vacio ? null : res.cot, error: vacio ? null : res.error, alDia: vacio || res.clave === clave };
}

export default function Nuevo({ c }){
  const [claveIdem, setClaveIdem] = useState(() => nuevaClave());
  const [enviando, setEnviando] = useState(false);
  const clienteId = c.clienteId || S.cartCliente || '';
  const cliente = cli(clienteId);
  const cart = S.cart || {};
  const { cot, error, alDia } = useCotizacion(clienteId, cart);

  if(!MODO_SERVIDOR) return <><Head t="Nuevo pedido" /><div className="note bk">Hacer pedidos necesita el servidor.</div></>;

  const setCant = (sku, v) => { S.cart = { ...cart, [sku]: Math.max(0, Math.floor(N(v))) }; bump(); };
  const multiplos = Object.fromEntries(Object.entries(cliente?.multiplos || {}).map(([k, v]) => [k.trim().toLowerCase(), N(v)]));
  const multiplo = p => multiplos[(p.linea || '').trim().toLowerCase()] || 1;
  const malos = activos().filter(p => (cart[p.id] || 0) % multiplo(p));
  const disp = sku => N(L('disponible').find(d => d.bodega === cliente?.bodegaId && d.clase === 'pt' && d.item === sku)?.disponible);
  // Si no llegó ningún dato no se sabe cuánto hay: no se dice "Agotado" ni se bloquea; el servidor valida al confirmar
  const hayDatos = L('disponible').length > 0;
  const sinStock = !hayDatos ? [] : activos().filter(p => (cart[p.id] || 0) > disp(p.id));
  const minimo = N(cliente?.pedidoMinimo);
  const conIva = !!cliente?.minimoIncluyeIva;
  const falta = cot && minimo ? Math.max(0, minimo - N(conIva ? cot.total : cot.subtotal)) : 0;

  const enviar = async () => {
    if(!cot || enviando) return;
    setEnviando(true);
    try{
      const items = cot.items.map(i => ({ sku: i.sku, cant: i.cant, precio: String(i.precio) }));
      const p = await pedidos.crear({ clienteId, items, nota: S.cartNota || null }, claveIdem);
      S.cart = {}; S.cartNota = ''; setClaveIdem(nuevaClave());
      toast(`Pedido ${p.id} creado.`);
      go('pedidos'); openPedido(p.id);
    }catch(e){
      toast(errMsg(e), true);
      // Otro pedido se llevó el stock: se trae lo que queda para que se vea cuánto se puede pedir
      if(e.code === 'stock_insuficiente') refrescarInventario().catch(() => {});
      // Precio cambiado: se recotiza para que la pantalla muestre el vigente antes de confirmar
      if(e.code === 'precio_desactualizado'){ S.cart = { ...cart }; bump(); }
    }finally{ setEnviando(false); }
  };

  const clientes = L('clientes').filter(x => x.activo !== false).sort((a, b) => a.nombre.localeCompare(b.nombre));
  return (<>
    <Head t="Nuevo pedido" sub={cliente ? `${cliente.nombre} · despacha ${bodName(cliente.bodegaId)} · precios en ${cliente.moneda || 'COP'} sin IVA` : 'Elige el cliente'} />
    {!c.clienteId && <div style={{ maxWidth: 420, marginBottom: 14 }}>
      <label htmlFor="nv-c">Cliente</label>
      <select id="nv-c" value={clienteId} onChange={e => { S.cartCliente = e.target.value; S.cart = {}; bump(); }}>
        <option value="">Elige un cliente</option>{clientes.map(x => <option key={x.id} value={x.id}>{x.nombre}</option>)}
      </select></div>}
    {!cliente ? <Empty>{c.clienteId ? 'Tu usuario no está asociado a un cliente activo. Escríbenos para revisarlo.' : 'Elige el cliente para ver su catálogo y sus precios.'}</Empty> : <>
      <Table heads={['Producto', ['Disponible', 'r'], ['Cantidad', 'r'], ['Precio', 'r'], ['Subtotal', 'r']]}
        rows={activos().map(p => {
          const ln = cot?.items.find(i => i.sku === p.id), d = disp(p.id), mal = malos.includes(p) || sinStock.includes(p);
          return <tr key={p.id}><td>{p.nombre}<div className="sub">{[p.presentacion, multiplo(p) > 1 && `de ${multiplo(p)} en ${multiplo(p)}`].filter(Boolean).join(' · ')}</div></td>
            <td className="r">{d > 0 ? d : <span className="sub">{hayDatos ? 'Agotado' : '—'}</span>}</td>
            <td className="r"><input type="number" min="0" step={multiplo(p)} style={{ width: 90 }} className={mal ? 'mal' : ''} aria-invalid={mal} value={cart[p.id] || ''} onChange={e => setCant(p.id, e.target.value)} aria-label={'Cantidad ' + p.nombre} /></td>
            <td className="r">{ln ? money(ln.precio, cot.moneda) : ''}</td><td className="r">{ln ? money(ln.subtotalLinea, cot.moneda) : ''}</td></tr>;
        })} />
      {error && <div className="note bk">{error}</div>}
      {cot && <div className="kv" style={{ marginTop: 14, maxWidth: 420, marginLeft: 'auto' }}>
        <div><span>Subtotal sin IVA</span><b>{money(cot.subtotal, cot.moneda)}</b></div>
        <div><span>IVA</span><b>{money(cot.impuestos, cot.moneda)}</b></div>
        <div><span>Total</span><b>{money(cot.total, cot.moneda)}</b></div>
      </div>}
      {malos.length > 0 && <div className="note bk">{malos.map(p => `${p.nombre} va de ${multiplo(p)} en ${multiplo(p)}`).join(' · ')}.</div>}
      {sinStock.length > 0 && <div className="note bk">{sinStock.map(p => disp(p.id) > 0 ? `De ${p.nombre} solo hay ${disp(p.id)}` : `${p.nombre} está agotado`).join(' · ')}. Ajusta la cantidad para poder pedir.</div>}
      {!hayDatos && <div className="note">No pudimos consultar lo disponible. Puedes hacer el pedido: al confirmarlo se revisa si alcanza.</div>}
      {falta > 0 && <div className="note">El pedido mínimo es {money(minimo, cot.moneda)} {conIva ? 'con IVA' : 'sin IVA'}: faltan {money(falta, cot.moneda)}.</div>}
      <label htmlFor="nv-n">Nota para bodega (dirección)</label>
      <textarea id="nv-n" rows={2} placeholder={cliente.direccion ? `Si no escribes nada se entrega en ${cliente.direccion}` : 'Dirección de entrega e indicaciones para bodega'} value={S.cartNota || ''} onChange={e => { S.cartNota = e.target.value; bump(); }} />
      <div className="btns">
        <button className="btn" onClick={() => go('pedidos')}>Volver</button>
        <button className="btn pk" disabled={!cot || !alDia || enviando || falta > 0 || malos.length > 0 || sinStock.length > 0} onClick={enviar}>{enviando ? 'Enviando…' : cot ? `Hacer pedido por ${money(cot.total, cot.moneda)}` : 'Hacer pedido'}</button>
      </div>
      <p className="help">El stock se aparta al confirmar. Los precios y el IVA los calcula el sistema con tus condiciones vigentes.</p>
    </>}
  </>);
}
