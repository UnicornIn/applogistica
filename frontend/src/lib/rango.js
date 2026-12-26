import { S, bump } from './store.js';
import { fd } from './format.js';

/* Rango de fechas de los filtros. Cada sección guarda el suyo: filtrar el Kardex no
   esconde nada en Pedidos. La ficha de cada cliente cuenta como una sección aparte. */
const TODO = { p: 'todo', d: '', h: '' };
const seccion = () => (S.view === 'cliente' ? `cliente:${S.param}` : S.view);
export const rangoActual = () => S.rangos[seccion()] || TODO;
export const ponerRango = r => { S.rangos[seccion()] = r; bump(); };

/* Límites en ms, ambos incluidos. Siempre caen en días completos de la hora local: si
   dependieran de la hora exacta cambiarían en cada render y el Kardex consultaría sin parar. */
export function rango(){
  const r = rangoActual(), n = new Date(), a = n.getFullYear(), m = n.getMonth(), d = n.getDate();
  const dia = (...x) => new Date(...x).getTime(), finHoy = dia(a, m, d + 1) - 1;
  switch(r.p){
    case 'hoy': return [dia(a, m, d), finHoy];
    case '7': return [dia(a, m, d - 6), finHoy];
    case 'mes': return [dia(a, m, 1), finHoy];
    case 'mesant': return [dia(a, m - 1, 1), dia(a, m, 1) - 1];
    case 'custom': {
      // Solo "Desde" es ese día; solo "Hasta" es todo lo anterior; al revés se toma lo que queda en medio
      const [x, y] = r.d && r.h ? [r.d, r.h].sort() : [r.d, r.h || r.d];
      return [x ? new Date(x + 'T00:00:00').getTime() : -Infinity, new Date(y + 'T23:59:59.999').getTime()];
    }
    default: return [-Infinity, Infinity];
  }
}
/* Lo que no tiene fecha solo sale cuando no se está filtrando. */
export const inR = ms => { const [a, b] = rango(); return ms ? ms >= a && ms <= b : a === -Infinity && b === Infinity; };

/* El rango en palabras, para que se sepa qué días se están viendo. */
export function rangoTexto(){
  const [a, b] = rango();
  if(b === Infinity) return '';
  if(a === -Infinity) return `Hasta el ${fd(b)}, incluido`;
  const r = rangoActual();
  if(r.d && !r.h) return `Solo el ${fd(a)}. Para ver más días, elige también Hasta.`;
  return fd(a) === fd(b) ? `Solo el ${fd(a)}` : `Del ${fd(a)} al ${fd(b)}, ambos incluidos`;
}
