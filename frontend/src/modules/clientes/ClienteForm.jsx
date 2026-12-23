import { useState } from 'react';
import { TIPOS_CLI } from '../../lib/constants.js';
import { L, cli, bodegas, cfg } from '../../lib/data.js';
import { db } from '../../services/db.js';
import { N, safeId } from '../../lib/format.js';
import { S } from '../../lib/store.js';
import { openModal, closeModal, run, go, toast } from '../../lib/ui.js';
import { MODO_SERVIDOR } from '../../services/api.js';
import * as usuarios from '../../services/usuarios.js';
import { Clave, correoEnUso, mostrarAcceso } from '../usuarios/UsuarioServidor.jsx';

const TIPOS_DOC = ['NIT', 'CC', 'CE', 'Pasaporte'];

/* Líneas del catálogo sin repetir por mayúsculas: "SPECIAL" y "Special" son la misma. */
const lineas = () => [...new Map(L('productos').filter(p => p.linea).map(p => [p.linea.trim().toLowerCase(), p.linea.trim()])).values()].sort((a, b) => a.localeCompare(b));

/* Filas iniciales: lo que ya tiene el cliente y, debajo, las líneas del catálogo sin configurar. */
function filasIniciales(multiplos){
  const filas = Object.entries(multiplos || {}).map(([linea, n]) => ({ linea, n: String(n) }));
  const usadas = new Set(filas.map(f => f.linea.trim().toLowerCase()));
  for(const l of lineas()) if(!usadas.has(l.toLowerCase())) filas.push({ linea: l, n: '' });
  return filas.length ? filas : [{ linea: '', n: '' }];
}

/* Categoría libre: puede ser una línea que todavía no tiene productos (se aplicará cuando los tenga). */
function Multiplos({ filas, setFilas }){
  const conocidas = new Set(lineas().map(l => l.toLowerCase()));
  const cambiar = (i, k, v) => setFilas(filas.map((f, j) => (j === i ? { ...f, [k]: v } : f)));
  return (<>
    <datalist id="cf-lineas">{lineas().map(l => <option key={l} value={l} />)}</datalist>
    <div className="mults">
      {filas.map((f, i) => (
        <div key={i} className="mult">
          <div><label htmlFor={'cf-ml-' + i}>Línea o categoría</label>
            <input id={'cf-ml-' + i} list="cf-lineas" value={f.linea} onChange={e => cambiar(i, 'linea', e.target.value)} placeholder="Ej.: Men" />
            {f.linea.trim() && !conocidas.has(f.linea.trim().toLowerCase()) && <div className="help">Ningún producto tiene esta línea todavía.</div>}</div>
          <div><label htmlFor={'cf-mn-' + i}>Múltiplo</label>
            <input id={'cf-mn-' + i} type="number" min="1" step="1" value={f.n} onChange={e => cambiar(i, 'n', e.target.value)} placeholder="Libre" /></div>
          <button type="button" className="btn sm ghost" aria-label="Quitar esta línea" onClick={() => setFilas(filas.length > 1 ? filas.filter((_, j) => j !== i) : [{ linea: '', n: '' }])}>Quitar</button>
        </div>))}
    </div>
    <button type="button" className="btn sm" onClick={() => setFilas([...filas, { linea: '', n: '' }])}>＋ Agregar línea o categoría</button>
  </>);
}

/* Alta en un solo paso: el cliente (la empresa) y la persona que entra a pedir por ella.
   Solo el superadmin pone contraseñas, así que solo a él le aparece. */
function Acceso({ on, setOn, clave, setClave }){
  return (<>
    <h3>Acceso a la plataforma</h3>
    <label className="inline"><input type="checkbox" checked={on} onChange={e => setOn(e.target.checked)} /> Crear su acceso para que haga sus pedidos</label>
    {on ? <>
      <div className="grid2">
        <div><label htmlFor="cf-an">Nombre de quien entra</label><input id="cf-an" name="accNombre" placeholder="Si lo dejas vacío, usamos el contacto" /></div>
        <div><label htmlFor="cf-ae">Correo para entrar</label><input id="cf-ae" name="accEmail" type="email" placeholder="Si lo dejas vacío, usamos el correo del cliente" /></div>
      </div>
      <Clave valor={clave} setValor={setClave} id="cf-ak" />
      <p className="help">No hay que crearlo otra vez en Usuarios: allí aparece solo, junto a los de tu equipo.</p>
    </> : <p className="help">Puedes darle acceso después, desde su ficha.</p>}
  </>);
}

function Form({ x }){
  const v = k => x[k] ?? '';
  const [filas, setFilas] = useState(() => filasIniciales(x.multiplos));
  const conAcceso = !x.id && MODO_SERVIDOR && S.isOwner;
  const [acceso, setAcceso] = useState(conAcceso);
  const [clave, setClave] = useState(() => (conAcceso ? usuarios.claveTemporal() : ''));
  const submit = async ev => {
    ev.preventDefault(); const e = ev.currentTarget.elements;
    const ex = x.id ? cli(x.id) : null;
    const base = ex ? Object.fromEntries(Object.entries(ex).filter(([k]) => k !== 'id')) : {};
    const data = { ...base, nombre: e.nombre.value.trim(), tipo: e.tipo.value, tipoDocumento: e.tipoDocumento.value, nit: e.nit.value.trim(), digitoVerificacion: e.dv.value.trim(), razonSocial: e.razonSocial.value.trim(), emailFacturacion: e.emailFacturacion.value.trim(), plazoDias: Math.max(0, Math.floor(N(e.plazoDias.value))), ciudad: e.ciudad.value.trim(), direccion: e.direccion.value.trim(), contacto: e.contacto.value.trim(), telefono: e.telefono.value.trim(), email: e.email.value.trim(), bodegaId: e.bodegaId.value, descuento: N(e.descuento.value), pedidoMinimo: N(e.pedidoMinimo.value), minimoIncluyeIva: e.minimoIva.value === 'con', moneda: e.moneda.value, aplicaIva: e.aplicaIva.checked, multiplos: Object.fromEntries(filas.map(f => [f.linea.trim(), Math.floor(N(f.n))]).filter(([l, n]) => l && n > 1)), activo: e.activo.checked, precios: ex?.precios || {}, creado: ex?.creado || Date.now() };
    const id = ex ? ex.id : safeId((data.nit || data.nombre) + '-' + Math.random().toString(36).slice(2, 5));
    let u = null;
    if(acceso){
      u = { nombre: e.accNombre.value.trim() || data.contacto || data.nombre, email: e.accEmail.value.trim() || data.email };
      if(!u.email){ toast('Escribe el correo con el que va a entrar, o quita la opción de crear su acceso.', true); return; }
      if(correoEnUso(u.email)){ toast(`Ya hay un usuario con el correo ${u.email}. Usa otro para el acceso.`, true); return; }
      if(clave.length < 10){ toast('La contraseña temporal necesita al menos 10 caracteres.', true); return; }
    }
    if(!await run(() => db.doc('clientes/' + id).set(data), ex ? 'Cliente actualizado.' : 'Cliente creado.')) return;
    closeModal();
    if(ex) return;
    go('cliente', id, 'precios');
    if(!u) return;
    // Si esto falla el cliente ya quedó: se va a su ficha, donde está el botón para darle acceso.
    const datos = { ...u, rolId: 'distribuidor', etiqueta: null, activo: true, alcance: { bodegas: [], clientes: [id] }, permisosExtra: [], permisosNegados: [] };
    if(await run(() => usuarios.crearUsuario(datos, clave))) mostrarAcceso(u.email, clave);
    else go('cliente', id, 'resumen');
  };
  return (
    <form onSubmit={submit}>
      <div className="grid2">
        <div><label htmlFor="cf-n">Nombre o razón social</label><input id="cf-n" name="nombre" defaultValue={v('nombre')} required /></div>
        <div><label htmlFor="cf-t">Tipo</label><select id="cf-t" name="tipo" defaultValue={x.tipo || TIPOS_CLI[0]}>{TIPOS_CLI.map(t => <option key={t}>{t}</option>)}</select></div>
        <div className="grid3" style={{ gridTemplateColumns: '110px 1fr 70px' }}>
          <div><label htmlFor="cf-td">Documento</label><select id="cf-td" name="tipoDocumento" defaultValue={x.tipoDocumento || 'NIT'}>{TIPOS_DOC.map(t => <option key={t}>{t}</option>)}</select></div>
          <div><label htmlFor="cf-nit">Número</label><input id="cf-nit" name="nit" defaultValue={v('nit')} /></div>
          <div><label htmlFor="cf-dv">DV</label><input id="cf-dv" name="dv" maxLength={1} defaultValue={v('digitoVerificacion')} /></div></div>
        <div><label htmlFor="cf-rs">Razón social para facturar</label><input id="cf-rs" name="razonSocial" defaultValue={v('razonSocial')} placeholder="Si es distinta del nombre" /></div>
        <div><label htmlFor="cf-c">Ciudad</label><input id="cf-c" name="ciudad" defaultValue={v('ciudad')} /></div>
        <div><label htmlFor="cf-d">Dirección de entrega</label><input id="cf-d" name="direccion" defaultValue={v('direccion')} /></div>
        <div><label htmlFor="cf-ct">Contacto</label><input id="cf-ct" name="contacto" defaultValue={v('contacto')} /></div>
        <div><label htmlFor="cf-tel">Teléfono</label><input id="cf-tel" name="telefono" defaultValue={v('telefono')} /></div>
        <div><label htmlFor="cf-e">Correo</label><input id="cf-e" type="email" name="email" defaultValue={v('email')} /></div>
        <div><label htmlFor="cf-ef">Correo de facturación</label><input id="cf-ef" type="email" name="emailFacturacion" defaultValue={v('emailFacturacion')} placeholder="Si es distinto del correo" /></div>
      </div>
      <p className="help">Para facturarle hacen falta el número de documento, la dirección y la ciudad.</p>
      <h3>Condiciones comerciales</h3>
      <div className="grid3">
        <div><label htmlFor="cf-b">Bodega que despacha sus pedidos</label>
          <select id="cf-b" name="bodegaId" defaultValue={x.bodegaId || ''} required><option value="">Elige una bodega</option>{bodegas().map(b => <option key={b.id} value={b.id}>{b.nombre}</option>)}</select></div>
        <div><label htmlFor="cf-ds">Descuento general sobre PVP (%)</label><input id="cf-ds" type="number" min="0" max="100" step="0.1" name="descuento" defaultValue={v('descuento')} /></div>
        <div><label htmlFor="cf-mo">Moneda en que compra</label><select id="cf-mo" name="moneda" defaultValue={x.moneda || cfg().monedaPvp || 'COP'}>{Object.keys(cfg().monedas || { COP: {} }).map(m => <option key={m}>{m}</option>)}</select></div>
        <div><label className="inline" style={{ marginTop: 36 }}><input type="checkbox" name="aplicaIva" defaultChecked={x.aplicaIva !== false} /> Paga IVA</label></div>
        <div><label htmlFor="cf-m">Pedido mínimo, en su moneda</label><input id="cf-m" type="number" min="0" name="pedidoMinimo" defaultValue={v('pedidoMinimo')} placeholder="Sin mínimo" /></div>
        <div><label htmlFor="cf-pl">Plazo para pagar (días)</label><input id="cf-pl" type="number" min="0" max="365" step="1" name="plazoDias" defaultValue={x.plazoDias || ''} placeholder="0 = de contado" /></div>
        <div><label htmlFor="cf-mi">El mínimo se mide</label><select id="cf-mi" name="minimoIva" defaultValue={x.minimoIncluyeIva ? 'con' : 'sin'}><option value="sin">Sin IVA (subtotal)</option><option value="con">Con IVA (total)</option></select></div>
      </div>
      <h3>Múltiplos por línea</h3>
      <p className="help">Si este distribuidor debe pedir una línea en cajas (por ejemplo Men de 6 en 6 y Special de 12 en 12), pon el número. Vacío o 1 = cualquier cantidad. Puedes agregar las líneas que quieras; se comparan sin importar mayúsculas.</p>
      <Multiplos filas={filas} setFilas={setFilas} />
      <p className="help">Los precios especiales y las listas se fijan en la ficha del cliente, pestaña Precios. Un cliente que compra en otra moneda distinta a la del PVP necesita una lista en su moneda.</p>
      {conAcceso && <Acceso on={acceso} setOn={setAcceso} clave={clave} setClave={setClave} />}
      <label className="inline"><input type="checkbox" name="activo" defaultChecked={x.activo !== false} /> Cliente activo</label>
      <div className="btns"><button className="btn pk" type="submit">{x.id ? 'Guardar cambios' : acceso ? 'Crear cliente y su acceso' : 'Crear cliente'}</button></div>
    </form>
  );
}
export const openClienteNuevo = () => openModal('Nuevo cliente', <Form x={{}} />, { wide: true });
export const openClienteEditar = id => openModal('Editar cliente', <Form x={cli(id) || {}} />, { wide: true });
