export const esc = v => String(v ?? '').replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
import { cfg } from './data.js';
/* Dinero siempre con su moneda: la escala sale de config.monedas (COP 0, USD 2), no del código.
   Sin moneda se asume la del PVP, que es como lo usaban las pantallas viejas. */
const FMT = {};
export const escala = moneda => cfg().monedas?.[moneda]?.escala ?? (moneda === 'COP' ? 0 : 2);
export const money = (n, moneda = cfg().monedaPvp || 'COP') => {
  const e = escala(moneda), k = moneda + e;
  FMT[k] ||= new Intl.NumberFormat('es-CO', { style: 'currency', currency: moneda, minimumFractionDigits: e, maximumFractionDigits: e });
  return FMT[k].format(Number(n) || 0);
};
export const NF = new Intl.NumberFormat('es-CO',{maximumFractionDigits:2});
export const num = n => NF.format(Number(n)||0);
export const DAY = 864e5;
export const fd = ms => ms ? new Date(ms).toLocaleDateString('es-CO',{day:'2-digit',month:'short',year:'numeric'}) : '—';
export const fdt = ms => ms ? new Date(ms).toLocaleString('es-CO',{day:'2-digit',month:'short',year:'numeric',hour:'2-digit',minute:'2-digit'}) : '—';
export const ymd = () => toDI(Date.now()).slice(2).replace(/-/g,''); // día local, no UTC
export const rid = p => `${p}-${ymd()}-${Math.random().toString(36).slice(2,6).toUpperCase()}`;
export const safeId = s => { let x = String(s||'').trim().replace(/[^A-Za-z0-9_\-.~:@+]/g,'-').slice(0,150); if(!x || x==='.' || x==='..') x = 'id'+Date.now(); return x; };
export const toDI = ms => { const d=new Date(ms); return `${d.getFullYear()}-${String(d.getMonth()+1).padStart(2,'0')}-${String(d.getDate()).padStart(2,'0')}`; };
export const fromDI = s => s ? new Date(s+'T12:00:00').getTime() : null;
/* Vigencias de un día completo: "desde" empieza a las 00:00 y "hasta" incluye ese día entero. */
export const inicioDia = s => s ? new Date(s+'T00:00:00').toISOString() : null;
export const finDia = s => { if(!s) return null; const d = new Date(s+'T00:00:00'); d.setDate(d.getDate()+1); return d.toISOString(); };
export const N = v => { const n = Number(String(v??'').replace(',','.')); return isFinite(n) ? n : 0; };
