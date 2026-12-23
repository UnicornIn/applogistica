import { useState } from 'react';
import { S } from '../../lib/store.js';
import { L, bodegas, activos } from '../../lib/data.js';
import { addMov, lotes, stock } from '../../lib/inventory.js';
import { N, num } from '../../lib/format.js';
import { openModal, closeModal, toast, run } from '../../lib/ui.js';
import { Table } from '../../components/ui.jsx';

/* Opciones del select "Producto / Insumo" según la clase elegida. */
export const itemsDe = clase => clase === 'in'
  ? L('insumos').map(i => ({ id: i.id, label: i.nombre }))
  : activos().map(p => ({ id: p.id, label: p.nombre }));

const filasDe = clase => itemsDe(clase).map(o => ({ k: o.id, item: o.id, label: o.label, lote: '', cant: '' }));

/* Todos los productos en una tabla: se llena la cantidad de los que cambian y sale un solo
   movimiento. El servidor lo registra completo o no registra nada. */
function AjusteForm(){
  const bs = bodegas();
  const [bodega, setBodega] = useState(bs.some(b => b.id === S.invBod) ? S.invBod : (bs[0]?.id || ''));
  const [tipo, setTipo] = useState('carga_inicial');
  const [clase, setClase] = useState('pt');
  const [filas, setFilas] = useState(() => filasDe('pt'));
  const [comun, setComun] = useState(''); const [buscar, setBuscar] = useState(''); const [nota, setNota] = useState('');
  const [enviando, setEnviando] = useState(false);

  const carga = tipo === 'carga_inicial', que = clase === 'in' ? 'insumo' : 'producto';
  const cambiarClase = v => { setClase(v); setFilas(filasDe(v)); setBuscar(''); };
  const poner = (k, campo, v) => setFilas(fs => fs.map(f => (f.k === k ? { ...f, [campo]: v } : f)));
  const otroLote = f => setFilas(fs => { const i = fs.indexOf(f); return [...fs.slice(0, i + 1), { ...f, k: f.item + '|' + Math.random(), lote: '', cant: '', extra: true }, ...fs.slice(i + 1)]; });
  const quitar = k => setFilas(fs => fs.filter(f => f.k !== k));

  const loteDe = f => f.lote.trim() || comun.trim();
  const llenas = filas.filter(f => N(f.cant));
  const productos = new Set(llenas.map(f => f.item)).size;
  const texto = buscar.trim().toLowerCase();
  // Lo ya escrito se sigue viendo aunque no coincida con la búsqueda, para no registrar algo a ciegas
  const visibles = filas.filter(f => !texto || N(f.cant) || f.label.toLowerCase().includes(texto));

  const submit = async e => {
    e.preventDefault();
    if(enviando) return;
    if(!llenas.length){ toast('Escribe la cantidad de al menos un ' + que + '.', true); return; }
    const sinLote = clase === 'pt' && llenas.find(f => !loteDe(f));
    if(sinLote){ toast(`Falta el lote de ${sinLote.label}. Escríbelo en su fila o arriba, para todos.`, true); return; }
    const negativa = carga && llenas.find(f => N(f.cant) < 0);
    if(negativa){ toast(`${negativa.label}: una carga inicial solo suma. Para restar usa "Ajuste manual".`, true); return; }
    if(!carga && nota.trim().length < 3){ toast('Escribe el motivo del ajuste.', true); return; }
    setEnviando(true);
    const ok = await run(() => addMov(tipo, bodega, llenas.map(f => ({ clase, item: f.item, lote: loteDe(f), cant: N(f.cant) })), '', nota.trim()),
      productos === 1 ? 'Movimiento registrado.' : `Movimiento registrado: ${productos} ${que}s.`);
    setEnviando(false);
    if(ok) closeModal();
  };

  return (
    <form onSubmit={submit} autoComplete="off">
      <div className="grid3">
        <div><label htmlFor="aj-b">Bodega</label>
          <select id="aj-b" value={bodega} onChange={e => setBodega(e.target.value)}>{bs.map(b => <option key={b.id} value={b.id}>{b.nombre}</option>)}</select></div>
        <div><label htmlFor="aj-t">Tipo</label>
          <select id="aj-t" value={tipo} onChange={e => setTipo(e.target.value)}><option value="carga_inicial">Carga inicial</option><option value="ajuste_manual">Ajuste manual</option></select></div>
        <div><label htmlFor="aj-c">Qué</label>
          <select id="aj-c" value={clase} onChange={e => cambiarClase(e.target.value)}><option value="pt">Producto terminado</option><option value="in">Material de empaque</option></select></div>
      </div>
      <div className="grid2">
        <div><label htmlFor="aj-l">Lote para todos{clase === 'in' ? ' (opcional)' : ''}</label><input id="aj-l" value={comun} onChange={e => setComun(e.target.value)} placeholder="Ej.: L001" maxLength={60} /></div>
        <div><label htmlFor="aj-s">Buscar {que}</label><input id="aj-s" type="search" value={buscar} onChange={e => setBuscar(e.target.value)} onKeyDown={e => { if(e.key === 'Enter') e.preventDefault(); }} /></div>
      </div>
      <p className="help">Llena solo los que cambian. {carga ? 'La cantidad se suma al stock.' : 'La cantidad se suma al stock; con un menos adelante (-5) se resta.'} Si uno va en otro lote, escríbelo en su fila.</p>
      {visibles.length ? <Table heads={[clase === 'in' ? 'Insumo' : 'Producto', ['Stock hoy', 'r'], 'Lote', ['Cantidad', 'r'], '']}
        rows={visibles.map(f => <tr key={f.k}>
          <td>{f.extra ? <span className="sub">{f.label}, otro lote</span> : f.label}</td>
          <td className="r">{f.extra ? '' : num(stock(bodega, clase, f.item))}</td>
          <td><input value={f.lote} onChange={e => poner(f.k, 'lote', e.target.value)} placeholder={comun.trim() || 'Lote'} maxLength={60} list={'aj-lt-' + f.item} style={{ minWidth: 110 }} aria-label={'Lote ' + f.label} />
            {!f.extra && <datalist id={'aj-lt-' + f.item}>{lotes(bodega, clase, f.item).map(l => <option key={l.lote} value={l.lote}>{num(l.cant)} unidades</option>)}</datalist>}</td>
          <td className="r"><input type="number" step={clase === 'pt' ? 1 : 'any'} value={f.cant} onChange={e => poner(f.k, 'cant', e.target.value)} style={{ width: 100 }} aria-label={'Cantidad ' + f.label} /></td>
          <td className="r">{f.extra ? <button type="button" className="btn sm ghost" onClick={() => quitar(f.k)}>Quitar</button> : <button type="button" className="btn sm ghost" onClick={() => otroLote(f)}>＋ Lote</button>}</td>
        </tr>)} /> : <p className="sub">Ningún {que} coincide con la búsqueda.</p>}
      <label htmlFor="aj-n">Motivo{carga ? ' (opcional)' : ''}</label>
      <input id="aj-n" value={nota} onChange={e => setNota(e.target.value)} placeholder="Por qué se registra" maxLength={500} />
      <div className="btns"><button className="btn pk" type="submit" disabled={enviando || !llenas.length}>{enviando ? 'Registrando…' : productos ? `Registrar ${productos} ${que}${productos === 1 ? '' : 's'}` : 'Registrar'}</button></div>
    </form>
  );
}
export const openAjuste = () => openModal('Registrar carga o ajuste', <AjusteForm />, { wide: true });
