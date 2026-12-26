import { S, bump } from '../../lib/store.js';
import { L, cli, bod, bodName, activos } from '../../lib/data.js';
import { isRealAdmin, veDevoluciones } from '../../lib/access.js';
import { inR } from '../../lib/rango.js';
import { db } from '../../services/db.js';
import { N, money, fd } from '../../lib/format.js';
import { go, run } from '../../lib/ui.js';
import { Head, Table, Empty, Uname } from '../../components/ui.jsx';
import DateBar from '../../components/DateBar.jsx';
import PedidosTable from '../pedidos/PedidosTable.jsx';
import useHistorial from '../pedidos/useHistorial.js';
import { DEV_EST } from '../devoluciones/constants.js';
import { openDev } from '../devoluciones/DevolucionDetalle.jsx';
import { openClienteEditar } from './ClienteForm.jsx';
import Clientes from './Clientes.jsx';
import { SALIO } from '../../lib/constants.js';
import PreciosCliente from './PreciosCliente.jsx';
import { MODO_SERVIDOR } from '../../services/api.js';
import { openAccesoCliente, openUsuarioServidor } from '../usuarios/UsuarioServidor.jsx';

const TABS = { resumen: 'Resumen', precios: 'Precios', pedidos: 'Pedidos', devoluciones: 'Devoluciones' };

function Resumen({ x }){
  const P = L('pedidos').filter(p => p.clienteId === x.id && p.estado !== 'cancelado');
  const comprado = P.filter(p => SALIO.includes(p.estado)).reduce((s, p) => s + N(p.total), 0);
  const ult = [...P].sort((a, b) => (b.fechas?.recibido || 0) - (a.fechas?.recibido || 0))[0];
  const users = L('usuarios').filter(u => u.clienteId === x.id);
  const gestiona = MODO_SERVIDOR && S.isOwner;
  const kv = [['Bodega de despacho', bod(x.bodegaId) ? bodName(x.bodegaId) : 'Sin asignar'], ['NIT', x.nit], ['Dirección', x.direccion], ['Contacto', x.contacto], ['Teléfono', x.telefono], ['Correo', x.email], ['Descuento general', N(x.descuento) + '%'], ['Pedido mínimo', x.pedidoMinimo ? `${money(x.pedidoMinimo, x.moneda)} ${x.minimoIncluyeIva ? 'con IVA' : 'sin IVA'}` : 'Sin mínimo'], ['IVA', x.aplicaIva === false ? 'No paga IVA' : 'Paga IVA'], ['Moneda', x.moneda || 'COP'], ['Múltiplos', Object.entries(x.multiplos || {}).map(([l, n]) => `${l} de ${n} en ${n}`).join(' · ') || 'Libre']];
  return (<>
    <div className="stats">
      <div className="stat static"><b className="m">{money(comprado)}</b><span>Comprado (despachado)</span></div>
      <div className="stat static"><b>{P.length}</b><span>Pedidos</span></div>
      <div className="stat static"><b className="m">{ult ? fd(ult.fechas?.recibido) : '—'}</b><span>Último pedido</span></div>
    </div>
    <div className="kv" style={{ marginTop: 18 }}>{kv.map(([a, b]) => <div key={a}><span>{a}</span><b>{b || '—'}</b></div>)}</div>
    <h3>Acceso a la plataforma</h3>
    <p className="help">Las personas que entran a pedir por este cliente. Son las mismas que aparecen en Usuarios.</p>
    {users.length ? <><Table heads={['Persona', 'Estado', ...(gestiona ? [''] : [])]} rows={users.map(u => <tr key={u.id}><td><Uname id={u.id} /><div className="sub">{[u.email, u.etiqueta].filter(Boolean).join(' · ')}</div></td><td>{u.activo === false ? 'Inactivo' : 'Activo'}</td>{gestiona && <td className="r"><button className="btn sm" onClick={() => openUsuarioServidor(u.id)}>Editar o cambiar contraseña</button></td>}</tr>)} />
      {gestiona && <div className="btns"><button className="btn" onClick={() => openAccesoCliente(x)}>Agregar otra persona</button></div>}</>
      : <Empty btn={gestiona ? <button className="btn pk" onClick={() => openAccesoCliente(x)}>Dar acceso</button> : null}>{gestiona ? 'Nadie de este cliente puede entrar todavía.' : 'Nadie de este cliente puede entrar todavía. El superadmin le da el acceso.'}</Empty>}
  </>);
}

function Precios({ x }){
  const submit = async ev => {
    ev.preventDefault(); const f = ev.currentTarget.elements, precios = {};
    activos().forEach(p => { const v = f['p_' + p.id]?.value; if(v !== undefined && v !== '') precios[p.id] = N(v); });
    Object.entries(x.precios || {}).forEach(([k, v]) => { if(!activos().some(p => p.id === k)) precios[k] = v; });
    const { id, ...rest } = x;
    await run(() => db.doc('clientes/' + x.id).set({ ...rest, precios }), 'Precios guardados.');
  };
  return (<>
    <p className="sub">Precio especial por producto. Vacío usa el descuento general de {N(x.descuento)}% sobre el PVP.</p>
    <form onSubmit={submit}>
      <Table heads={['Producto', ['PVP web', 'r'], ['Con descuento general', 'r'], ['Precio especial', 'r']]}
        rows={activos().map(p => <tr key={p.id}><td>{p.nombre}</td><td className="r">{money(p.pvp)}</td>
          <td className="r">{money(Math.round(N(p.pvp) * (1 - N(x.descuento) / 100)))}</td>
          <td className="r"><input type="number" min="0" name={'p_' + p.id} defaultValue={x.precios?.[p.id] ?? ''} aria-label={'Precio especial ' + p.nombre} /></td></tr>)} />
      <div className="btns"><button className="btn pk" type="submit">Guardar precios</button></div>
    </form></>);
}

function PedidosDe({ x }){
  const { pedidos, cargando } = useHistorial(x.id);
  const P = pedidos.filter(p => p.clienteId === x.id && inR(p.fechas?.recibido)).sort((a, b) => (b.fechas?.recibido || 0) - (a.fechas?.recibido || 0));
  return <><DateBar label="Fecha del pedido" />{P.length ? <PedidosTable list={P} c={{ rol: 'distribuidor' }} /> : <Empty>{cargando ? 'Cargando el historial…' : 'No hay pedidos en estas fechas.'}</Empty>}</>;
}

export default function Cliente({ c, param }){
  const x = cli(param);
  if(!x){ S.view = 'clientes'; return <Clientes />; }
  const tab = S.tab || 'resumen', admin = isRealAdmin(c);
  const pedirComo = () => { S.cartCliente = x.id; S.cart = {}; go('nuevo'); };
  let body = null;
  if(tab === 'resumen') body = <Resumen x={x} />;
  if(tab === 'precios' && admin) body = MODO_SERVIDOR ? <PreciosCliente key={x.id} x={x} /> : <Precios key={x.id} x={x} />;
  if(tab === 'pedidos') body = <PedidosDe key={x.id} x={x} />;
  if(tab === 'devoluciones' && veDevoluciones()){
    const D = L('devoluciones').filter(d => d.clienteId === x.id);
    body = D.length ? <Table heads={['Devolución', 'Pedido', 'Motivo', 'Paso', ['Valor', 'r']]}
      rows={D.map(d => <tr key={d.id} className="click" tabIndex={0} onClick={() => openDev(d.id)} onKeyDown={e => { if(e.key === 'Enter' || e.key === ' '){ e.preventDefault(); openDev(d.id); } }}><td>{d.id}</td><td>{d.pedidoId}</td><td>{d.motivo}</td><td>{DEV_EST[d.estado]}</td><td className="r">{d.valor ? money(d.valor) : '—'}</td></tr>)} /> : <Empty>Sin devoluciones.</Empty>;
  }
  return (<>
    <Head t={x.nombre} sub={`${x.tipo || ''}${x.ciudad ? ', ' + x.ciudad : ''}`}
      right={<><button className="btn" onClick={() => go('clientes')}>Volver</button>{admin && <><button className="btn" onClick={() => openClienteEditar(x.id)}>Editar datos</button><button className="btn pk" onClick={pedirComo}>Hacer pedido para este cliente</button></>}</>} />
    <div className="tabs" role="tablist">
      {Object.entries(TABS).filter(([k]) => (admin || k !== 'precios') && (k !== 'devoluciones' || veDevoluciones())).map(([k, t]) => <button key={k} role="tab" aria-selected={k === tab} className={k === tab ? 'on' : ''} onClick={() => { S.tab = k; bump(); }}>{t}</button>)}
    </div>
    {body}
  </>);
}
