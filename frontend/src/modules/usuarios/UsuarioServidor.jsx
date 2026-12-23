/* Alta y edición de usuarios contra el servidor: correo, rol, alcance y contraseña temporal.
   Lo que el rol puede hacer lo decide el servidor; aquí solo se elige. */
import { useState } from 'react';
import { L, cli, bodegas } from '../../lib/data.js';
import { S } from '../../lib/store.js';
import { openModal, closeModal, run, toast } from '../../lib/ui.js';
import * as usuarios from '../../services/usuarios.js';

// Qué alcance pide cada rol de sistema (semilla/roles.json: restringeBodegas / restringeClientes)
const ALCANCE = { bodega: 'bodega', planta: 'bodega', distribuidor: 'cliente' };
// Roles de sistema del servidor. Super admin no se asigna aquí: se crea por consola.
const ROLES = { distribuidor: 'Distribuidor', bodega: 'Bodega', facturacion: 'Facturación', admin: 'Administración (ve y hace todo)', planta: 'Planta', calidad: 'Calidad' };

export function Clave({ valor, setValor, id }){
  return (<div className="grid2" style={{ alignItems: 'end' }}>
    <div><label htmlFor={id}>Contraseña temporal (mínimo 10 caracteres)</label>
      <input id={id} value={valor} onChange={e => setValor(e.target.value)} autoComplete="new-password" minLength={10} /></div>
    <div className="btns" style={{ margin: 0 }}><button type="button" className="btn" onClick={() => setValor(usuarios.claveTemporal())}>Generar</button>
      <button type="button" className="btn" disabled={!valor} onClick={() => navigator.clipboard?.writeText(valor).then(() => toast('Copiada.'))}>Copiar</button></div>
  </div>);
}

/* La contraseña no se puede volver a ver: se muestra una sola vez, junto al correo, para entregarla. */
export function mostrarAcceso(email, clave){
  const texto = `Correo: ${email}\nContraseña: ${clave}`;
  openModal('Acceso listo', <>
    <p className="help">Entrégale estos datos a la persona. La contraseña no se puede volver a ver después de cerrar esta ventana.</p>
    <div className="kv"><div><span>Correo</span><b>{email}</b></div><div><span>Contraseña</span><b>{clave}</b></div></div>
    <div className="btns"><button type="button" className="btn" onClick={() => navigator.clipboard?.writeText(texto).then(() => toast('Copiados.'))}>Copiar correo y contraseña</button>
      <button type="button" className="btn pk" onClick={closeModal}>Listo</button></div>
  </>);
}

/* `fijo`: se abre desde la ficha de un cliente, así que el rol y el cliente ya están decididos. */
function Form({ u, fijo }){
  const nuevo = !u.id;
  const [rol, setRol] = useState(u.esSuperadmin ? u.rolId : (u.rolId || 'distribuidor'));
  const [clave, setClave] = useState(() => (nuevo ? usuarios.claveTemporal() : ''));
  const alcance = ALCANCE[rol];

  const guardar = async ev => {
    ev.preventDefault(); const f = ev.currentTarget.elements;
    const datos = {
      email: nuevo ? f.email.value.trim() : u.email, nombre: f.nombre.value.trim(), rolId: rol,
      etiqueta: f.etiqueta.value.trim() || null, activo: f.activo.checked,
      alcance: {
        bodegas: alcance === 'bodega' ? [f.bodega.value].filter(Boolean) : [],
        clientes: alcance === 'cliente' ? [fijo || f.cliente.value].filter(Boolean) : [],
      },
      permisosExtra: u.permisosExtra || [], permisosNegados: u.permisosNegados || [],
    };
    if(alcance === 'bodega' && !datos.alcance.bodegas.length){ toast('Elige la bodega.', true); return; }
    if(alcance === 'cliente' && !datos.alcance.clientes.length){ toast('Elige el cliente.', true); return; }
    if(nuevo && clave.length < 10){ toast('La contraseña temporal necesita al menos 10 caracteres.', true); return; }
    const ok = await run(() => (nuevo ? usuarios.crearUsuario(datos, clave) : usuarios.editarUsuario(u.id, datos, u.version)),
      nuevo ? 'Usuario creado.' : 'Usuario actualizado.');
    if(ok){ if(nuevo) mostrarAcceso(datos.email, clave); else closeModal(); }
  };

  const ponerClave = async () => {
    if(clave.length < 10){ toast('La contraseña necesita al menos 10 caracteres.', true); return; }
    if(await run(() => usuarios.asignarClave(u.id, clave), 'Contraseña cambiada. Sus sesiones abiertas se cerraron.')) setClave('');
  };

  return (<form onSubmit={guardar}>
    {fijo && <p className="help">Con este acceso la persona entra como distribuidor de <b>{cli(fijo)?.nombre}</b>: ve sus precios y hace sus pedidos.</p>}
    <div className="grid2">
      <div><label htmlFor="us-n">Nombre</label><input id="us-n" name="nombre" defaultValue={u.nombre || ''} required /></div>
      <div><label htmlFor="us-e">Correo (con él inicia sesión)</label><input id="us-e" name="email" type="email" defaultValue={u.email || ''} readOnly={!nuevo} required /></div>
      {!fijo && <div><label htmlFor="us-r">Rol</label>
        {u.esSuperadmin ? <input id="us-r" value="Super admin" readOnly />
          : <select id="us-r" value={rol} onChange={e => setRol(e.target.value)}>{Object.entries(ROLES).map(([k, t]) => <option key={k} value={k}>{t}</option>)}</select>}</div>}
      <div><label htmlFor="us-t">Etiqueta (opcional)</label><input id="us-t" name="etiqueta" defaultValue={u.etiqueta || ''} placeholder="Cargo o empresa" /></div>
      {alcance === 'bodega' && <div><label htmlFor="us-b">Bodega</label><select id="us-b" name="bodega" defaultValue={u.alcance?.bodegas?.[0] || ''}><option value="">Elige una bodega</option>{bodegas().map(b => <option key={b.id} value={b.id}>{b.nombre}</option>)}</select></div>}
      {alcance === 'cliente' && !fijo && <div><label htmlFor="us-c">Cliente</label><select id="us-c" name="cliente" defaultValue={u.alcance?.clientes?.[0] || ''}><option value="">Elige un cliente</option>{L('clientes').filter(x => x.activo !== false).map(x => <option key={x.id} value={x.id}>{x.nombre}</option>)}</select></div>}
    </div>
    <label className="inline"><input type="checkbox" name="activo" defaultChecked={u.activo !== false} /> Acceso activo</label>
    {nuevo && <Clave valor={clave} setValor={setClave} id="us-k" />}
    {nuevo && <p className="help">Al guardar te la mostramos una última vez para que la entregues. Si la olvida, solo un superadmin le pone una nueva.</p>}
    <div className="btns"><button className="btn pk" type="submit">{nuevo ? 'Crear usuario' : 'Guardar cambios'}</button></div>
    {!nuevo && S.isOwner && <>
      <h3>Contraseña</h3>
      <p className="help">Solo el superadmin cambia contraseñas. Al poner una nueva se cierran las sesiones abiertas de esa persona.</p>
      <Clave valor={clave} setValor={setClave} id="us-k2" />
      <div className="btns"><button type="button" className="btn" onClick={ponerClave}>Poner esta contraseña</button></div>
    </>}
  </form>);
}

export const openUsuarioServidor = id => {
  const u = id ? L('usuarios').find(x => x.id === id) || {} : {};
  openModal(id ? 'Editar usuario' : 'Nuevo usuario', <Form key={id || 'nuevo'} u={u} />, { wide: true });
};

/* Otro acceso para un cliente que ya existe. El correo se propone solo si nadie entra con él. */
export const openAccesoCliente = x => {
  const libre = x.email && !correoEnUso(x.email);
  openModal('Dar acceso a ' + x.nombre, <Form key={'cli-' + x.id} fijo={x.id} u={{ rolId: 'distribuidor', nombre: libre ? x.contacto || x.nombre : '', email: libre ? x.email : '' }} />, { wide: true });
};
export const correoEnUso = email => L('usuarios').some(u => (u.email || '').toLowerCase() === email.trim().toLowerCase());
