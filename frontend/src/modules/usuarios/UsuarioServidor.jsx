/* Alta y edición de usuarios contra el servidor: correo, rol, alcance y contraseña temporal.
   Lo que el rol puede hacer lo decide el servidor; aquí solo se elige. */
import { useState } from 'react';
import { L, bodegas } from '../../lib/data.js';
import { openModal, closeModal, run, toast } from '../../lib/ui.js';
import * as usuarios from '../../services/usuarios.js';

// Qué alcance pide cada rol de sistema (semilla/roles.json: restringeBodegas / restringeClientes)
const ALCANCE = { bodega: 'bodega', planta: 'bodega', distribuidor: 'cliente' };
// Roles de sistema del servidor. Super admin no se asigna aquí: se crea por consola.
const ROLES = { distribuidor: 'Distribuidor', bodega: 'Bodega', facturacion: 'Facturación', admin: 'Administración (ve y hace todo)', planta: 'Planta', calidad: 'Calidad' };

function Clave({ valor, setValor, id }){
  return (<div className="grid2" style={{ alignItems: 'end' }}>
    <div><label htmlFor={id}>Contraseña temporal (mínimo 10 caracteres)</label>
      <input id={id} value={valor} onChange={e => setValor(e.target.value)} autoComplete="new-password" minLength={10} /></div>
    <div className="btns" style={{ margin: 0 }}><button type="button" className="btn" onClick={() => setValor(usuarios.claveTemporal())}>Generar</button>
      <button type="button" className="btn" disabled={!valor} onClick={() => navigator.clipboard?.writeText(valor).then(() => toast('Copiada.'))}>Copiar</button></div>
  </div>);
}

function Form({ u }){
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
        clientes: alcance === 'cliente' ? [f.cliente.value].filter(Boolean) : [],
      },
      permisosExtra: u.permisosExtra || [], permisosNegados: u.permisosNegados || [],
    };
    if(alcance === 'bodega' && !datos.alcance.bodegas.length){ toast('Elige la bodega.', true); return; }
    if(alcance === 'cliente' && !datos.alcance.clientes.length){ toast('Elige el cliente.', true); return; }
    if(nuevo && clave.length < 10){ toast('La contraseña temporal necesita al menos 10 caracteres.', true); return; }
    const ok = await run(() => (nuevo ? usuarios.crearUsuario(datos, clave) : usuarios.editarUsuario(u.id, datos, u.version)),
      nuevo ? 'Usuario creado. Entrégale su correo y la contraseña temporal.' : 'Usuario actualizado.');
    if(ok) closeModal();
  };

  const ponerClave = async () => {
    if(clave.length < 10){ toast('La contraseña necesita al menos 10 caracteres.', true); return; }
    if(await run(() => usuarios.asignarClave(u.id, clave), 'Contraseña cambiada. Sus sesiones abiertas se cerraron.')) setClave('');
  };

  return (<form onSubmit={guardar}>
    <div className="grid2">
      <div><label htmlFor="us-n">Nombre</label><input id="us-n" name="nombre" defaultValue={u.nombre || ''} required /></div>
      <div><label htmlFor="us-e">Correo (con él inicia sesión)</label><input id="us-e" name="email" type="email" defaultValue={u.email || ''} readOnly={!nuevo} required /></div>
      <div><label htmlFor="us-r">Rol</label>
        {u.esSuperadmin ? <input id="us-r" value="Super admin" readOnly />
          : <select id="us-r" value={rol} onChange={e => setRol(e.target.value)}>{Object.entries(ROLES).map(([k, t]) => <option key={k} value={k}>{t}</option>)}</select>}</div>
      <div><label htmlFor="us-t">Etiqueta (opcional)</label><input id="us-t" name="etiqueta" defaultValue={u.etiqueta || ''} placeholder="Cargo o empresa" /></div>
      {alcance === 'bodega' && <div><label htmlFor="us-b">Bodega</label><select id="us-b" name="bodega" defaultValue={u.alcance?.bodegas?.[0] || ''}><option value="">Elige una bodega</option>{bodegas().map(b => <option key={b.id} value={b.id}>{b.nombre}</option>)}</select></div>}
      {alcance === 'cliente' && <div><label htmlFor="us-c">Cliente</label><select id="us-c" name="cliente" defaultValue={u.alcance?.clientes?.[0] || ''}><option value="">Elige un cliente</option>{L('clientes').filter(x => x.activo !== false).map(x => <option key={x.id} value={x.id}>{x.nombre}</option>)}</select></div>}
    </div>
    <label className="inline"><input type="checkbox" name="activo" defaultChecked={u.activo !== false} /> Acceso activo</label>
    {nuevo && <Clave valor={clave} setValor={setClave} id="us-k" />}
    {nuevo && <p className="help">Cópiala antes de guardar: después no se puede volver a ver, solo cambiar. La persona puede cambiarla con "Cambiar mi contraseña".</p>}
    <div className="btns"><button className="btn pk" type="submit">{nuevo ? 'Crear usuario' : 'Guardar cambios'}</button></div>
    {!nuevo && !u.esSuperadmin && <>
      <h3>Contraseña</h3>
      <p className="help">Para cuando la olvidó: le pones una nueva temporal y se cierran sus sesiones abiertas.</p>
      <Clave valor={clave} setValor={setClave} id="us-k2" />
      <div className="btns"><button type="button" className="btn" onClick={ponerClave}>Poner esta contraseña</button></div>
    </>}
  </form>);
}

function MiClave(){
  const enviar = async ev => {
    ev.preventDefault(); const f = ev.currentTarget.elements;
    if(f.nueva.value !== f.repetir.value){ toast('Las dos contraseñas nuevas no coinciden.', true); return; }
    if(await run(() => usuarios.cambiarMiClave(f.actual.value, f.nueva.value), 'Contraseña cambiada. Las demás sesiones abiertas se cerraron.')) closeModal();
  };
  return (<form onSubmit={enviar}>
    <label htmlFor="mc-a">Contraseña actual</label><input id="mc-a" name="actual" type="password" autoComplete="current-password" required />
    <label htmlFor="mc-n">Nueva (mínimo 10 caracteres)</label><input id="mc-n" name="nueva" type="password" autoComplete="new-password" minLength={10} required />
    <label htmlFor="mc-r">Repite la nueva</label><input id="mc-r" name="repetir" type="password" autoComplete="new-password" minLength={10} required />
    <div className="btns"><button className="btn pk" type="submit">Cambiar contraseña</button></div>
  </form>);
}

export const openUsuarioServidor = id => {
  const u = id ? L('usuarios').find(x => x.id === id) || {} : {};
  openModal(id ? 'Editar usuario' : 'Nuevo usuario', <Form key={id || 'nuevo'} u={u} />, { wide: true });
};
export const openMiClave = () => openModal('Cambiar mi contraseña', <MiClave />);
