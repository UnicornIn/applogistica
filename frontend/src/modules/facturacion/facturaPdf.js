/* PDF de la factura con texto real (se puede buscar y copiar), no una foto de la pantalla.
   Las librerías pesan: se cargan solo al descargar. */
import { N, money, fd, fdt } from '../../lib/format.js';

const FORMA = { contado: 'Contado', credito: 'Crédito' };
const TINTA = [55, 53, 47], SUAVE = [111, 119, 128], LINEA = [215, 226, 236], CIELO = [234, 243, 250];
const ts = iso => (iso ? Date.parse(iso) : null);
/* La fuente del PDF solo tiene caracteres latinos: los espacios finos que ponen las fechas
   y los precios en español saldrían como símbolos raros. */
const t = v => String(v ?? '').replace(/[\u00a0\u2000-\u200a\u202f]/g, ' ').replace(/[\u2018\u2019]/g, "'").replace(/[\u201c\u201d]/g, '"');

export const documentoCliente = cl =>
  [cl.tipoDocumento, cl.nit && (cl.digitoVerificacion ? `${cl.nit}-${cl.digitoVerificacion}` : cl.nit)].filter(Boolean).join(' ');

export async function facturaPdf(f){
  const [{ jsPDF }, { default: autoTable }] = await Promise.all([import('jspdf'), import('jspdf-autotable')]);
  const pdf = new jsPDF({ unit: 'mm', format: 'letter' });
  const W = pdf.internal.pageSize.getWidth(), H = pdf.internal.pageSize.getHeight(), M = 16, der = W - M;
  const m = f.moneda, cl = f.cliente || {}, em = f.emisor || {};
  const texto = (s, x, y, { tam = 9.5, negrita = false, color = TINTA, ...op } = {}) => {
    pdf.setFont('helvetica', negrita ? 'bold' : 'normal').setFontSize(tam).setTextColor(...color);
    const l = Array.isArray(s) ? s : [t(s)];
    pdf.text(l, x, y, op);
    return y + (l.length - 1) * tam * 0.4;
  };
  const partir = (s, ancho, tam = 9.5, negrita = false) => { pdf.setFont('helvetica', negrita ? 'bold' : 'normal').setFontSize(tam); return pdf.splitTextToSize(t(s), ancho); };

  // Emisor a la izquierda, número a la derecha
  let y = texto(partir(em.razonSocial || 'Rizos Felices', 105, 15, true), M, 22, { tam: 15, negrita: true });
  for(const s of [em.nit && `NIT ${em.nit}`, [em.direccion, em.ciudad].filter(Boolean).join(', '), [em.telefono, em.email].filter(Boolean).join(' · ')].filter(Boolean))
    y = texto(partir(s, 105), M, y + 5, { color: SUAVE });
  texto('Factura de venta', der, 17, { color: SUAVE, align: 'right' });
  texto(f.id, der, 24, { tam: 16, negrita: true, align: 'right' });
  let yd = 24;
  if(f.siigo?.numero) yd = texto(`Siigo: ${f.siigo.numero}`, der, yd + 5.5, { align: 'right' });
  if(f.siigo?.cufe) yd = texto(partir(`CUFE ${f.siigo.cufe}`, 70, 7), der, yd + 4.5, { tam: 7, color: SUAVE, align: 'right' });
  if(f.estado !== 'vigente'){
    yd = texto('ANULADA', der, yd + 7, { tam: 13, negrita: true, color: [200, 50, 50], align: 'right' });
    if(f.anulacion?.motivo) yd = texto(partir(f.anulacion.motivo, 70, 8), der, yd + 4.5, { tam: 8, color: SUAVE, align: 'right' });
  }
  y = Math.max(y, yd) + 8;

  // Datos del cliente y de la factura, en dos columnas
  const pares = [
    ['Cliente', cl.razonSocial || cl.nombre], ['Documento', documentoCliente(cl)],
    ['Dirección', [cl.direccion, cl.ciudad].filter(Boolean).join(', ')], ['Correo de facturación', cl.emailFacturacion || cl.email],
    ['Fecha', fd(ts(f.fecha))], ['Vence', fd(ts(f.fechaVencimiento))],
    ['Forma de pago', (FORMA[f.formaPago] || f.formaPago) + (f.plazoDias ? ` a ${f.plazoDias} días` : '')], ['Pedido', f.pedidoId],
  ];
  const col = (der - M) / 2, celda = ([a, b]) => ({ a, l: partir(b || '—', col - 8, 9.5, true) });
  for(let i = 0; i < pares.length; i += 2){
    const fila = pares.slice(i, i + 2).map(celda);
    fila.forEach((c, k) => { texto(c.a, M + k * col, y, { tam: 8, color: SUAVE }); texto(c.l, M + k * col, y + 4.5, { negrita: true }); });
    y += 7 + Math.max(...fila.map(c => c.l.length)) * 4;
  }

  const r = { halign: 'right' };
  const titulos = ['Código', 'Descripción', 'Cantidad', `Precio (${m})`, 'IVA', 'Valor IVA', 'Total'];
  const filas = f.items.map(i => [i.codigo, i.descripcion, i.cant, money(i.precio, m), `${N(i.ivaPct)}%`, money(i.impuestoLinea, m), money(i.totalLinea, m)].map(t));
  // Las columnas de números miden lo que ocupa su valor más largo: si algo se parte en dos líneas es el nombre
  pdf.setFont('helvetica', 'normal').setFontSize(8.5);
  const ancho = k => ({ ...r, cellWidth: Math.max(...[titulos, ...filas].map(x => pdf.getTextWidth(x[k]))) + 5 });
  autoTable(pdf, {
    startY: y + 1, margin: { left: M, right: M, top: 18, bottom: 20 }, theme: 'plain', rowPageBreak: 'avoid', showFoot: 'lastPage',
    styles: { font: 'helvetica', fontSize: 8.5, textColor: TINTA, cellPadding: { top: 2.4, bottom: 2.4, left: 2, right: 2 }, lineColor: LINEA, lineWidth: { bottom: 0.2 } },
    headStyles: { fillColor: CIELO, textColor: SUAVE, fontStyle: 'normal', fontSize: 8 },
    footStyles: { fontStyle: 'normal', lineWidth: 0, fontSize: 9.5 },
    columnStyles: { 0: { cellWidth: 20 }, 2: ancho(2), 3: ancho(3), 4: ancho(4), 5: ancho(5), 6: ancho(6) },
    head: [titulos.map((h, i) => ({ content: h, styles: i > 1 ? r : {} }))],
    body: filas,
    foot: [['Subtotal', f.subtotal], ['IVA', f.impuestos], ['Total a pagar', f.total]].map(([a, v], i) => {
      const styles = { ...r, ...(i === 2 ? { fontStyle: 'bold', fontSize: 11.5 } : {}) };
      return [{ content: a, colSpan: 5, styles }, { content: t(money(v, m)), colSpan: 2, styles }];
    }),
  });

  y = pdf.lastAutoTable.finalY + 8;
  const pie = `Generada el ${fdt(ts(f.creadaEn))} por ${f.creadoPorNombre || '—'}.` + (f.siigo?.estado !== 'emitida' ? ' Documento interno: la factura electrónica válida ante la DIAN es la que emite Siigo.' : '');
  for(const [s, tam, color] of [f.observaciones && [`Observaciones: ${f.observaciones}`, 9, TINTA], [pie, 8, SUAVE]].filter(Boolean)){
    const l = partir(s, der - M, tam), alto = l.length * tam * 0.4;
    if(y + alto > H - 18){ pdf.addPage(); y = 20; }
    y = texto(l, M, y, { tam, color }) + 6;
  }
  const n = pdf.getNumberOfPages();
  if(n > 1) for(let i = 1; i <= n; i++){ pdf.setPage(i); texto(`${f.id} · Página ${i} de ${n}`, der, H - 10, { tam: 8, color: SUAVE, align: 'right' }); }
  pdf.setProperties({ title: `Factura ${f.id}` });
  return pdf;
}

export const descargarFactura = async f => (await facturaPdf(f)).save(`Factura ${f.id}.pdf`);
