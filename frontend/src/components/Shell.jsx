import { S } from '../lib/store.js';
import { ICON, ROLES } from '../lib/constants.js';
import { NAV, badge } from '../lib/access.js';
import { bodName, cli } from '../lib/data.js';
import { go } from '../lib/ui.js';

export default function Shell({ c, a, onLogout, children }){
  const cur = S.view === 'cliente' ? 'clientes' : S.view === 'pedido' ? (S.back || 'pedidos') : S.view;
  return (
    <div className="shell">
      <aside className="side">
        <div className="brand"><span><span className="bn">Rizos Felices</span><span className="bs">Operaciones Colombia</span></span></div>
        <nav className="nav" aria-label="Secciones">
          {(NAV[c.rol] || []).map(([g, items], gi) => (
            <div key={gi} style={{ display: 'contents' }}>
              {g && <div className="grp">{g}</div>}
              {items.map(([v, t]) => { const n = badge(v, c); return (
                <button key={v} className={cur === v ? 'on' : ''} onClick={() => go(v)}>
                  <span className="lft"><span className="ni" aria-hidden="true">{ICON[v] || ''}</span><span>{t}</span></span>{n ? <span className="badge">{n}</span> : null}
                </button>); })}
            </div>
          ))}
        </nav>
        <div className="who">
          <b>{ROLES[a.rol]}</b>{a.bodegaId ? bodName(a.bodegaId) : ''}{a.clienteId ? (cli(a.clienteId)?.nombre || '') : ''}
          <button className="btn ghost sm" style={{ marginTop: 8 }} onClick={onLogout}>Cerrar sesión</button>
        </div>
      </aside>
      <main className="main" id="main">
        {children}
      </main>
    </div>
  );
}
