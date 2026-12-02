"""
services.py — Lógica de procesamiento PDF
Librerías: PyMuPDF, pdf2docx, python-docx, openpyxl, reportlab y Pillow.
PDF → Excel está en conversion_excel.py (PyMuPDF + Camelot + OCR).

Conversión Office → PDF: si LibreOffice está instalado (o SOFFICE_PATH apunta
a él) se usa en modo headless, que conserva tablas, estilos y saltos de
página. Si no, se usa un renderizado básico con reportlab.
"""

import io
import logging
import math
import os
import pathlib
import re
import shutil
import subprocess
import sys
import tempfile
import zipfile
from xml.sax.saxutils import escape

import pymupdf as fitz  # PyMuPDF
import openpyxl
from docx import Document
from docx.table import Table as DocxTable
from pdf2docx import Converter

from .conversion_excel import es_escaneada, extraer_contenido, ruta_tessdata
from .conversion_excel import pdf_a_xlsx  # noqa: F401  (PDF → Excel vive en su propio módulo)
from PIL import Image, ImageOps, ImageSequence
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4, landscape
from reportlab.lib.styles import getSampleStyleSheet
from reportlab.platypus import Image as RLImage
from reportlab.platypus import PageBreak, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

try:
    import magic
except Exception:  # pragma: no cover - dependencia opcional
    magic = None

log = logging.getLogger(__name__)

NIVELES_COMPRESION = ('baja', 'media', 'alta', 'ultra')
MODOS_DIVISION = ('todas', 'pares', 'impares')
MAX_ARCHIVOS_DIVISION = 500
MAX_RESULTADOS_BUSQUEDA = 500
MAX_TEXTO_GRUPOS = 10_000
# Caracteres que se recortan alrededor de cada trozo del texto de grupos: la unión de lo que
# recortan str.strip() de Python y trim() de JavaScript, más el BOM (U+FEFF) que llega al
# pegar desde Excel o el bloc de notas. Tiene que ir en pareja con ESPACIOS_GRUPOS de
# app/static/js/grupos.js: si difieren, el navegador y el servidor no aceptarían lo mismo.
_ESPACIOS_GRUPOS = (
    '\t\n\x0b\x0c\r\x1c\x1d\x1e\x1f \x85\xa0\U00001680'
    '\U00002000\U00002001\U00002002\U00002003\U00002004\U00002005\U00002006\U00002007\U00002008\U00002009\U0000200a'
    '\U00002028\U00002029\U0000202f\U0000205f\U00003000\U0000feff'
)

# ── Validación ────────────────────────────────────────────────────

def validar_pdf(ruta_pdf):
    """
    Valida que el archivo sea un PDF legible.
    Retorna (es_valido, mensaje_error)
    """
    if magic:
        try:
            mime = magic.from_file(ruta_pdf, mime=True)
            if mime not in ('application/pdf', 'application/x-pdf'):
                return False, f'MIME type inválido: {mime}'
        except Exception:
            pass  # Continuar sin magic si falla

    # La especificación admite basura antes del header dentro del primer KB.
    with open(ruta_pdf, 'rb') as f:
        if b'%PDF-' not in f.read(1024):
            return False, 'Archivo no es un PDF válido (header inválido)'

    try:
        with fitz.open(ruta_pdf) as doc:
            if not doc.is_pdf:
                return False, 'Archivo no es un PDF válido'
            if doc.page_count == 0 and not doc.needs_pass:
                return False, 'PDF no contiene páginas'
    except Exception:
        return False, 'El PDF está dañado o no se puede leer'
    return True, ''


_PARTE_OFFICE = {'docx': 'word/document.xml', 'xlsx': 'xl/workbook.xml'}


def validar_mime_type(ruta_archivo, tipo_esperado):
    """
    Valida el tipo real del archivo.
    tipo_esperado puede ser: 'pdf', 'docx', 'xlsx'
    Retorna (es_valido, mensaje_error)

    DOCX/XLSX se validan por su estructura (paquete ZIP con la parte principal):
    libmagic identifica como application/zip u octet-stream muchos archivos
    válidos generados por programas distintos a Office.
    """
    if tipo_esperado in _PARTE_OFFICE:
        try:
            with zipfile.ZipFile(ruta_archivo) as zf:
                nombres = set(zf.namelist())
        except (zipfile.BadZipFile, OSError):
            return False, f'El archivo no es un .{tipo_esperado} válido'
        if '[Content_Types].xml' not in nombres or _PARTE_OFFICE[tipo_esperado] not in nombres:
            return False, f'El archivo no es un .{tipo_esperado} válido'
        return True, ''

    if tipo_esperado != 'pdf' or not magic:
        return True, ''  # Sin magic, validar_pdf() revisa header y estructura

    try:
        mime = magic.from_file(ruta_archivo, mime=True)
        if mime not in ('application/pdf', 'application/x-pdf'):
            return False, f'MIME type inválido. Esperado: pdf, encontrado: {mime}'
        return True, ''
    except Exception:
        return True, ''  # Si falla magic, aceptar

# ── Utilidades ────────────────────────────────────────────────────

def abrir_pdf(ruta, contrasena=''):
    """Abre un PDF y, si está cifrado, lo desbloquea con la contraseña."""
    doc = fitz.open(ruta)
    if doc.needs_pass and not (contrasena and doc.authenticate(contrasena)):
        doc.close()
        raise ValueError('El archivo PDF está cifrado: ingresa la contraseña correcta para procesarlo')
    return doc


def contar_paginas(ruta_pdf, contrasena=''):
    es_valido, msg_error = validar_pdf(ruta_pdf)
    if not es_valido:
        raise ValueError(msg_error)
    with abrir_pdf(ruta_pdf, contrasena) as doc:
        return doc.page_count


def _guardar(doc, **extra):
    return doc.tobytes(garbage=3, deflate=True, **extra)


# ── Unión ─────────────────────────────────────────────────────────

def unir_pdfs(rutas, contrasena=''):
    for ruta in rutas:
        es_valido, msg_error = validar_pdf(ruta)
        if not es_valido:
            raise ValueError(f'PDF inválido: {msg_error}')

    with fitz.open() as salida:
        for ruta in rutas:
            with abrir_pdf(ruta, contrasena) as src:
                salida.insert_pdf(src)
        return _guardar(salida)


# ── División ──────────────────────────────────────────────────────

def dividir_pdf(ruta, inicio, fin):
    with abrir_pdf(ruta) as src:
        total = src.page_count
        inicio = max(1, inicio)
        fin = min(fin, total)
        if inicio > fin:
            raise ValueError(f'Rango inválido: {inicio}-{fin} (total {total} páginas)')
        with fitz.open() as salida:
            salida.insert_pdf(src, from_page=inicio - 1, to_page=fin - 1)
            return _guardar(salida)


def dividir_pdf_por_modo(ruta, modo):
    if modo not in MODOS_DIVISION:
        raise ValueError('Modo de división no soportado. Opciones: '
                         f'rango, {", ".join(MODOS_DIVISION)}, cada, personalizado')

    with abrir_pdf(ruta) as src:
        total = src.page_count
        if total == 0:
            raise ValueError('El PDF no contiene páginas')

        if modo == 'todas':
            ancho = len(str(total))
            out = io.BytesIO()
            with zipfile.ZipFile(out, 'w', compression=zipfile.ZIP_DEFLATED) as zf:
                for i in range(total):
                    with fitz.open() as pagina:
                        pagina.insert_pdf(src, from_page=i, to_page=i)
                        zf.writestr(f'pagina_{i + 1:0{ancho}d}.pdf', _guardar(pagina))
            return out.getvalue(), 'zip'

        resto = 0 if modo == 'pares' else 1
        indices = [i for i in range(total) if (i + 1) % 2 == resto]
        if not indices:
            raise ValueError('No hay páginas para el modo seleccionado')
        src.select(indices)
        return _guardar(src), 'pdf'


def analizar_grupos(texto, total):
    """
    Convierte '1-2,3-5,6' en [(1, 2), (3, 5), (6, 6)] (páginas desde 1, ambas incluidas,
    en el orden escrito). Se pueden dejar páginas fuera y escribir los grupos en cualquier
    orden, pero una página no puede estar en dos grupos.
    Lanza ValueError con un mensaje pensado para quien lo lee en pantalla.
    """
    if len(texto) > MAX_TEXTO_GRUPOS:
        raise ValueError('El texto de los grupos es demasiado largo.')

    trozos = [t.strip(_ESPACIOS_GRUPOS) for t in texto.split(',')]
    trozos = [t for t in trozos if t]
    if not trozos:
        raise ValueError('Escribe al menos un grupo de páginas, por ejemplo 1-2,3-5,6.')

    grupos = []
    for trozo in trozos:
        m = re.fullmatch(r'([0-9]{1,6})(?:-([0-9]{1,6}))?', trozo)
        if not m:
            visto = trozo if len(trozo) <= 40 else trozo[:40] + '…'
            raise ValueError(f'«{visto}» no es un grupo válido; escribe un número o un tramo como 3-5.')
        inicio = int(m.group(1))
        fin = int(m.group(2)) if m.group(2) else inicio
        grupos.append((inicio, fin))

    for inicio, fin in grupos:
        for pagina in (inicio, fin):
            if pagina < 1 or pagina > total:
                raise ValueError(f'La página {pagina} no existe; el documento tiene de la 1 a la {total}.')

    for inicio, fin in grupos:
        if inicio > fin:
            raise ValueError(f'El grupo {inicio}-{fin} está al revés: la página inicial es mayor que la final.')

    if len(grupos) > MAX_ARCHIVOS_DIVISION:
        raise ValueError(f'Hay {len(grupos)} grupos, más de los {MAX_ARCHIVOS_DIVISION} permitidos.')

    usadas = set()
    for inicio, fin in grupos:
        for pagina in range(inicio, fin + 1):
            if pagina in usadas:
                raise ValueError(f'La página {pagina} está en más de un grupo.')
            usadas.add(pagina)

    return grupos


def grupos_por_bloques(total, paginas_por_archivo):
    """Parte `total` páginas en bloques de `paginas_por_archivo`; el último puede quedar más corto."""
    if paginas_por_archivo < 1:
        raise ValueError('Las páginas por archivo deben ser al menos 1.')

    cantidad = -(-total // paginas_por_archivo)  # división hacia arriba
    if cantidad > MAX_ARCHIVOS_DIVISION:
        raise ValueError(
            f'Saldrían {cantidad} archivos, más de los {MAX_ARCHIVOS_DIVISION} permitidos. '
            'Usa «Cada página por separado».'
        )

    return [
        (inicio, min(inicio + paginas_por_archivo - 1, total))
        for inicio in range(1, total + 1, paginas_por_archivo)
    ]


_RE_CONTROL_NOMBRE = re.compile(r'[\x00-\x1f\x7f]')


def _nombre_en_zip(nombre, numero):
    """Nombre seguro para una entrada del ZIP: sin ruta ni controles y acotado.

    Conserva la extensión que traiga (una tanda de Convertir entrega .xlsx o .docx,
    y renombrarlos a .pdf dejaría archivos que no abren), y tildes y ñ a propósito:
    `zipfile` las guarda en UTF-8 y quien abre el ZIP ve el nombre que escaneó.
    """
    base = os.path.basename((nombre or '').replace('\\', '/'))
    base = _RE_CONTROL_NOMBRE.sub('', base).strip()
    raiz, punto, ext = base.rpartition('.')
    if not punto:
        raiz, ext = base, 'pdf'
    raiz = raiz[:120].strip() or f'documento_{numero}'
    return f'{raiz}.{ext.lower()[:8] or "pdf"}'


def empaquetar_en_zip(archivos):
    """ZIP con los PDF dados, en el orden recibido. `archivos`: [(nombre, datos)].

    **No recomprime** (`ZIP_STORED`): los PDF llegan ya comprimidos, deflate no les
    quita nada y, sobre todo, así el peso del ZIP es la suma de sus archivos. Eso es
    lo que permite partir una tanda en partes que caben en el correo sin adivinar.
    """
    if not archivos:
        raise ValueError('No hay ningún archivo para empaquetar')

    out = io.BytesIO()
    tomados = set()
    with zipfile.ZipFile(out, 'w', compression=zipfile.ZIP_STORED) as zf:
        for numero, (nombre, datos) in enumerate(archivos, start=1):
            final = _nombre_en_zip(nombre, numero)
            if final in tomados:
                # Dos "factura.pdf" en la misma tanda: numerar en vez de perder uno.
                raiz, _, ext = final.rpartition('.')
                copia = 2
                while f'{raiz}_{copia}.{ext}' in tomados:
                    copia += 1
                final = f'{raiz}_{copia}.{ext}'
            tomados.add(final)
            zf.writestr(final, datos)
    return out.getvalue()


def dividir_por_grupos(ruta, grupos, base='documento'):
    """ZIP con un PDF por grupo (inicio, fin; páginas desde 1, ambas incluidas), en el orden dado."""
    if not grupos:
        raise ValueError('No hay páginas para dividir')

    ancho = max(2, len(str(len(grupos))))
    out = io.BytesIO()
    with abrir_pdf(ruta) as src, zipfile.ZipFile(out, 'w', compression=zipfile.ZIP_DEFLATED) as zf:
        for numero, (inicio, fin) in enumerate(grupos, start=1):
            with fitz.open() as salida:
                salida.insert_pdf(src, from_page=inicio - 1, to_page=fin - 1)
                zf.writestr(f'{base}_{numero:0{ancho}d}.pdf', _guardar(salida))
    return out.getvalue()


# ── Conversión ────────────────────────────────────────────────────

def _imagen_a_rgb(img):
    """Convierte a RGB; la transparencia se compone sobre fondo blanco (no negro)."""
    if img.mode in ('RGBA', 'LA') or (img.mode == 'P' and 'transparency' in img.info):
        img = img.convert('RGBA')
        fondo = Image.new('RGB', img.size, (255, 255, 255))
        fondo.paste(img, mask=img.getchannel('A'))
        return fondo
    if img.mode != 'RGB':
        return img.convert('RGB')
    return img


def convertir_imagenes_a_pdf(archivos: list) -> bytes:
    """Cada imagen (o cada página de un TIFF multipágina) va a una página A4 centrada."""
    A4_W, A4_H = fitz.paper_size('a4')

    with fitz.open() as doc:
        for archivo in archivos:
            try:
                img = Image.open(archivo)
                frames = [frame.copy() for frame in ImageSequence.Iterator(img)]
            except Exception as e:
                log.warning('Imagen ilegible %s: %s', os.path.basename(archivo), e)
                continue

            for frame in frames:
                try:
                    frame = _imagen_a_rgb(ImageOps.exif_transpose(frame))
                except Exception as e:
                    log.warning('No se pudo procesar %s: %s', os.path.basename(archivo), e)
                    continue

                # Orientación de la página según la imagen
                target_w, target_h = (A4_H, A4_W) if frame.width > frame.height else (A4_W, A4_H)
                page = doc.new_page(width=target_w, height=target_h)

                # Escala máxima sin deformar, centrada
                ratio = min(target_w / frame.width, target_h / frame.height)
                new_w, new_h = frame.width * ratio, frame.height * ratio
                x_offset = (target_w - new_w) / 2
                y_offset = (target_h - new_h) / 2
                rect = fitz.Rect(x_offset, y_offset, x_offset + new_w, y_offset + new_h)

                buf = io.BytesIO()
                frame.save(buf, format='JPEG', quality=92)
                page.insert_image(rect, stream=buf.getvalue())

        if doc.page_count == 0:
            raise ValueError('Ninguna de las imágenes se pudo procesar')
        return _guardar(doc)


def convertir_pdf_a_jpg(ruta: str, dpi: int = 150):
    """Retorna (bytes, paginas): JPG si es una página, ZIP de JPGs si son varias."""
    zoom = dpi / 72.0
    mat = fitz.Matrix(zoom, zoom)
    with abrir_pdf(ruta) as doc:
        paginas = doc.page_count
        if paginas == 1:
            return doc[0].get_pixmap(matrix=mat, alpha=False).tobytes('jpeg', jpg_quality=90), 1

        ancho = len(str(paginas))
        out = io.BytesIO()
        with zipfile.ZipFile(out, 'w', compression=zipfile.ZIP_DEFLATED) as zf:
            for i, page in enumerate(doc, start=1):
                pix = page.get_pixmap(matrix=mat, alpha=False)
                zf.writestr(f'pagina_{i:0{ancho}d}.jpg', pix.tobytes('jpeg', jpg_quality=90))
        return out.getvalue(), paginas


def _docx_desde_contenido(contenido):
    """Word editable a partir del texto y las tablas extraídos (con OCR)."""
    documento = Document()
    if contenido.paginas_ocr:
        aviso = documento.add_paragraph()
        aviso.add_run('Documento reconstruido con OCR: revise nombres y cifras contra el original.').italic = True
    elementos = [(p, y, 0, texto) for p, texto, y in contenido.texto]
    for tabla in contenido.tablas:
        pagina, bbox = tabla.zonas[0] if tabla.zonas else (tabla.paginas[0], (0, 0, 0, 0))
        elementos.append((pagina, bbox[1], 1, tabla))
    pagina_actual = None
    for pagina, _, tipo, elemento in sorted(elementos, key=lambda e: (e[0], e[1], e[2])):
        if pagina_actual is not None and pagina != pagina_actual:
            documento.add_page_break()
        pagina_actual = pagina
        if tipo == 0:
            documento.add_paragraph(elemento)
            continue
        filas = ([elemento.encabezado] if elemento.encabezado else []) + elemento.filas
        ancho = max(len(f) for f in filas)
        tabla_word = documento.add_table(rows=len(filas), cols=ancho)
        tabla_word.style = 'Table Grid'
        for r, fila in enumerate(filas):
            for c, valor in enumerate(fila):
                tabla_word.cell(r, c).text = valor
        if elemento.encabezado:
            for celda in tabla_word.rows[0].cells:
                for run in celda.paragraphs[0].runs:
                    run.bold = True
    buf = io.BytesIO()
    documento.save(buf)
    return buf.getvalue()


def pdf_a_docx(ruta_pdf):
    """
    PDF digital: pdf2docx (conserva diseño, tablas e imágenes).
    PDF escaneado (la mayoría de páginas son imagen): pdf2docx solo produciría
    imágenes, así que se reconstruye un Word editable con OCR.
    """
    with fitz.open(ruta_pdf) as doc:
        total = doc.page_count
        escaneadas = sum(1 for page in doc if es_escaneada(page))
    if total and escaneadas / total >= 0.5:
        if not ruta_tessdata():
            raise ValueError('El PDF es escaneado y el OCR no está instalado: no se puede extraer texto editable.')
        return _docx_desde_contenido(extraer_contenido(ruta_pdf))

    with tempfile.TemporaryDirectory() as tmp:
        ruta_out = os.path.join(tmp, 'convertido.docx')
        cv = Converter(ruta_pdf)
        try:
            cv.convert(ruta_out, start=0, end=None)
        finally:
            cv.close()
        with open(ruta_out, 'rb') as f:
            return f.read()


# ── Office → PDF ──────────────────────────────────────────────────

def ruta_libreoffice():
    """Ruta del ejecutable de LibreOffice o None si no está instalado."""
    configurada = os.environ.get('SOFFICE_PATH')
    if configurada and os.path.isfile(configurada):
        return configurada
    if sys.platform.startswith('win'):
        for base in (os.environ.get('PROGRAMFILES'), os.environ.get('PROGRAMFILES(X86)')):
            if not base:
                continue
            # soffice.com espera a que termine la conversión; soffice.exe retorna de inmediato.
            for exe in ('soffice.com', 'soffice.exe'):
                candidata = os.path.join(base, 'LibreOffice', 'program', exe)
                if os.path.isfile(candidata):
                    return candidata
    for nombre in ('soffice', 'libreoffice'):
        encontrada = shutil.which(nombre)
        if encontrada:
            return encontrada
    return None


def convertir_con_libreoffice(ruta_entrada, timeout=180):
    """Convierte un documento Office a PDF con LibreOffice headless. None si no está disponible o falla."""
    soffice = ruta_libreoffice()
    if not soffice:
        return None
    with tempfile.TemporaryDirectory() as tmp:
        salida = os.path.join(tmp, 'salida')
        os.makedirs(salida)
        # Perfil aislado: permite conversiones simultáneas y no toca el perfil del usuario.
        perfil = pathlib.Path(tmp, 'perfil').as_uri()
        cmd = [
            soffice, '--headless', '--norestore', '--nolockcheck', '--nodefault',
            '--nofirststartwizard', f'-env:UserInstallation={perfil}',
            '--convert-to', 'pdf', '--outdir', salida, ruta_entrada,
        ]
        try:
            proc = subprocess.run(cmd, capture_output=True, timeout=timeout, check=False)
        except (subprocess.TimeoutExpired, OSError) as e:
            log.warning('LibreOffice no completó la conversión: %s', e)
            return None
        pdfs = [f for f in os.listdir(salida) if f.lower().endswith('.pdf')]
        if not pdfs:
            log.warning('LibreOffice no generó PDF (código %s): %s', proc.returncode,
                        proc.stderr.decode(errors='replace')[:500])
            return None
        with open(os.path.join(salida, pdfs[0]), 'rb') as f:
            return f.read()


def _parrafo(texto, estilo):
    return Paragraph(escape(texto).replace('\n', '<br/>'), estilo)


def _docx_a_pdf_basico(ruta_docx):
    """Renderizado básico (sin LibreOffice): párrafos, títulos, tablas e imágenes."""
    doc = Document(ruta_docx)
    buf = io.BytesIO()
    pdf_doc = SimpleDocTemplate(buf, pagesize=A4, leftMargin=50, rightMargin=50,
                                topMargin=50, bottomMargin=50)
    styles = getSampleStyleSheet()
    celda = styles['BodyText'].clone('celda', fontSize=8, leading=10)
    story = []
    ancho_util = A4[0] - 100

    paragraph_by_element = {para._p: para for para in doc.paragraphs}

    for element in doc.element.body.iterchildren():
        if element.tag.endswith('}tbl'):
            tabla = DocxTable(element, doc)
            filas = []
            for row in tabla.rows:
                filas.append([_parrafo(c.text.strip(), celda) for c in row.cells])
            if filas:
                n_cols = max(len(f) for f in filas)
                filas = [f + [''] * (n_cols - len(f)) for f in filas]
                t = Table(filas, colWidths=[ancho_util / n_cols] * n_cols, repeatRows=1)
                t.setStyle(TableStyle([
                    ('GRID', (0, 0), (-1, -1), 0.4, colors.HexColor('#9AA5BE')),
                    ('VALIGN', (0, 0), (-1, -1), 'TOP'),
                ]))
                story += [t, Spacer(1, 8)]
            continue

        if not element.tag.endswith('}p'):
            continue
        para = paragraph_by_element.get(element)
        if para is None:
            continue

        texto = para.text.strip()
        if texto:
            nombre_estilo = para.style.name if para.style is not None else ''
            if nombre_estilo.startswith('Heading 1') or nombre_estilo == 'Title':
                estilo = styles['Heading1']
            elif nombre_estilo.startswith('Heading'):
                estilo = styles['Heading2']
            else:
                estilo = styles['Normal']
            story += [_parrafo(texto, estilo), Spacer(1, 4)]

        # Imágenes inline del párrafo.
        for run in para.runs:
            for blip in run._element.xpath('.//a:blip'):
                rid = blip.get('{http://schemas.openxmlformats.org/officeDocument/2006/relationships}embed')
                image_part = para.part.related_parts.get(rid) if rid else None
                if not image_part:
                    continue
                try:
                    img = RLImage(io.BytesIO(image_part.blob))
                except Exception:
                    continue
                if img.drawWidth > ancho_util:
                    escala = ancho_util / img.drawWidth
                    img.drawWidth = ancho_util
                    img.drawHeight *= escala
                story += [img, Spacer(1, 8)]

        if not texto and not para.runs:
            story.append(Spacer(1, 8))

    if not story:
        story = [Paragraph('(documento vacío)', styles['Normal'])]
    pdf_doc.build(story)
    return buf.getvalue()


def docx_a_pdf(ruta_docx):
    return convertir_con_libreoffice(ruta_docx) or _docx_a_pdf_basico(ruta_docx)


def _xlsx_a_pdf_basico(ruta_xlsx):
    """Renderizado básico (sin LibreOffice): todas las hojas visibles, valores calculados."""
    # data_only=True: muestra el valor calculado guardado por Excel, no la fórmula.
    wb = openpyxl.load_workbook(ruta_xlsx, data_only=True, read_only=True)
    styles = getSampleStyleSheet()
    celda = styles['BodyText'].clone('celda', fontSize=7, leading=8.5)
    story = []

    hojas = [ws for ws in wb.worksheets if getattr(ws, 'sheet_state', 'visible') == 'visible']
    max_cols_global = 1
    contenido = []
    for ws in hojas:
        filas = [['' if v is None else str(v) for v in fila] for fila in ws.iter_rows(values_only=True)]
        filas = [f for f in filas if any(c.strip() for c in f)]
        if filas:
            n_cols = max(len(f) for f in filas)
            # Quita columnas vacías al final.
            while n_cols > 1 and all((len(f) < n_cols or not f[n_cols - 1].strip()) for f in filas):
                n_cols -= 1
            filas = [(f + [''] * n_cols)[:n_cols] for f in filas]
            max_cols_global = max(max_cols_global, n_cols)
        contenido.append((ws.title, filas))
    wb.close()

    pagesize = landscape(A4) if max_cols_global > 8 else A4
    ancho_util = pagesize[0] - 60
    buf = io.BytesIO()
    pdf_doc = SimpleDocTemplate(buf, pagesize=pagesize, leftMargin=30, rightMargin=30,
                                topMargin=40, bottomMargin=40)

    for idx, (titulo, filas) in enumerate(contenido):
        if idx:
            story.append(PageBreak())
        story += [_parrafo(titulo, styles['Heading2']), Spacer(1, 6)]
        if not filas:
            story.append(Paragraph('(hoja vacía)', styles['Normal']))
            continue
        n_cols = len(filas[0])
        # Ancho proporcional al contenido más largo de cada columna (acotado).
        largos = [min(40, max(4, max(len(f[c]) for f in filas))) for c in range(n_cols)]
        total = sum(largos)
        anchos = [ancho_util * l / total for l in largos]
        data = [[_parrafo(v, celda) for v in f] for f in filas]
        tabla = Table(data, colWidths=anchos, repeatRows=1)
        tabla.setStyle(TableStyle([
            ('BACKGROUND', (0, 0), (-1, 0), colors.HexColor('#1B4FD8')),
            ('TEXTCOLOR', (0, 0), (-1, 0), colors.white),
            ('ROWBACKGROUNDS', (0, 1), (-1, -1), [colors.white, colors.HexColor('#EBF2FF')]),
            ('GRID', (0, 0), (-1, -1), 0.3, colors.HexColor('#C3D9FF')),
            ('VALIGN', (0, 0), (-1, -1), 'TOP'),
        ]))
        story.append(tabla)

    if not story:
        story = [Paragraph('(libro vacío)', styles['Normal'])]
    pdf_doc.build(story)
    return buf.getvalue()


def xlsx_a_pdf(ruta_xlsx):
    return convertir_con_libreoffice(ruta_xlsx) or _xlsx_a_pdf_basico(ruta_xlsx)


# ── Compresión ────────────────────────────────────────────────────

def _recomprimir_imagenes(doc, dpi_umbral, dpi_objetivo, calidad):
    """
    Reduce a dpi_objetivo (JPEG) las imágenes que se muestran por encima de dpi_umbral.
    Se omiten imágenes con transparencia, máscaras y bitonales (JBIG2/CCITT ya son
    eficientes y en JPEG crecerían). Retorna cuántas imágenes se reemplazaron.
    """
    procesadas = set()
    reemplazadas = 0
    for page in doc:
        for info in page.get_image_info(xrefs=True):
            xref = info.get('xref')
            bbox = fitz.Rect(info['bbox'])
            if not xref or xref in procesadas or bbox.is_empty or bbox.width < 1 or bbox.height < 1:
                continue
            procesadas.add(xref)
            dpi = max(info['width'] / (bbox.width / 72), info['height'] / (bbox.height / 72))
            if dpi <= dpi_umbral:
                continue
            try:
                if doc.xref_get_key(xref, 'SMask')[0] != 'null' or doc.xref_get_key(xref, 'Mask')[0] != 'null':
                    continue
                if doc.xref_get_key(xref, 'ImageMask')[1] == 'true' or doc.xref_get_key(xref, 'BitsPerComponent')[1] == '1':
                    continue
                pix = fitz.Pixmap(doc, xref)
                if pix.alpha:
                    continue
                if pix.n not in (1, 3):
                    pix = fitz.Pixmap(fitz.csRGB, pix)
                factor = dpi_objetivo / dpi
                pix = fitz.Pixmap(pix, max(1, int(pix.width * factor)), max(1, int(pix.height * factor)), None)
                datos = pix.tobytes('jpeg', jpg_quality=calidad)
                if len(datos) >= len(doc.xref_stream_raw(xref) or b''):
                    continue
                page.replace_image(xref, stream=datos)
                reemplazadas += 1
            except Exception as e:
                log.debug('No se recomprimió la imagen xref=%s: %s', xref, e)
    return reemplazadas


def _rasterizar_paginas(doc, zoom, calidad, gris):
    """Convierte cada página en una imagen JPEG del mismo tamaño de página."""
    with fitz.open() as nuevo:
        espacio = fitz.csGRAY if gris else fitz.csRGB
        for page in doc:
            pix = page.get_pixmap(matrix=fitz.Matrix(zoom, zoom), colorspace=espacio, alpha=False)
            pagina = nuevo.new_page(width=page.rect.width, height=page.rect.height)
            pagina.insert_image(pagina.rect, stream=pix.tobytes('jpeg', jpg_quality=calidad))
        return nuevo.tobytes(garbage=4, deflate=True)


def comprimir_pdf(ruta_pdf, nivel='media', contrasena=''):
    """
    Comprime un PDF.
      baja:  limpieza sin pérdida (objetos huérfanos + deflate).
      media: sin pérdida + imágenes de más de 300 dpi a 200 dpi (JPEG 85).
      alta:  sin pérdida + imágenes de más de 170 dpi a 150 dpi (JPEG 70).
      ultra: cada página como imagen JPEG en escala de grises a ~94 dpi
             (máxima reducción; se pierde el texto seleccionable).
    Si el resultado no es menor que el original, se devuelve el original.
    """
    if nivel not in NIVELES_COMPRESION:
        raise ValueError(f'Nivel inválido. Opciones: {", ".join(NIVELES_COMPRESION)}')

    tamano_original = os.path.getsize(ruta_pdf)
    with abrir_pdf(ruta_pdf, contrasena) as doc:
        if nivel == 'ultra':
            resultado = _rasterizar_paginas(doc, zoom=1.3, calidad=72, gris=True)
        else:
            if nivel == 'media':
                _recomprimir_imagenes(doc, dpi_umbral=300, dpi_objetivo=200, calidad=85)
            elif nivel == 'alta':
                _recomprimir_imagenes(doc, dpi_umbral=170, dpi_objetivo=150, calidad=70)
            if nivel == 'baja':
                opts = {'garbage': 1, 'deflate': True}
            else:
                opts = {'garbage': 4, 'deflate': True, 'deflate_images': True,
                        'deflate_fonts': True, 'clean': True}
            resultado = doc.tobytes(**opts)

    if len(resultado) >= tamano_original:
        log.info('Compresión %s sin mejora (%d -> %d bytes); se conserva el original',
                 nivel, tamano_original, len(resultado))
        with open(ruta_pdf, 'rb') as f:
            return f.read()

    log.info('Compresión %s: %.1f KB -> %.1f KB (%.1f %%)', nivel, tamano_original / 1024,
             len(resultado) / 1024, (1 - len(resultado) / tamano_original) * 100)
    return resultado


# ── Cifrado ───────────────────────────────────────────────────────

def cifrar_pdf(ruta_pdf, contrasena):
    """Cifra con AES-256 (el cifrado RC4 de 128 bits anterior está obsoleto)."""
    with abrir_pdf(ruta_pdf) as doc:
        return _guardar(
            doc,
            encryption=fitz.PDF_ENCRYPT_AES_256,
            user_pw=contrasena,
            owner_pw=contrasena,
        )


# ── Desbloqueo ────────────────────────────────────────────────────

# OR de los 8 permisos: un PDF con todos ellos no tiene restricciones.
PERMISOS_COMPLETOS = (
    fitz.PDF_PERM_PRINT | fitz.PDF_PERM_MODIFY | fitz.PDF_PERM_COPY | fitz.PDF_PERM_ANNOTATE
    | fitz.PDF_PERM_FORM | fitz.PDF_PERM_ACCESSIBILITY | fitz.PDF_PERM_ASSEMBLE
    | fitz.PDF_PERM_PRINT_HQ
)


MENSAJE_RESTRICCIONES_PDF = (
    'Este PDF se abre sin contraseña pero tiene restricciones (imprimir, copiar o editar). '
    'Marca «Quitar también las restricciones» para quitárselas.'
)

MENSAJE_NO_COINCIDE = (
    'El PDF se desbloqueó pero el resultado no coincide con el original, así que no se entrega. '
    'Avisa a Sistemas con el nombre del archivo.'
)


def tiene_restricciones(doc):
    """
    True si el PDF limita imprimir, copiar o editar, aunque se abra sin contraseña.
    No sirve doc.is_encrypted: un PDF con solo contraseña de dueño da is_encrypted=False.
    """
    return (doc.permissions & PERMISOS_COMPLETOS) != PERMISOS_COMPLETOS


def _comprobar_desbloqueo(datos, doc_original):
    """
    Reabre el resultado y exige lo mismo que el original: sin contraseña, sin restricciones
    (se guarda sin cifrar, así que siempre debe salir libre), mismas páginas y mismo texto.
    Si falla, es un defecto nuestro: se registra (sin contenido del PDF) y se avisa.
    """
    try:
        resultado = fitz.open(stream=datos, filetype='pdf')
    except Exception:
        log.exception('Desbloqueo descartado: no se pudo reabrir el resultado')
        raise ValueError(MENSAJE_NO_COINCIDE) from None
    with resultado:
        paginas_ok = resultado.page_count == doc_original.page_count
        texto_ok = paginas_ok and all(
            pagina_nueva.get_text() == pagina_original.get_text()
            for pagina_nueva, pagina_original in zip(resultado, doc_original)
        )
        libre = resultado.needs_pass == 0 and not tiene_restricciones(resultado)
        paginas_esperadas, paginas_obtenidas = doc_original.page_count, resultado.page_count
    if paginas_ok and texto_ok and libre:
        return
    log.error(
        'Desbloqueo descartado: páginas esperadas %d, obtenidas %d; texto igual: %s; '
        'sin contraseña y sin restricciones: %s',
        paginas_esperadas, paginas_obtenidas, texto_ok, libre,
    )
    raise ValueError(MENSAJE_NO_COINCIDE)


def desbloquear_pdf(ruta_pdf, contrasena='', quitar_restricciones=False):
    """
    Devuelve los bytes del PDF sin contraseña (y, si se pide, sin restricciones).
    Guarda sin cifrar y sin comprimir: el objetivo es que el contenido quede idéntico.
    """
    es_valido, msg_error = validar_pdf(ruta_pdf)
    if not es_valido:
        raise ValueError(msg_error)

    with fitz.open(ruta_pdf) as doc:
        if doc.needs_pass:
            if not doc.authenticate(contrasena):
                raise ValueError(
                    'La contraseña no es correcta. Escribe la contraseña con la que se abre este PDF.'
                )
        elif not tiene_restricciones(doc):
            raise ValueError('Este PDF no tiene contraseña ni restricciones: no hay nada que quitar.')
        elif not quitar_restricciones:
            raise ValueError(MENSAJE_RESTRICCIONES_PDF)

        datos = doc.tobytes(encryption=fitz.PDF_ENCRYPT_NONE)
        _comprobar_desbloqueo(datos, doc)
    return datos


# ── Aplanado ──────────────────────────────────────────────────────

def aplanar_pdf(ruta_pdf):
    """Fija anotaciones (texto, firmas, dibujos) y campos de formulario como contenido de la página."""
    with abrir_pdf(ruta_pdf) as doc:
        doc.bake(annots=True, widgets=True)
        return _guardar(doc)


# ── Censura ───────────────────────────────────────────────────────

def redactar_pdf(ruta, zonas, limpiar_metadata=False):
    """
    Elimina de forma irreversible las zonas indicadas del PDF.

    zonas: lista de dicts {'pagina': int, 'bbox': [x0, y0, x1, y1]}
    Retorna los bytes del PDF resultante.
    Lanza ValueError con mensaje en español ante entradas inválidas.
    """
    if not zonas:
        raise ValueError('Se requiere al menos una zona para censurar.')

    with fitz.open(ruta) as doc:
        num_paginas = doc.page_count

        for z in zonas:
            num = z['pagina']
            bbox = z['bbox']
            if not isinstance(num, int) or num < 0 or num >= num_paginas:
                raise ValueError(
                    f'El número de página {num + 1} está fuera de rango '
                    f'(el documento tiene {num_paginas} página(s)).'
                )
            if bbox[2] <= bbox[0]:
                raise ValueError(
                    f'La zona de la página {num + 1} tiene coordenadas horizontales inválidas '
                    f'(x derecha debe ser mayor que x izquierda).'
                )
            if bbox[3] <= bbox[1]:
                raise ValueError(
                    f'La zona de la página {num + 1} tiene coordenadas verticales inválidas '
                    f'(y inferior debe ser mayor que y superior).'
                )

        por_pagina = {}
        for z in zonas:
            por_pagina.setdefault(z['pagina'], []).append(z['bbox'])

        for num_pag, bboxes in por_pagina.items():
            page = doc.load_page(num_pag)
            for bbox in bboxes:
                page.add_redact_annot(fitz.Rect(bbox), fill=(0, 0, 0))
            page.apply_redactions(images=fitz.PDF_REDACT_IMAGE_PIXELS, graphics=0)

        if limpiar_metadata:
            doc.set_metadata({})
            doc.del_xml_metadata()

        return doc.tobytes(garbage=3, deflate=True)


def buscar_texto_en_pdf(ruta, texto):
    """
    Busca texto en todas las páginas del PDF y devuelve las coordenadas de cada ocurrencia.

    Retorna lista de dicts {'pagina': int, 'bbox': [x0, y0, x1, y1]}.
    Si texto está vacío retorna []. Trunca a MAX_RESULTADOS_BUSQUEDA resultados.
    """
    if not texto:
        return []

    resultados = []
    with fitz.open(ruta) as doc:
        for i, pagina in enumerate(doc):
            for rect in pagina.search_for(texto, quads=False):
                resultados.append({
                    'pagina': i,
                    'bbox': [rect.x0, rect.y0, rect.x1, rect.y1],
                })
                if len(resultados) >= MAX_RESULTADOS_BUSQUEDA:
                    return resultados
    return resultados


# ── Estampado ──────────────────────────────────────────────────────

_COLORES_INTENSIDAD = {
    'clara': (0.80, 0.80, 0.80),
    'media': (0.65, 0.65, 0.65),
    'oscura': (0.40, 0.40, 0.40),
}

_MODOS_ESTAMPADO = {'marca_agua', 'numeracion'}
_POSICIONES_MARCA_AGUA = {'diagonal', 'encabezado', 'pie'}
_POSICIONES_NUMERACION = {'pie_centro', 'pie_derecha', 'encabezado_derecha'}


def _textbox(page, rect, texto, fontsize, color, align):
    """
    Inserta texto en un rectángulo con manejo de desbordamiento.
    Si el texto no cabe, reintenta con 70 % del tamaño. Si sigue sin caber,
    lanza ValueError con un mensaje para el usuario.
    # Nota: caracteres fuera de Latin-1 (ej. «–», «€», «✓») pueden mostrarse
    # como «?» en la fuente Helvetica integrada. Es comportamiento conocido y
    # aceptado para sellos de oficina donde esos caracteres son poco probables.
    """
    ret = page.insert_textbox(rect, texto, fontsize=fontsize, color=color, align=align)
    if ret < 0:
        ret = page.insert_textbox(rect, texto, fontsize=fontsize * 0.7, color=color, align=align)
    if ret < 0:
        raise ValueError('El texto no cabe en la página; acórtalo o elige otra posición.')


def estampar_pdf(ruta: str, opciones: dict) -> bytes:
    """
    Estampa una marca de agua de texto o numeración Bates en todas las páginas del PDF.

    opciones para marca_agua:
        texto      (str, 1-80 caracteres)
        posicion   ('diagonal' | 'encabezado' | 'pie')
        intensidad ('clara' | 'media' | 'oscura')  — defecto silencioso: 'clara'

    opciones para numeracion:
        prefijo    (str, máx 40 caracteres)
        inicio     (int, 1-9999)
        posicion   ('pie_centro' | 'pie_derecha' | 'encabezado_derecha')
    """
    modo = opciones.get('modo', '')
    if modo not in _MODOS_ESTAMPADO:
        raise ValueError(
            'El modo no es válido. Las opciones son: marca de agua o numeración.'
        )

    if modo == 'marca_agua':
        texto = opciones.get('texto', '')
        if not isinstance(texto, str) or not texto:
            raise ValueError('El texto no puede estar vacío.')
        if len(texto) > 80:
            raise ValueError('El texto no puede superar 80 caracteres.')
        posicion = opciones.get('posicion', '')
        if posicion not in _POSICIONES_MARCA_AGUA:
            raise ValueError(
                'La posición no es válida. Las opciones son: diagonal, encabezado o pie.'
            )
        intensidad = opciones.get('intensidad', 'clara')
        color = _COLORES_INTENSIDAD.get(intensidad, _COLORES_INTENSIDAD['clara'])

    else:  # numeracion
        inicio = opciones.get('inicio', 1)
        if not isinstance(inicio, int) or inicio < 1 or inicio > 9999:
            raise ValueError('El número de inicio debe estar entre 1 y 9999.')
        prefijo = opciones.get('prefijo', '')
        if not isinstance(prefijo, str):
            prefijo = ''
        if len(prefijo) > 40:
            raise ValueError('El prefijo no puede superar 40 caracteres.')
        posicion = opciones.get('posicion', '')
        if posicion not in _POSICIONES_NUMERACION:
            raise ValueError(
                'La posición no es válida. '
                'Las opciones son: pie_centro, pie_derecha o encabezado_derecha.'
            )

    with abrir_pdf(ruta) as doc:
        if modo == 'marca_agua':
            for page in doc:
                if page.rotation:
                    page.remove_rotation()
                if posicion == 'diagonal':
                    cx, cy = page.rect.width / 2, page.rect.height / 2
                    fs = max(12, min(page.rect.width, page.rect.height) * 0.07)
                    diagonal = math.hypot(page.rect.width, page.rect.height)
                    text_len = fitz.get_text_length(texto, fontname='helv', fontsize=fs)
                    if text_len > 0.9 * diagonal:
                        fs = fs * (0.9 * diagonal / text_len)
                    text_len = fitz.get_text_length(texto, fontname='helv', fontsize=fs)
                    page.insert_text(
                        (cx - text_len / 2, cy + fs * 0.35),
                        texto,
                        fontsize=fs,
                        color=color,
                        morph=(fitz.Point(cx, cy), fitz.Matrix(45)),
                        overlay=True,
                    )
                elif posicion == 'encabezado':
                    rect = fitz.Rect(10, 5, page.rect.width - 10, 25)
                    _textbox(page, rect, texto, 10, color, fitz.TEXT_ALIGN_CENTER)
                else:  # pie
                    y0 = page.rect.height - 25
                    y1 = page.rect.height - 5
                    rect = fitz.Rect(10, y0, page.rect.width - 10, y1)
                    _textbox(page, rect, texto, 10, color, fitz.TEXT_ALIGN_CENTER)

        else:  # numeracion
            digitos = max(4, len(str(inicio + doc.page_count - 1)))
            color_num = (0.20, 0.20, 0.20)
            for i, page in enumerate(doc):
                if page.rotation:
                    page.remove_rotation()
                etiqueta = prefijo + str(inicio + i).zfill(digitos)
                if posicion == 'pie_centro':
                    y0 = page.rect.height - 25
                    y1 = page.rect.height - 5
                    rect = fitz.Rect(10, y0, page.rect.width - 10, y1)
                    alineacion = fitz.TEXT_ALIGN_CENTER
                elif posicion == 'pie_derecha':
                    y0 = page.rect.height - 25
                    y1 = page.rect.height - 5
                    rect = fitz.Rect(10, y0, page.rect.width - 10, y1)
                    alineacion = fitz.TEXT_ALIGN_RIGHT
                else:  # encabezado_derecha
                    rect = fitz.Rect(10, 5, page.rect.width - 10, 25)
                    alineacion = fitz.TEXT_ALIGN_RIGHT
                _textbox(page, rect, etiqueta, 9, color_num, alineacion)

        return _guardar(doc)
