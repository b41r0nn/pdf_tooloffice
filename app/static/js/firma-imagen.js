/*
 * Firma desde una imagen (pestaña Editar, modo «Anotar, firmar y páginas»).
 *
 * La persona elige la foto o el escaneo de su firma, puede quitarle el fondo, compara
 * con el original y solo al pulsar «Insertar» la firma entra en el documento, como la
 * herramienta «Añadir imagen» del visor. El original nunca se toca: lo procesado es
 * un PNG nuevo con transparencia.
 *
 * Por qué no basta la pestaña «Imagen» del diálogo de firma de PDF.js: esa pestaña
 * reduce la foto a 512 px y la redibuja como un contorno siempre negro; aquí se
 * conserva el trazo y el color de la tinta.
 *
 * Todo va en una IIFE: los scripts de la página comparten el ámbito global y un
 * `const` repetido arriba tumbaría la página entera.
 */

(function () {
  'use strict';

  // ── Quitar el fondo: sin DOM, así se prueba con node (tests/test_firma_imagen_js.py) ──
  //
  // 1. Se estima el color del papel en cada punto: el máximo de luz por bloques (salta
  //    los trazos), filtrado por la mediana, suavizado e interpolado. Así una sombra o
  //    un papel con manchas son «papel» aunque sean oscuros.
  // 2. Cada píxel se divide por su papel: el papel vale ~1 y la tinta bastante menos.
  // 3. Entre CLARO y OSCURO la opacidad sube suave (bordes sin dientes); el color se
  //    «despega» del blanco para que los bordes no dejen un halo claro sobre fondo oscuro.
  // 4. Se recorta al trazo con un margen.
  const OSCURO = 0.55;   // por debajo de esta fracción del papel: tinta opaca
  const CLARO = 0.85;    // por encima: papel, transparente
  // Opacidad mínima para contar en el recorte: el grano de una esquina en sombra deja
  // motas de hasta ~40 que, con menos, estiraban el recorte hasta el borde de la foto.
  const ALFA_TRAZO = 64;

  function quitarFondo(datos, ancho, alto) {
    const n = ancho * alto;
    const color = new Float32Array(n * 3);   // compuesto sobre blanco
    const luz = new Float32Array(n);
    for (let i = 0; i < n; i++) {
      const a = datos[i * 4 + 3] / 255;
      for (let c = 0; c < 3; c++) color[i * 3 + c] = datos[i * 4 + c] * a + 255 * (1 - a);
      luz[i] = 0.299 * color[i * 3] + 0.587 * color[i * 3 + 1] + 0.114 * color[i * 3 + 2];
    }
    // El grano de la cámara inflaba el papel estimado y oscurecía cada punto de papel:
    // en la zona de sombra quedaban motas. Un suavizado leve lo calma sin borrar trazos.
    suavizar(luz, ancho, alto);

    // Papel por bloques: el más claro de cada bloque; luego la mediana de sus vecinos
    // 5×5, que descarta una franja de tinta de hasta dos bloques sin aclarar una sombra
    // (el máximo sí la aclaraba y dejaba papel a la vista), y una media para suavizar.
    const lado = Math.max(4, Math.round(Math.max(ancho, alto) / 40));
    const bw = Math.ceil(ancho / lado), bh = Math.ceil(alto / lado);
    let rejilla = new Float32Array(bw * bh);
    for (let y = 0; y < alto; y++) {
      for (let x = 0; x < ancho; x++) {
        const b = Math.floor(y / lado) * bw + Math.floor(x / lado);
        if (luz[y * ancho + x] > rejilla[b]) rejilla[b] = luz[y * ancho + x];
      }
    }
    rejilla = vecinos(rejilla, bw, bh, 2, true);
    rejilla = vecinos(rejilla, bw, bh, 1, false);

    const salida = new Uint8ClampedArray(n * 4);
    let x0 = ancho, y0 = alto, x1 = -1, y1 = -1;
    for (let y = 0; y < alto; y++) {
      const gy = Math.min(Math.max((y + 0.5) / lado - 0.5, 0), bh - 1);
      const ya = Math.floor(gy), yb = Math.min(ya + 1, bh - 1), fy = gy - ya;
      for (let x = 0; x < ancho; x++) {
        const gx = Math.min(Math.max((x + 0.5) / lado - 0.5, 0), bw - 1);
        const xa = Math.floor(gx), xb = Math.min(xa + 1, bw - 1), fx = gx - xa;
        const papel = Math.max(1,
          (rejilla[ya * bw + xa] * (1 - fx) + rejilla[ya * bw + xb] * fx) * (1 - fy) +
          (rejilla[yb * bw + xa] * (1 - fx) + rejilla[yb * bw + xb] * fx) * fy);
        const i = y * ancho + x;
        const t = Math.min(1, Math.max(0, (CLARO - Math.min(1, luz[i] / papel)) / (CLARO - OSCURO)));
        const alfa = Math.round(t * datos[i * 4 + 3]);
        if (alfa === 0) continue;
        for (let c = 0; c < 3; c++) {
          const normal = Math.min(255, color[i * 3 + c] * 255 / papel);
          salida[i * 4 + c] = 255 - (255 - normal) / t;   // despegar del blanco
        }
        salida[i * 4 + 3] = alfa;
        if (alfa >= ALFA_TRAZO) {
          if (x < x0) x0 = x;
          if (x > x1) x1 = x;
          if (y < y0) y0 = y;
          if (y > y1) y1 = y;
        }
      }
    }
    if (x1 < 0) return null;

    const margen = 2 + Math.round(Math.max(ancho, alto) * 0.02);
    x0 = Math.max(0, x0 - margen); y0 = Math.max(0, y0 - margen);
    x1 = Math.min(ancho - 1, x1 + margen); y1 = Math.min(alto - 1, y1 + margen);
    const ra = x1 - x0 + 1, rh = y1 - y0 + 1;
    const recorte = new Uint8ClampedArray(ra * rh * 4);
    for (let y = 0; y < rh; y++) {
      const desde = ((y + y0) * ancho + x0) * 4;
      recorte.set(salida.subarray(desde, desde + ra * 4), y * ra * 4);
    }
    return { datos: recorte, x: x0, y: y0, ancho: ra, alto: rh };
  }

  // Suavizado 1-2-1 en el sitio, por filas y luego por columnas: calma el grano casi
  // como una media 3×3 pero aclara menos los bordes de un trazo fino.
  function suavizar(v, ancho, alto) {
    const fila = new Float32Array(Math.max(ancho, alto));
    for (let y = 0; y < alto; y++) {
      for (let x = 0; x < ancho; x++) {
        const a = v[y * ancho + Math.max(0, x - 1)], c = v[y * ancho + Math.min(ancho - 1, x + 1)];
        fila[x] = (a + 2 * v[y * ancho + x] + c) / 4;
      }
      v.set(fila.subarray(0, ancho), y * ancho);
    }
    for (let x = 0; x < ancho; x++) {
      for (let y = 0; y < alto; y++) {
        const a = v[Math.max(0, y - 1) * ancho + x], c = v[Math.min(alto - 1, y + 1) * ancho + x];
        fila[y] = (a + 2 * v[y * ancho + x] + c) / 4;
      }
      for (let y = 0; y < alto; y++) v[y * ancho + x] = fila[y];
    }
  }

  // Ventana sobre la rejilla (radio 2 = 5×5, 1 = 3×3): la mediana o la media de los vecinos.
  function vecinos(rejilla, bw, bh, radio, mediana) {
    const nueva = new Float32Array(rejilla.length);
    const v = [];
    for (let y = 0; y < bh; y++) {
      for (let x = 0; x < bw; x++) {
        v.length = 0;
        for (let yy = Math.max(0, y - radio); yy <= Math.min(bh - 1, y + radio); yy++) {
          for (let xx = Math.max(0, x - radio); xx <= Math.min(bw - 1, x + radio); xx++) v.push(rejilla[yy * bw + xx]);
        }
        if (mediana) { v.sort((a, b) => a - b); nueva[y * bw + x] = v[v.length >> 1]; }
        else nueva[y * bw + x] = v.reduce((a, b) => a + b, 0) / v.length;
      }
    }
    return nueva;
  }

  if (typeof module !== 'undefined' && module.exports) {
    module.exports = { quitarFondo };
    return;   // en node no hay nada que cablear
  }

  // ── La parte de la página ──────────────────────────────────────
  // Los mismos formatos que acepta «Añadir imagen» del visor (SupportedImageMimeTypes
  // de PDF.js 6.4.299).
  const TIPOS = ['image/apng', 'image/avif', 'image/bmp', 'image/gif', 'image/jpeg',
    'image/png', 'image/svg+xml', 'image/webp', 'image/x-icon'];
  const LADO_MAXIMO = 2000;   // px: una foto de 4000×3000 se procesa reducida, sin colgar

  const $ = id => document.getElementById(id);
  const input = $('fi-input');
  const vista = $('fi-vista');
  const img = $('fi-img');
  const estado = $('fi-estado');
  const btnQuitar = $('fi-quitar');
  const btnOriginal = $('fi-original');
  const btnInsertar = $('fi-insertar');
  const iframe = $('ed-visor');
  if (!input || !iframe) return;

  input.accept = TIPOS.join(',');

  let original = null;     // el archivo elegido: no se modifica nunca
  let procesada = null;    // el PNG sin fondo, si se ha generado
  let mostrando = null;    // lo que se ve y lo que se insertaría
  let url = null;

  function avisar(texto) { estado.textContent = texto; }

  function mostrar(archivo) {
    mostrando = archivo;
    if (url) URL.revokeObjectURL(url);
    url = URL.createObjectURL(archivo);
    img.src = url;
    vista.hidden = false;
    const sinFondo = archivo === procesada;
    img.alt = sinFondo ? 'Vista previa de la firma sin fondo' : 'Vista previa de la imagen original';
    btnQuitar.disabled = sinFondo;
    btnOriginal.disabled = !sinFondo;
    btnInsertar.disabled = false;
  }

  function reiniciar() {
    original = procesada = mostrando = null;
    if (url) URL.revokeObjectURL(url);
    url = null;
    img.removeAttribute('src');
    vista.hidden = true;
    btnQuitar.disabled = btnOriginal.disabled = btnInsertar.disabled = true;
  }

  input.addEventListener('change', () => {
    const archivo = input.files && input.files[0];
    reiniciar();
    if (!archivo) { avisar(''); return; }
    if (!TIPOS.includes(archivo.type)) {
      avisar('Ese archivo no es una imagen que se pueda usar. Usa PNG, JPG, WebP, GIF, BMP, AVIF o SVG. '
        + 'Si la foto es del iPhone (HEIC), envíatela por correo o captura la pantalla para tenerla en JPG.');
      return;
    }
    original = archivo;
    mostrar(original);
    avisar('Imagen cargada. Pulsa «Quitar fondo» para dejar solo el trazo, o «Insertar» para usarla tal cual.');
  });

  function cargarImagen(archivo) {
    return new Promise((resolver, rechazar) => {
      const im = new Image();
      const u = URL.createObjectURL(archivo);
      im.onload = () => { URL.revokeObjectURL(u); resolver(im); };
      im.onerror = () => { URL.revokeObjectURL(u); rechazar(new Error('no se pudo abrir')); };
      im.src = u;
    });
  }

  btnQuitar.addEventListener('click', async () => {
    if (!original) return;
    if (procesada) { mostrar(procesada); return; }
    btnQuitar.disabled = true;
    avisar('Quitando el fondo…');
    try {
      const im = await cargarImagen(original);
      const w0 = im.naturalWidth || 512, h0 = im.naturalHeight || 512;
      const escala = Math.min(1, LADO_MAXIMO / Math.max(w0, h0));
      const w = Math.max(1, Math.round(w0 * escala)), h = Math.max(1, Math.round(h0 * escala));
      const lienzo = document.createElement('canvas');
      lienzo.width = w; lienzo.height = h;
      const ctx = lienzo.getContext('2d', { willReadFrequently: true });
      ctx.drawImage(im, 0, 0, w, h);
      // Ceder un fotograma para que se pinte «Quitando el fondo…» antes del cálculo.
      await new Promise(r => requestAnimationFrame(() => setTimeout(r, 0)));
      const res = quitarFondo(ctx.getImageData(0, 0, w, h).data, w, h);
      if (!res) {
        btnQuitar.disabled = false;
        avisar('No se encontró ningún trazo en la imagen. Prueba con una foto más cerca de la firma y con buena luz.');
        return;
      }
      lienzo.width = res.ancho; lienzo.height = res.alto;
      ctx.putImageData(new ImageData(res.datos, res.ancho, res.alto), 0, 0);
      const blob = await new Promise(r => lienzo.toBlob(r, 'image/png'));
      const base = original.name.replace(/\.[^.]+$/, '') || 'firma';
      procesada = new File([blob], `${base}-sin-fondo.png`, { type: 'image/png' });
      mostrar(procesada);
      avisar('Listo: el fondo es transparente (los cuadros grises). Si no te convence, pulsa «Ver original».');
    } catch (e) {
      btnQuitar.disabled = false;
      avisar('No se pudo leer esta imagen. Prueba a guardarla como PNG o JPG y vuelve a elegirla.');
    }
  });

  btnOriginal.addEventListener('click', () => {
    if (!original) return;
    mostrar(original);
    avisar('Mostrando la imagen original. «Insertar» la usará tal cual.');
  });

  // Se entrega al visor como si se soltara la imagen sobre él: PDF.js la convierte en
  // un elemento «imagen» en la página visible, que se puede mover y redimensionar.
  btnInsertar.addEventListener('click', () => {
    const win = iframe.contentWindow;
    const app = win && win.PDFViewerApplication;
    if (!mostrando || !app || !app.pdfDocument) {
      avisar('Abre primero un PDF en el editor.');
      return;
    }
    try {
      const dt = new win.DataTransfer();
      dt.items.add(new win.File([mostrando], mostrando.name, { type: mostrando.type }));
      win.document.dispatchEvent(new win.DragEvent('drop', { dataTransfer: dt, bubbles: true, cancelable: true }));
      avisar('Firma insertada en la página que estás viendo. Muévela y ajústala con las esquinas; '
        + 'luego pulsa «Guardar cambios».');
      iframe.focus();
    } catch (e) {
      avisar('No se pudo insertar la firma en el visor. Usa la herramienta «Añadir imagen» del visor.');
    }
  });

  reiniciar();
})();
