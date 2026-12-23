/* Cola de bodega: pedidos por preparar y despachar, el más antiguo primero, y los
   despachados en camino (la entrega la confirman administración o el distribuidor).
   El despacho por lote se hace en el detalle. */
import { L, cli, bodName } from '../../lib/data.js';
import { ACTIVE, EST } from '../../lib/constants.js';
import { fdt } from '../../lib/format.js';
import { openPedido } from '../../lib/ui.js';
import { Head, Table, Empty, EstChip } from '../../components/ui.jsx';

function Cola({ list, fecha }){
  return <Table heads={['Pedido', 'Cliente', 'Fecha', ['Referencias', 'r'], ['Unidades', 'r'], 'Estado', 'Bodega']}
    rows={list.map(p => (
      <tr key={p.id} className="click" tabIndex={0} onClick={() => openPedido(p.id)} onKeyDown={e => { if(e.key === 'Enter' || e.key === ' '){ e.preventDefault(); openPedido(p.id); } }}>
        <td className="nowrap"><b>{p.id}</b></td><td>{cli(p.clienteId)?.nombre || p.clienteNombre || '—'}</td><td className="nowrap">{fdt(p.fechas?.[fecha])}</td>
        <td className="r">{(p.items || []).length}</td><td className="r">{(p.items || []).reduce((s, i) => s + (i.cant || 0), 0)}</td>
        <td><EstChip e={p.estado} /></td><td>{bodName(p.bodega)}</td>
      </tr>))} />;
}

export default function Preparar({ c }){
  const mia = p => !c.bodegaId || p.bodega === c.bodegaId;
  const P = L('pedidos').filter(mia);
  const porDespachar = P.filter(p => ACTIVE.includes(p.estado)).sort((a, b) => (a.fechas?.recibido || 0) - (b.fechas?.recibido || 0));
  const porEntregar = P.filter(p => p.estado === 'despachado').sort((a, b) => (a.fechas?.despachado || 0) - (b.fechas?.despachado || 0));
  return (<>
    <Head t="Pedidos por despachar" sub={c.bodegaId ? `Bodega ${bodName(c.bodegaId)}. El más antiguo primero.` : 'Todas las bodegas. El más antiguo primero.'} />
    {porDespachar.length ? <Cola list={porDespachar} fecha="recibido" /> : <Empty>No hay pedidos esperando despacho.</Empty>}
    <h3>En camino</h3>
    <p className="sub">Despachados. La entrega la confirman administración o el distribuidor.</p>
    {porEntregar.length ? <Cola list={porEntregar} fecha="despachado" /> : <Empty>Nada en camino.</Empty>}
  </>);
}
