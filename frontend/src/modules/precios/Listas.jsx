/* Listas de precio (Maestros). Una lista sirve a varios clientes: se edita una vez.
   Cada cambio de precio queda en el historial con quién y por qué. */
import { useEffect, useState } from 'react';
import { L, cfg, activos } from '../../lib/data.js';
import { money, fd, toDI, inicioDia, finDia } from '../../lib/format.js';
import { openModal, closeModal, run, toast } from '../../lib/ui.js';
import { Head, Table, Empty } from '../../components/ui.jsx';
import { MODO_SERVIDOR } from '../../services/api.js';
import * as precios from '../../services/precios.js';

const diDe = s => (s ? toDI(Date.parse(s)) : '');
// La fecha de fin se guarda como el inicio del día siguiente (rango [desde, hasta))
const diFin = s => (s ? toDI(Date.parse(s) - 1) : '');

function Form({ l, copia }){
  const edit = !!l.id && !copia;
  const [hoy] = useState(() => toDI(Date.now()));
  const monedas = Object.keys(cfg().monedas || { COP: {} });
  // Solo se editan aquí los renglones de una unidad; los tramos por cantidad se conservan
  const base = Object.fromEntries((l.items || []).filter(r => r.cantMinima === 1).map(r => [r.sku, r.precio]));
  const tramos = (l.items || []).filter(r => r.cantMinima > 1);
  const productos = [...activos(), ...L('productos').filter(p => p.activo === false && base[p.id] != null)];
  const submit = async ev => {
    ev.preventDefault(); const f = ev.currentTarget.elements;
    const items = [
      ...productos.filter(p => f['r_' + p.id].value !== '').map(p => ({ sku: p.id, precio: f['r_' + p.id].value, cantMinima: 1 })),
      ...tramos,
    ];
    const comun = { nombre: f.nombre.value.trim(), vigenteDesde: inicioDia(f.desde.value), vigenteHasta: finDia(f.hasta.value), activa: f.activa.checked, items, motivo: f.motivo.value.trim() || null };
    const ok = await run(() => edit
      ? precios.editarLista(l.id, comun, l.version)
      : precios.crearLista({ ...comun, id: f.id.value.trim() || null, moneda: f.moneda.value }), edit ? 'Lista guardada.' : 'Lista creada.');
    if(ok) closeModal();
  };
  return (
    <form onSubmit={submit}>
      <div className="grid3">
        <div><label htmlFor="lf-i">Código</label><input id="lf-i" name="id" defaultValue={edit ? l.id : ''} readOnly={edit} placeholder="LP-NACIONAL (vacío = automático)" pattern="[A-Za-z0-9._\-]{1,60}" /></div>
        <div><label htmlFor="lf-n">Nombre</label><input id="lf-n" name="nombre" defaultValue={copia ? `${l.nombre} (copia)` : l.nombre || ''} required /></div>
        <div><label htmlFor="lf-m">Moneda</label><select id="lf-m" name="moneda" defaultValue={l.moneda || cfg().monedaPvp || monedas[0]} disabled={edit}>{monedas.map(m => <option key={m}>{m}</option>)}</select></div>
        <div><label htmlFor="lf-d">Rige desde</label><input id="lf-d" name="desde" type="date" defaultValue={diDe(l.vigenteDesde) || hoy} required /></div>
        <div><label htmlFor="lf-h">Hasta (opcional)</label><input id="lf-h" name="hasta" type="date" defaultValue={diFin(l.vigenteHasta)} /></div>
        <div><label className="inline" style={{ marginTop: 36 }}><input type="checkbox" name="activa" defaultChecked={l.activa !== false} /> Lista activa</label></div>
      </div>
      <h3>Precios sin IVA</h3>
      <p className="help">Vacío = el producto no está en la lista y el cliente sigue con su precio especial o su descuento.{tramos.length ? ` Esta lista tiene ${tramos.length} precios por cantidad que se conservan tal cual.` : ''}</p>
      <Table heads={['Producto', ['PVP', 'r'], ['Precio en la lista', 'r']]}
        rows={productos.map(p => <tr key={p.id}><td>{p.nombre}<div className="sub">{p.id}</div></td><td className="r">{money(p.pvp)}</td>
          <td className="r"><input type="number" min="0" step="any" name={'r_' + p.id} defaultValue={base[p.id] ?? ''} aria-label={'Precio ' + p.nombre} /></td></tr>)} />
      <div><label htmlFor="lf-mo">Motivo{edit ? ' (obligatorio si cambian precios)' : ''}</label><input id="lf-mo" name="motivo" minLength={3} placeholder="Ej.: lista de precios 2027" /></div>
      <div className="btns"><button className="btn pk" type="submit">{edit ? 'Guardar cambios' : 'Crear lista'}</button></div>
    </form>
  );
}

function Detalle({ id }){
  const [l, setL] = useState(null);
  const [asig, setAsig] = useState([]);
  const [hist, setHist] = useState([]);
  const [ahora] = useState(() => Date.now());
  useEffect(() => {
    precios.lista(id).then(setL, e => toast(e.message, true));
    precios.asignaciones({ listaId: id }).then(setAsig, () => {});
    precios.historial({ listaId: id }).then(setHist, () => {});
  }, [id]);
  if(!l) return <p className="sub">Cargando…</p>;
  const cliNom = c => L('clientes').find(x => x.id === c)?.nombre || c;
  return (<>
    <div className="btns" style={{ justifyContent: 'flex-start' }}>
      <button className="btn pk" onClick={() => openModal('Editar lista', <Form l={l} />, { wide: true })}>Editar</button>
      <button className="btn" onClick={() => openModal('Nueva lista (copia)', <Form l={l} copia />, { wide: true })}>Duplicar</button>
    </div>
    <h3>Clientes que la usan</h3>
    {asig.length ? <Table heads={['Cliente', ['Prioridad', 'r'], 'Desde', 'Hasta', 'Estado']}
      rows={asig.map(a => { const des = Date.parse(a.desde), has = a.hasta ? Date.parse(a.hasta) : Infinity;
        return <tr key={a.id}><td>{cliNom(a.clienteId)}</td><td className="r">{a.prioridad}</td><td>{fd(des)}</td><td>{a.hasta ? fd(has - 1) : 'Sin fin'}</td><td>{des > ahora ? 'Programada' : has > ahora ? 'Vigente' : 'Terminada'}</td></tr>; })} />
      : <Empty>Ningún cliente la tiene asignada. Se asigna desde la ficha del cliente, pestaña Precios.</Empty>}
    <h3>Últimos cambios</h3>
    {hist.length ? <Table heads={['Fecha', 'Producto', ['Antes', 'r'], ['Después', 'r'], 'Motivo']}
      rows={hist.slice(0, 50).map(c => <tr key={c.id}><td>{fd(Date.parse(c.creadoEn))}</td><td>{c.sku}{c.cantMinima > 1 ? ` (desde ${c.cantMinima})` : ''}</td>
        <td className="r">{c.precioAntes == null ? '—' : money(c.precioAntes, l.moneda)}</td><td className="r">{c.precioDespues == null ? 'Retirado' : money(c.precioDespues, l.moneda)}</td><td>{c.motivo || '—'}</td></tr>)} />
      : <Empty>Sin cambios.</Empty>}
  </>);
}

export default function Listas(){
  const [ahora] = useState(() => Date.now());
  if(!MODO_SERVIDOR) return <><Head t="Listas de precio" /><div className="note bk">Las listas de precio necesitan el servidor. En modo demostración se usan los precios especiales de cada cliente.</div></>;
  const listas = [...L('listasPrecio')].sort((a, b) => a.nombre.localeCompare(b.nombre));
  return (<>
    <Head t="Listas de precio" sub="Una lista sirve a varios clientes: se edita una vez y todos la ven."
      right={<button className="btn pk" onClick={() => openModal('Nueva lista de precio', <Form l={{}} />, { wide: true })}>Nueva lista</button>} />
    {listas.length
      ? <Table heads={['Lista', 'Moneda', 'Vigencia', ['Productos', 'r'], 'Estado']}
          rows={listas.map(l => { const des = Date.parse(l.vigenteDesde), has = l.vigenteHasta ? Date.parse(l.vigenteHasta) : Infinity;
            const estado = l.activa === false ? 'Inactiva' : des > ahora ? 'Programada' : has <= ahora ? 'Vencida' : 'Vigente';
            const abrir = () => openModal(`${l.nombre} · ${l.id}`, <Detalle id={l.id} />, { wide: true });
            return <tr key={l.id} className="click" tabIndex={0} onClick={abrir} onKeyDown={e => { if(e.key === 'Enter' || e.key === ' '){ e.preventDefault(); abrir(); } }}>
              <td>{l.nombre}<div className="sub">{l.id}</div></td><td>{l.moneda}</td><td>{fd(des)} – {l.vigenteHasta ? fd(has - 1) : 'sin fin'}</td>
              <td className="r">{new Set((l.items || []).map(r => r.sku)).size}</td><td>{estado}</td></tr>; })} />
      : <Empty>Todavía no hay listas. Crea una para los clientes que comparten precios, por ejemplo los de exportación.</Empty>}
    <p className="help">Precio que se cobra, en orden: la lista asignada de mayor prioridad, el precio especial del cliente y, si no hay, el PVP con su descuento general. Los precios no incluyen IVA.</p>
  </>);
}
