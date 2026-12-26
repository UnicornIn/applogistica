import { useState } from 'react';
import { PRESETS } from '../lib/constants.js';
import { rangoActual, ponerRango, rangoTexto } from '../lib/rango.js';

/* Mientras se escribe el año, el navegador entrega fechas como 0002-12-24. Esas se
   muestran pero no filtran hasta que el año esté completo. */
function Fecha({ label, valor, onFecha }){
  const [aMedias, setAMedias] = useState(null);
  const cambiar = v => { if(v && Number(v.slice(0, 4)) < 2000) setAMedias(v); else { setAMedias(null); onFecha(v); } };
  return <label className="mini">{label} <input type="date" max="9999-12-31" value={aMedias ?? valor} onChange={e => cambiar(e.target.value)} onBlur={() => setAMedias(null)} /></label>;
}

/* Filtro de fechas: presets + desde/hasta, y debajo los días que se están viendo. */
export default function DateBar({ label = 'Fecha' }){
  const r = rangoActual(), custom = r.p === 'custom', d = custom ? r.d : '', h = custom ? r.h : '';
  const poner = (d, h) => ponerRango(d || h ? { p: 'custom', d, h } : { p: 'todo', d: '', h: '' });
  // Un campo no toca al otro: al teclear pasan fechas intermedias (01 antes de 12)
  const texto = rangoTexto();
  return (
    <div className="bar datebar" role="group" aria-label="Filtro de fechas">
      <span className="sub">{label}</span>
      <div className="seg">
        {PRESETS.map(([k, t]) => <button key={k} className={r.p === k ? 'on' : ''} aria-pressed={r.p === k} onClick={() => ponerRango({ p: k, d: '', h: '' })}>{t}</button>)}
      </div>
      <Fecha label="Desde" valor={d} onFecha={v => poner(v, h)} />
      <Fecha label="Hasta" valor={h} onFecha={v => poner(d, v)} />
      {texto && <span className="sub rango" role="status">{texto}</span>}
    </div>
  );
}
