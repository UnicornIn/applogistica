import { L, prodName, bodName } from '../../lib/data.js';
import { inR } from '../../lib/rango.js';
import { num, fd } from '../../lib/format.js';
import { Head, Table, Empty, Uname } from '../../components/ui.jsx';
import DateBar from '../../components/DateBar.jsx';
import { OP_EST } from './helpers.js';
import { openOp } from './OrdenDetalle.jsx';

const fecha = o => o.fechas?.liberada || o.fechas?.rechazada || 0;
const fila = o => ({ className: 'click', tabIndex: 0, onClick: () => openOp(o.id), onKeyDown: e => { if(e.key === 'Enter' || e.key === ' '){ e.preventDefault(); openOp(o.id); } } });

export default function Calidad(){
  const O = L('producciones');
  const cola = O.filter(o => o.estado === 'por_liberar').sort((a, b) => (a.fechas?.planeada || 0) - (b.fechas?.planeada || 0));
  const hist = O.filter(o => ['liberada', 'rechazada'].includes(o.estado) && inR(fecha(o))).sort((a, b) => fecha(b) - fecha(a));
  return (<>
    <Head t="Liberación de lotes" sub="Registra cuántas unidades salieron de cada orden. Solo esas entran al inventario y se pueden vender." />
    {cola.length ? <Table heads={['Orden', 'Producto', 'Bodega', 'Lote', ['Planeado', 'r'], '']}
      rows={cola.map(o => (
        <tr key={o.id} {...fila(o)}>
          <td className="nowrap"><b>{o.id}</b><div className="sub">{fd(o.fechas?.planeada)}</div></td><td>{prodName(o.sku)}</td><td>{bodName(o.bodegaId)}</td><td>{o.lote}</td><td className="r">{num(o.cantidad)}</td>
          <td><button className="btn sm pk" onClick={e => { e.stopPropagation(); openOp(o.id); }}>Registrar</button></td>
        </tr>))} />
      : <Empty>No hay lotes esperando liberación.</Empty>}
    <h3>Historial</h3>
    <DateBar label="Fecha de revisión" />
    {hist.length ? <Table heads={['Lote', 'Producto', 'Bodega', ['Planeado', 'r'], ['Salieron', 'r'], 'Resultado', 'Fecha', 'Por']}
      rows={hist.map(o => (
        <tr key={o.id} {...fila(o)}>
          <td>{o.lote}</td><td>{prodName(o.sku)}</td><td>{bodName(o.bodegaId)}</td><td className="r">{num(o.cantidad)}</td>
          <td className="r">{o.estado === 'liberada' ? <b>{num(o.cantidadLiberada)}</b> : '—'}{o.correcciones?.length > 0 && <div className="sub">corregido</div>}</td>
          <td><span className={'chip ' + (o.estado === 'liberada' ? 'pk' : 'ol')}>{OP_EST[o.estado]}</span></td>
          <td>{fd(fecha(o))}</td><td><Uname id={o.liberadoPor} /></td>
        </tr>))} />
      : <Empty>No hay lotes revisados en estas fechas.</Empty>}
  </>);
}
