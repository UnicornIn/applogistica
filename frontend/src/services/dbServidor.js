/* Adaptador contra el servidor con la misma interfaz que dbLocal.js (§3.1):
     collection(c).onSnapshot(fn) / add(d)      doc('c/id').set(d) / update(d) / delete()

   - Los maestros llegan de GET /snapshot y se refrescan cada 30 s mientras haya
     pantallas suscritas, y enseguida después de cada escritura propia. El tiempo
     real por WebSocket llega en la fase 5.
   - Inventario (saldos, disponible y los últimos movimientos) llega de /inventario
     y se escribe con services/inventario.js. Las listas de precio llegan en el
     snapshot y se escriben con services/precios.js. Los pedidos más recientes
     llegan de /pedidos y se escriben con services/pedidos.js. Traslados y
     producciones llegan y se escriben con sus servicios. Devoluciones todavía no tiene
     endpoints: se entrega vacía y escribir en ella avisa con un error claro.
   - Aquí se traduce la forma de los datos entre la pantalla y el servidor, para no
     tocar las pantallas hasta que se rehagan sus formularios (§3.5). */
import { pedir, nuevaClave } from './api.js';

const SERVIDAS = ['config', 'productos', 'insumos', 'clientes', 'usuarios'];
// De solo lectura: se escriben con los endpoints de /inventario (services/inventario.js)
const INVENTARIO = ['saldos', 'disponible', 'movimientos'];
// De solo lectura: llegan en el snapshot y se escriben con services/precios.js
const PRECIOS = ['listasPrecio'];
// De solo lectura: los más recientes, de GET /pedidos; se escriben con services/pedidos.js
const PEDIDOS = ['pedidos'];
// De solo lectura: se escriben con services/traslados.js y services/produccion.js
const OPERACION = ['traslados', 'producciones'];
const PEDIDOS_RECIENTES = 600;
const ULTIMOS_MOVIMIENTOS = 500;
const REFRESCO_MS = 30000;
const META = ['id', 'version', 'creadoEn', 'actualizadoEn', 'creado'];
const DEL_SERVIDOR = { clientes: ['precios', 'identificadoresExternos', 'idLegado'], productos: ['identificadoresExternos', 'legado'], usuarios: ['esSuperadmin', 'ultimoAcceso', 'idLegado'] };

const cache = {};        // coleccion -> Map(id -> doc en forma de pantalla)
const subs = {};         // coleccion -> Set(fn)
let carga = null; let reloj = null;

const noDisponible = c => Object.assign(
  new Error(`El módulo de ${c} todavía no está conectado al servidor.`), { code: 'no_disponible' });

/* ── traducción servidor ⇄ pantalla ───────────────────────────────────── */

const ms = f => (f ? new Date(f).getTime() : 0);
const enMs = fechas => Object.fromEntries(Object.entries(fechas || {}).map(([k, v]) => [k, ms(v)]));

function aPantalla(c, d){
  if(c === 'saldos') return { ...d, bodega: d.bodegaId, desde: ms(d.desde) || Infinity };
  if(c === 'disponible') return { ...d, bodega: d.bodegaId };
  if(c === 'pedidos') return { ...d, bodega: d.bodegaId, creado: ms(d.creadoEn), fechas: enMs(d.fechas) };
  if(OPERACION.includes(c)) return { ...d, fechas: enMs(d.fechas), correcciones: (d.correcciones || []).map(x => ({ ...x, fecha: ms(x.fecha) })) };
  if(c === 'movimientos') return { ...d, bodega: d.bodegaId, fecha: ms(d.fecha), usuario: d.usuarioId };
  if(c === 'clientes') return { ...d, descuento: d.descuentoPct ?? 0 };
  if(c === 'usuarios') return {
    ...d,
    rol: d.esSuperadmin ? 'admin' : d.rolId,
    bodegaId: d.alcance?.bodegas?.[0] || '',
    clienteId: d.alcance?.clientes?.[0] || '',
  };
  return d;
}

function aServidor(c, d, actual){
  const o = {};
  for(const [k, v] of Object.entries(d)){
    if(META.includes(k) || (DEL_SERVIDOR[c] || []).includes(k)) continue;
    o[k] = v === '' ? null : v; // vacío en un formulario = sin dato
  }
  if(c === 'clientes'){
    if('descuento' in o){ o.descuentoPct = o.descuento ?? 0; delete o.descuento; }
  }
  if(c === 'usuarios'){
    if(!actual) throw Object.assign(new Error('Para crear un usuario hace falta su correo y nombre; el formulario nuevo llega con la administración de usuarios.'), { code: 'no_disponible' });
    const rol = o.rol ?? actual.rol;
    return {
      email: actual.email, nombre: actual.nombre,
      rolId: rol === 'admin' && actual.esSuperadmin ? actual.rolId : rol,
      etiqueta: o.etiqueta ?? actual.etiqueta ?? null,
      activo: o.activo ?? actual.activo,
      alcance: {
        bodegas: o.bodegaId ? [o.bodegaId] : rol === 'bodega' ? actual.alcance?.bodegas || [] : [],
        clientes: o.clienteId ? [o.clienteId] : rol === 'distribuidor' ? actual.alcance?.clientes || [] : [],
      },
      permisosExtra: actual.permisosExtra || [], permisosNegados: actual.permisosNegados || [],
    };
  }
  return o;
}

/* ── caché y suscripciones ────────────────────────────────────────────── */

const snap = c => ({ docs: [...(cache[c]?.values() || [])].map(d => ({ id: d.id, data: () => d })) });
const emitir = c => (subs[c] || []).forEach(f => f(snap(c)));
const guardar = (c, docs) => { cache[c] = new Map(docs.map(d => [d.id, aPantalla(c, d)])); emitir(c); };

/* Lo que el usuario no tiene permiso de ver llega vacío, no como error. */
const siPuede = p => p.then(r => r.items, e => { if(e.status === 403) return []; throw e; });

export async function refrescarInventario(){
  const [saldos, disponible, movimientos] = await Promise.all([
    siPuede(pedir('GET', '/inventario/saldos')),
    siPuede(pedir('GET', '/inventario/disponible')),
    siPuede(pedir('GET', `/inventario/movimientos?limite=${ULTIMOS_MOVIMIENTOS}`)),
  ]);
  guardar('saldos', saldos); guardar('disponible', disponible); guardar('movimientos', movimientos);
}

async function paginasDePedidos(filtro, tope){
  const docs = []; let antes = null;
  do{
    const q = new URLSearchParams({ ...filtro, limite: '200', ...(antes ? { antes } : {}) });
    const p = await pedir('GET', `/pedidos?${q}`);
    docs.push(...p.items); antes = p.siguiente;
  }while(antes && docs.length < tope);
  return { docs, hayMas: !!antes };
}

let faltanPedidos = false;
/* Verdadero si hay pedidos más viejos que los que se cargaron. */
export const hayMasPedidos = () => faltanPedidos;

export async function refrescarPedidos(){
  let docs = [];
  try{ const r = await paginasDePedidos({}, PEDIDOS_RECIENTES); docs = r.docs; faltanPedidos = r.hayMas; }
  catch(e){ if(e.status !== 403) throw e; }
  guardar('pedidos', docs);
}

/* Todos los pedidos de un cliente o de unas fechas (ms, incluidas), sin el tope de los recientes. */
export const historialPedidos = ({ clienteId, desde, hasta }) =>
  paginasDePedidos({
    ...(clienteId ? { clienteId } : {}),
    ...(Number.isFinite(desde) ? { desde: new Date(desde).toISOString() } : {}),
    ...(Number.isFinite(hasta) ? { hasta: new Date(hasta + 1).toISOString() } : {}),
  }, Infinity).then(r => r.docs.map(d => aPantalla('pedidos', d)));

export async function refrescarOperacion(){
  await Promise.all(OPERACION.map(async c => guardar(c, await siPuede(pedir('GET', `/${c}`)))));
}

async function cargarTodo(){
  const [s] = await Promise.all([pedir('GET', '/snapshot'), refrescarInventario(), refrescarPedidos(), refrescarOperacion()]);
  for(const c of [...SERVIDAS, ...PRECIOS]) guardar(c, s[c] || []);
}
/* Tras escribir por un endpoint de negocio (precios), para que las pantallas lo vean ya. */
export const refrescarMaestros = () => { carga = cargarTodo(); return carga; };
const asegurarCarga = () => (carga ||= cargarTodo().catch(e => { carga = null; throw e; }));

async function recargar(c){
  const docs = []; let despues = null;
  do{
    const q = new URLSearchParams({ limite: '500', ...(despues ? { despues } : {}) });
    const p = await pedir('GET', `/${c}?${q}`);
    docs.push(...p.items); despues = p.siguiente;
  }while(despues);
  guardar(c, docs);
}

function vigilar(){
  const activas = Object.values(subs).some(s => s.size);
  if(activas && !reloj) reloj = setInterval(() => cargarTodo().catch(() => {}), REFRESCO_MS);
  if(!activas && reloj){ clearInterval(reloj); reloj = null; carga = null; }
}

const separar = p => { const i = p.indexOf('/'); return [p.slice(0, i), p.slice(i + 1)]; };
const ruta = (c, id) => `/${c}/${encodeURIComponent(id)}`;

export const db = {
  collection: c => ({
    onSnapshot(ok){
      (subs[c] ||= new Set()).add(ok);
      vigilar();
      if(![...SERVIDAS, ...INVENTARIO, ...PRECIOS, ...PEDIDOS, ...OPERACION].includes(c)) queueMicrotask(() => ok({ docs: [] }));
      else asegurarCarga().then(() => ok(snap(c)), e => { console.error(e); ok({ docs: [] }); });
      return () => { subs[c].delete(ok); vigilar(); };
    },
    async add(d){
      if(!SERVIDAS.includes(c)) throw noDisponible(c);
      const nuevo = await pedir('POST', `/${c}`, { cuerpo: aServidor(c, d, null), cabeceras: { 'Idempotency-Key': nuevaClave() } });
      await recargar(c);
      return { id: nuevo.id };
    }
  }),
  doc: p => { const [c, id] = separar(p); return {
    /* set reemplaza el documento entero; si no existe, lo crea con ese id. */
    async set(d){
      if(!SERVIDAS.includes(c)) throw noDisponible(c);
      const actual = cache[c]?.get(id);
      if(actual) await pedir('PUT', ruta(c, id), { cuerpo: aServidor(c, d, actual), cabeceras: { 'If-Match': String(actual.version) } });
      else await pedir('POST', `/${c}`, { cuerpo: { ...aServidor(c, d, null), id }, cabeceras: { 'Idempotency-Key': nuevaClave() } });
      await recargar(c);
    },
    /* update escribe rutas con punto; falla con not_found si el documento no existe. */
    async update(d){
      if(!SERVIDAS.includes(c)) throw noDisponible(c);
      const actual = cache[c]?.get(id);
      const cambios = c === 'usuarios' ? aServidor(c, { ...actual, ...d }, actual) : aServidor(c, d, actual);
      const opciones = { cuerpo: cambios, cabeceras: actual ? { 'If-Match': String(actual.version) } : {} };
      await pedir(c === 'usuarios' ? 'PUT' : 'PATCH', ruta(c, id), opciones);
      await recargar(c);
    },
    async delete(){
      if(!SERVIDAS.includes(c)) throw noDisponible(c);
      await pedir('DELETE', ruta(c, id));
      await recargar(c);
    }
  }; }
};
