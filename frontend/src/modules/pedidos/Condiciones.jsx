/* Las reglas de compra del cliente, siempre a la vista mientras arma el pedido:
   cuánto es su mínimo (y cuánto le falta) y de a cuántas unidades se pide. */
import { money } from '../../lib/format.js';

export default function Condiciones({ minimo, conIva, lleva, moneda, grupos, malos }){
  if(!minimo && !grupos.length) return null;
  const falta = Math.max(0, minimo - lleva), pct = minimo ? Math.min(100, (lleva / minimo) * 100) : 0;
  return (
    <div className="reglas" role="status">
      {minimo > 0 && <div className={'regla ' + (falta ? '' : 'ok')}>
        <span>Tu pedido mínimo</span>
        <b>{money(minimo, moneda)} <small>{conIva ? 'con IVA' : 'sin IVA'}</small></b>
        <div className="avance" aria-hidden="true"><i style={{ width: `${pct}%` }} /></div>
        <p>{falta ? <>Llevas {money(lleva, moneda)} · te faltan <strong>{money(falta, moneda)}</strong></> : <>Llevas {money(lleva, moneda)} · ya cumples el mínimo ✓</>}</p>
      </div>}
      {grupos.length > 0 && <div className={'regla ' + (malos.length ? 'mal' : '')}>
        <span>Cuántas unidades pedir</span>
        <b>{grupos.map(g => `${g.linea ? g.linea + ' de' : 'De'} ${g.m} en ${g.m}`).join(' · ')}</b>
        <p>{malos.length
          ? malos.map(x => `${x.nombre}: pusiste ${x.cant}, pide ${x.antes ? `${x.antes} o ` : ''}${x.despues}`).join(' · ')
          : `Por ejemplo: ${[1, 2, 3].map(k => k * grupos[0].m).join(', ')}…`}</p>
      </div>}
    </div>
  );
}
