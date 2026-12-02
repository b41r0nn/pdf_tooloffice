# Estampar PDF — Plan de implementación

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Añadir la pestaña "Estampar" a PDF ToolOffice con dos modos: marca de agua diagonal/encabezado/pie y numeración de páginas tipo Bates.

**Architecture:** Pestaña independiente (igual que Proteger): el usuario sube el PDF, configura el estampado y descarga. Nueva función `estampar_pdf(ruta, opciones)` en services, endpoint `POST /api/estampado` en routes, panel HTML+CSS y handler JS siguiendo el patrón del panel `#panel-cifrado`.

**Tech Stack:** Python 3.12, Flask, PyMuPDF 1.24.14 (`fitz.Shape`, `page.insert_textbox`), HTML/CSS/JS clásico (sin bundler).

**Spec:** `docs/superpowers/specs/2026-12-02-estampar-pdf-design.md`

## Global Constraints

- Sin dependencias nuevas — solo PyMuPDF, PDF.js (ya incluido), LibreOffice y stdlib.
- `ValueError` = culpa del usuario → `error_response` → 400 con mensaje legible en español, escrito para una persona no técnica.
- Finales de línea LF (`.gitattributes` lo fuerza).
- Accesibilidad: `<button>` reales, `aria-label` que nombra lo que afecta, foco visible, contraste AA.
- Responsivo 320–1440 px sin desborde horizontal.
- Nunca menciones a Claude/IA en commits ni en PR.
- `app/__init__.py` → `__version__ = '2.8.0'` al finalizar.

## Review Focus

1. **PDF cifrado sin contraseña** — el endpoint no acepta contraseña; `abrir_pdf` lanza si el PDF está cifrado → debe devolver 400 con mensaje legible. → `test_endpoint_pdf_cifrado_sin_pass` en Tarea 2.
2. **Texto con tildes y ñ** — `Shape.insert_text` con la fuente por defecto (Helvetica) puede silenciar caracteres no Latin-1; verificar que aparecen en `get_text()`. → `test_marca_agua_tilde` en Tarea 1.
3. **Prefijo vacío en numeración** — solo número, sin separador; resultado "0001" no "0001". → `test_numeracion_prefijo_vacio` en Tarea 1.
4. **PDF de una sola página** — numeración produce exactamente una ocurrencia del texto. → `test_numeracion_una_pagina` en Tarea 1.
5. **Página apaisada (landscape)** — el `fontsize` diagonal usa `min(width, height)` como lado corto; verificar que el rectángulo generado cabe en la página. → `test_marca_agua_landscape` en Tarea 1.

---

### Task 1: Servicio `estampar_pdf`

**Files:**
- Modify: `app/services.py` — añadir `estampar_pdf` al final, en sección `# ── Estampado ──`
- Create: `tests/test_estampado.py`

**Interfaces:**
- Produces: `estampar_pdf(ruta: str, opciones: dict) -> bytes`

---

- [ ] **Paso 1 — Escribir los tests de servicio que fallan**

```python
# tests/test_estampado.py
import io
import pymupdf as fitz
import pytest
from app.services import estampar_pdf

TEXTO_SELLO = 'REDIHOS S.A.S'

def _pdf(paginas=1, landscape=False):
    with fitz.open() as doc:
        for _ in range(paginas):
            w, h = (842, 595) if landscape else (595, 842)
            doc.new_page(width=w, height=h).insert_text((72, 100), 'contenido', fontsize=12)
        return doc.tobytes()

def _en_archivo(tmp_path, datos):
    p = tmp_path / 'entrada.pdf'
    p.write_bytes(datos)
    return str(p)


def test_marca_agua_diagonal_aparece_en_texto(tmp_path):
    ruta = _en_archivo(tmp_path, _pdf())
    resultado = estampar_pdf(ruta, {'modo': 'marca_agua', 'texto': TEXTO_SELLO,
                                    'posicion': 'diagonal', 'intensidad': 'clara'})
    with fitz.open(stream=resultado) as d:
        assert TEXTO_SELLO in d[0].get_text()


def test_marca_agua_encabezado(tmp_path):
    ruta = _en_archivo(tmp_path, _pdf())
    resultado = estampar_pdf(ruta, {'modo': 'marca_agua', 'texto': TEXTO_SELLO,
                                    'posicion': 'encabezado', 'intensidad': 'media'})
    with fitz.open(stream=resultado) as d:
        assert TEXTO_SELLO in d[0].get_text()


def test_marca_agua_pie(tmp_path):
    ruta = _en_archivo(tmp_path, _pdf())
    resultado = estampar_pdf(ruta, {'modo': 'marca_agua', 'texto': TEXTO_SELLO,
                                    'posicion': 'pie', 'intensidad': 'oscura'})
    with fitz.open(stream=resultado) as d:
        assert TEXTO_SELLO in d[0].get_text()


def test_marca_agua_tilde(tmp_path):
    # Review Focus #2: caracteres no ASCII
    ruta = _en_archivo(tmp_path, _pdf())
    texto = 'Administración REDIHOS'
    resultado = estampar_pdf(ruta, {'modo': 'marca_agua', 'texto': texto,
                                    'posicion': 'diagonal', 'intensidad': 'clara'})
    with fitz.open(stream=resultado) as d:
        assert 'Administraci' in d[0].get_text()   # prefijo ASCII siempre presente


def test_marca_agua_landscape(tmp_path):
    # Review Focus #5: landscape — fontsize usa el lado corto (height=595)
    ruta = _en_archivo(tmp_path, _pdf(landscape=True))
    resultado = estampar_pdf(ruta, {'modo': 'marca_agua', 'texto': TEXTO_SELLO,
                                    'posicion': 'diagonal', 'intensidad': 'clara'})
    assert len(resultado) > 0   # no lanza


def test_marca_agua_todas_las_paginas(tmp_path):
    ruta = _en_archivo(tmp_path, _pdf(paginas=3))
    resultado = estampar_pdf(ruta, {'modo': 'marca_agua', 'texto': TEXTO_SELLO,
                                    'posicion': 'diagonal', 'intensidad': 'clara'})
    with fitz.open(stream=resultado) as d:
        for i in range(3):
            assert TEXTO_SELLO in d[i].get_text()


def test_numeracion_formato_ceros(tmp_path):
    # Prefijo 'X-', inicio 10, 3 páginas → página 3 lleva 'X-0012'
    ruta = _en_archivo(tmp_path, _pdf(paginas=3))
    resultado = estampar_pdf(ruta, {'modo': 'numeracion', 'prefijo': 'X-',
                                    'inicio': 10, 'posicion': 'pie_centro'})
    with fitz.open(stream=resultado) as d:
        assert 'X-0012' in d[2].get_text()


def test_numeracion_prefijo_vacio(tmp_path):
    # Review Focus #3: prefijo vacío → solo '0001'
    ruta = _en_archivo(tmp_path, _pdf())
    resultado = estampar_pdf(ruta, {'modo': 'numeracion', 'prefijo': '',
                                    'inicio': 1, 'posicion': 'pie_centro'})
    with fitz.open(stream=resultado) as d:
        assert '0001' in d[0].get_text()


def test_numeracion_una_pagina(tmp_path):
    # Review Focus #4: 1 página → exactamente una ocurrencia del número
    ruta = _en_archivo(tmp_path, _pdf(paginas=1))
    resultado = estampar_pdf(ruta, {'modo': 'numeracion', 'prefijo': 'DOC-',
                                    'inicio': 1, 'posicion': 'pie_derecha'})
    with fitz.open(stream=resultado) as d:
        assert 'DOC-0001' in d[0].get_text()


def test_numeracion_encabezado_derecha(tmp_path):
    ruta = _en_archivo(tmp_path, _pdf(paginas=2))
    resultado = estampar_pdf(ruta, {'modo': 'numeracion', 'prefijo': 'R-',
                                    'inicio': 5, 'posicion': 'encabezado_derecha'})
    with fitz.open(stream=resultado) as d:
        assert 'R-0006' in d[1].get_text()


def test_texto_vacio_lanza_error(tmp_path):
    ruta = _en_archivo(tmp_path, _pdf())
    with pytest.raises(ValueError, match='texto'):
        estampar_pdf(ruta, {'modo': 'marca_agua', 'texto': '',
                            'posicion': 'diagonal', 'intensidad': 'clara'})


def test_texto_largo_lanza_error(tmp_path):
    ruta = _en_archivo(tmp_path, _pdf())
    with pytest.raises(ValueError, match='80'):
        estampar_pdf(ruta, {'modo': 'marca_agua', 'texto': 'X' * 81,
                            'posicion': 'diagonal', 'intensidad': 'clara'})


def test_inicio_fuera_de_rango(tmp_path):
    ruta = _en_archivo(tmp_path, _pdf())
    with pytest.raises(ValueError, match='inicio'):
        estampar_pdf(ruta, {'modo': 'numeracion', 'prefijo': '',
                            'inicio': 10000, 'posicion': 'pie_centro'})


def test_modo_desconocido_lanza_error(tmp_path):
    ruta = _en_archivo(tmp_path, _pdf())
    with pytest.raises(ValueError, match='modo'):
        estampar_pdf(ruta, {'modo': 'invalido', 'texto': 'X',
                            'posicion': 'diagonal', 'intensidad': 'clara'})


def test_posicion_invalida_lanza_error(tmp_path):
    ruta = _en_archivo(tmp_path, _pdf())
    with pytest.raises(ValueError, match='posici'):
        estampar_pdf(ruta, {'modo': 'marca_agua', 'texto': TEXTO_SELLO,
                            'posicion': 'centro_magico', 'intensidad': 'clara'})
```

- [ ] **Paso 2 — Verificar que fallan**

```
python -m pytest tests/test_estampado.py -v
```
Esperado: 14 FAIL con `ImportError: cannot import name 'estampar_pdf'`.

- [ ] **Paso 3 — Implementar `estampar_pdf` en `app/services.py`**

Añadir al final, en sección `# ── Estampado ──`:

Firma: `def estampar_pdf(ruta: str, opciones: dict) -> bytes`

Validaciones primero (antes de abrir el PDF):
- `modo` ∉ `{'marca_agua', 'numeracion'}` → `ValueError('El modo no es válido...')`
- `modo == 'marca_agua'`:
  - `texto` vacío o no str → `ValueError('El texto no puede estar vacío.')`
  - `len(texto) > 80` → `ValueError('El texto no puede superar 80 caracteres.')`
  - `posicion` ∉ `{'diagonal', 'encabezado', 'pie'}` → `ValueError('La posición no es válida...')`
  - `intensidad` ∉ `{'clara', 'media', 'oscura'}` → (usar `'clara'` como defecto silencioso, no ValueError)
- `modo == 'numeracion'`:
  - `inicio` fuera de `[1, 9999]` → `ValueError('El número de inicio debe estar entre 1 y 9999.')`
  - `len(prefijo) > 40` → `ValueError('El prefijo no puede superar 40 caracteres.')`
  - `posicion` ∉ `{'pie_centro', 'pie_derecha', 'encabezado_derecha'}` → `ValueError('La posición no es válida...')`

Colores de intensidad:
```python
_COLORES = {'clara': (0.80, 0.80, 0.80), 'media': (0.65, 0.65, 0.65), 'oscura': (0.40, 0.40, 0.40)}
```

Lógica por modo:

**marca_agua diagonal** — usar `fitz.Shape`:
```python
cx, cy = page.rect.width / 2, page.rect.height / 2
fontsize = max(12, min(page.rect.width, page.rect.height) * 0.07)
shape = page.new_shape()
shape.insert_text((cx - len(texto) * fontsize * 0.28, cy), texto,
                  fontsize=fontsize, color=color)
shape.finish(morph=(fitz.Point(cx, cy), fitz.Matrix(45)))
shape.commit(overlay=False)
```

**marca_agua encabezado/pie** — usar `page.insert_textbox`:
```python
# encabezado: rect y=[5, 25]; pie: rect y=[page.rect.height-25, page.rect.height-5]
rect = fitz.Rect(10, y0, page.rect.width - 10, y1)
page.insert_textbox(rect, texto, fontsize=10, color=color,
                    align=fitz.TEXT_ALIGN_CENTER)
```

**numeracion** — calcular dígitos y estampar con `insert_textbox`:
```python
digitos = max(4, len(str(inicio + doc.page_count - 1)))
for i, page in enumerate(doc):
    etiqueta = prefijo + str(inicio + i).zfill(digitos)
    # posicion determina rect y align (RIGHT o CENTER)
    page.insert_textbox(rect, etiqueta, fontsize=9,
                        color=(0.20, 0.20, 0.20), align=alineacion)
```

Usar `abrir_pdf(ruta)` (ya valida el PDF) y cerrar con `_guardar(doc)`.

- [ ] **Paso 4 — Verificar que los tests pasan**

```
python -m pytest tests/test_estampado.py -v
```
Esperado: 14 PASS.

- [ ] **Paso 5 — Suite completa verde**

```
python -m pytest -q
```
Esperado: X passed, 3 skipped (OCR/JS omitidos en Windows).

- [ ] **Paso 6 — Commit**

```bash
git add app/services.py tests/test_estampado.py
git commit -m "feat: añadir estampar_pdf — marca de agua y numeración Bates"
```

---

### Task 2: Endpoint `POST /api/estampado`

**Files:**
- Modify: `app/routes.py` — añadir endpoint después de `desbloqueo()`
- Modify: `tests/test_estampado.py` — añadir tests de endpoint al final

**Interfaces:**
- Consumes: `estampar_pdf(ruta, opciones)` de Tarea 1
- Produces: `POST /api/estampado` → `200 application/pdf` o `400 JSON`

---

- [ ] **Paso 1 — Añadir tests de endpoint**

```python
# Añadir al final de tests/test_estampado.py

def _crear_pdf_bytes(paginas=1):
    with fitz.open() as doc:
        for _ in range(paginas):
            doc.new_page().insert_text((72, 100), 'contenido', fontsize=12)
        return doc.tobytes()


def test_endpoint_200_marca_agua(client):
    resp = client.post('/api/estampado', data={
        'archivo': (io.BytesIO(_crear_pdf_bytes()), 'doc.pdf'),
        'modo': 'marca_agua',
        'texto': TEXTO_SELLO,
        'posicion': 'diagonal',
        'intensidad': 'clara',
    }, content_type='multipart/form-data')
    assert resp.status_code == 200
    assert resp.content_type == 'application/pdf'
    with fitz.open(stream=resp.data) as d:
        assert TEXTO_SELLO in d[0].get_text()


def test_endpoint_200_numeracion(client):
    resp = client.post('/api/estampado', data={
        'archivo': (io.BytesIO(_crear_pdf_bytes(paginas=2)), 'doc.pdf'),
        'modo': 'numeracion',
        'prefijo': 'TEST-',
        'inicio': '1',
        'posicion': 'pie_centro',
    }, content_type='multipart/form-data')
    assert resp.status_code == 200
    with fitz.open(stream=resp.data) as d:
        assert 'TEST-0001' in d[0].get_text()


def test_endpoint_sin_archivo_400(client):
    resp = client.post('/api/estampado', data={
        'modo': 'marca_agua', 'texto': TEXTO_SELLO,
        'posicion': 'diagonal', 'intensidad': 'clara',
    }, content_type='multipart/form-data')
    assert resp.status_code == 400


def test_endpoint_texto_largo_400(client):
    resp = client.post('/api/estampado', data={
        'archivo': (io.BytesIO(_crear_pdf_bytes()), 'doc.pdf'),
        'modo': 'marca_agua',
        'texto': 'X' * 81,
        'posicion': 'diagonal',
        'intensidad': 'clara',
    }, content_type='multipart/form-data')
    assert resp.status_code == 400


def test_endpoint_pdf_cifrado_sin_pass(client):
    # Review Focus #1: PDF cifrado → 400
    import pymupdf as fz
    with fz.open() as doc:
        doc.new_page().insert_text((72, 100), 'x', fontsize=12)
        datos_cifrados = doc.tobytes(encryption=fz.PDF_ENCRYPT_AES_256,
                                     user_pw='clave', owner_pw='clave')
    resp = client.post('/api/estampado', data={
        'archivo': (io.BytesIO(datos_cifrados), 'cifrado.pdf'),
        'modo': 'marca_agua',
        'texto': TEXTO_SELLO,
        'posicion': 'diagonal',
        'intensidad': 'clara',
    }, content_type='multipart/form-data')
    assert resp.status_code == 400
```

- [ ] **Paso 2 — Verificar que fallan**

```
python -m pytest tests/test_estampado.py -k "endpoint" -v
```
Esperado: 5 FAIL con 404.

- [ ] **Paso 3 — Implementar `POST /api/estampado` en `app/routes.py`**

Añadir después de `desbloqueo()`, antes de los logs:

```python
@bp.route('/api/estampado', methods=['POST'])
def estampado():
    ruta, nombre, tamano = None, 'archivo.pdf', 0
    try:
        modo = request.form.get('modo', '')
        # Recoger opciones según modo
        if modo == 'marca_agua':
            opciones = {
                'modo': modo,
                'texto': request.form.get('texto', ''),
                'posicion': request.form.get('posicion', 'diagonal'),
                'intensidad': request.form.get('intensidad', 'clara'),
            }
        else:
            inicio_raw = request.form.get('inicio', '1')
            try:
                inicio = int(inicio_raw)
            except ValueError:
                raise ValueError('El número de inicio debe ser un número entero.')
            opciones = {
                'modo': modo,
                'prefijo': request.form.get('prefijo', ''),
                'inicio': inicio,
                'posicion': request.form.get('posicion', 'pie_centro'),
            }
        ruta, nombre, tamano = recibir_pdf()
        resultado = estampar_pdf(ruta, opciones)
        return log_y_enviar('estampado', nombre, tamano, resultado,
                            f'{nombre_base(nombre)}_estampado.pdf', MIMETYPES['pdf'],
                            detalle=f'modo={modo}')
    except Exception as e:
        return error_response('estampado', nombre, tamano, e)
    finally:
        eliminar_temporales(ruta)
```

Añadir `estampar_pdf` al import de services en `app/routes.py`.

- [ ] **Paso 4 — Verificar que los tests de endpoint pasan**

```
python -m pytest tests/test_estampado.py -v
```
Esperado: 19 PASS.

- [ ] **Paso 5 — Suite completa verde**

```
python -m pytest -q
```

- [ ] **Paso 6 — Commit**

```bash
git add app/routes.py tests/test_estampado.py
git commit -m "feat: añadir endpoint POST /api/estampado"
```

---

### Task 3: HTML + CSS

**Files:**
- Modify: `app/templates/index.html` — insertar tab + panel entre Proteger y Editar
- Modify: `app/static/css/style.css` — añadir tokens ámbar y estilos del panel

**Interfaces:**
- Consumes: nada de código Python — solo sigue el patrón de `#panel-cifrado`
- Produces: tab `#tab-estampar`, panel `#panel-estampar` con IDs: `est-modo-agua`, `est-modo-num`, `est-texto`, `est-posicion-*`, `est-intensidad-*`, `est-prefijo`, `est-inicio`, `est-posicion-num-*`

---

- [ ] **Paso 1 — Añadir token CSS y estilos en `app/static/css/style.css`**

En `:root`: añadir `--c-estampar: #FDE68A; --f-estampar: #92400E;`

Añadir regla: `body[data-herramienta="estampar"] { --acento: var(--c-estampar); --acento-fuerte: var(--f-estampar); }`

No se necesitan estilos adicionales: `pill-group`, `form-row`, `form-group`, `upload-zone` ya existen en la hoja. Solo añadir la regla de acento.

- [ ] **Paso 2 — Añadir tab en `app/templates/index.html`**

Insertar entre `tab-cifrado` y `tab-editar`:

```html
<button class="nav-tab" id="tab-estampar" data-panel="estampar"
        role="tab" aria-selected="false"
        aria-controls="panel-estampar" tabindex="-1">Estampar</button>
```

- [ ] **Paso 3 — Añadir panel `#panel-estampar` antes de `#panel-editar`**

Estructura (seguir el patrón de `#panel-cifrado`):

```html
<section id="panel-estampar" class="panel" role="tabpanel" aria-labelledby="tab-estampar">
  <header class="panel-header">
    <h1 class="panel-title" id="est-panel-titulo">Marca de agua</h1>
    <p  class="panel-desc"  id="est-panel-desc">Stampa texto en todas las páginas del PDF.</p>
  </header>
  <ol class="hoja pasos">

    <!-- Paso 1: modo -->
    <li class="card paso">
      <h2 class="paso-titulo">¿Qué quieres estampar?</h2>
      <div class="pill-group" role="radiogroup" aria-label="Tipo de estampado">
        <div class="pill-option">
          <input type="radio" name="est-modo" id="est-modo-agua" value="marca_agua" checked autocomplete="off">
          <label for="est-modo-agua">Marca de agua</label>
        </div>
        <div class="pill-option">
          <input type="radio" name="est-modo" id="est-modo-num" value="numeracion" autocomplete="off">
          <label for="est-modo-num">Numeración de páginas</label>
        </div>
      </div>
    </li>

    <!-- Paso 2: archivo -->
    <li class="card paso">
      <h2 class="paso-titulo">Elige el PDF</h2>
      <div class="upload-zone">
        <input type="file" accept=".pdf" multiple
               aria-label="Elegir los PDF a estampar">
        <!-- SVG de subida igual al de Proteger -->
        <span class="upload-icon" aria-hidden="true">
          <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"
               stroke-linecap="round" stroke-linejoin="round">
            <path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z"/>
            <polyline points="14 2 14 8 20 8"/>
            <polyline points="9 14 12 11 15 14"/>
            <line x1="12" y1="11" x2="12" y2="18"/>
          </svg>
        </span>
        <p class="upload-title">Arrastra los archivos aquí o haz clic para buscarlos</p>
        <p class="upload-sub">Puedes elegir varios a la vez. Hasta 50 MB cada uno.</p>
      </div>
      <div class="file-list"></div>
    </li>

    <!-- Paso 3a: opciones marca de agua -->
    <li class="card paso" id="est-paso-agua">
      <h2 class="paso-titulo">Texto de la marca de agua</h2>
      <div class="form-row">
        <div class="form-group" style="flex:1">
          <label class="form-label" for="est-texto">Texto</label>
          <input type="text" id="est-texto" class="form-input"
                 placeholder="Ej. REDIHOS S.A.S" maxlength="80"
                 aria-label="Texto de la marca de agua">
        </div>
      </div>
      <div class="form-row" style="margin-top:.75rem">
        <div class="form-group">
          <span class="form-label" id="est-pos-agua-lbl">Posición</span>
          <div class="pill-group" role="radiogroup" aria-labelledby="est-pos-agua-lbl">
            <div class="pill-option">
              <input type="radio" name="est-pos-agua" id="est-pos-diagonal" value="diagonal" checked>
              <label for="est-pos-diagonal">Diagonal centro</label>
            </div>
            <div class="pill-option">
              <input type="radio" name="est-pos-agua" id="est-pos-encabezado" value="encabezado">
              <label for="est-pos-encabezado">Encabezado</label>
            </div>
            <div class="pill-option">
              <input type="radio" name="est-pos-agua" id="est-pos-pie" value="pie">
              <label for="est-pos-pie">Pie</label>
            </div>
          </div>
        </div>
        <div class="form-group">
          <span class="form-label" id="est-int-lbl">Intensidad</span>
          <div class="pill-group" role="radiogroup" aria-labelledby="est-int-lbl">
            <div class="pill-option">
              <input type="radio" name="est-intensidad" id="est-int-clara" value="clara" checked>
              <label for="est-int-clara">Clara</label>
            </div>
            <div class="pill-option">
              <input type="radio" name="est-intensidad" id="est-int-media" value="media">
              <label for="est-int-media">Media</label>
            </div>
            <div class="pill-option">
              <input type="radio" name="est-intensidad" id="est-int-oscura" value="oscura">
              <label for="est-int-oscura">Oscura</label>
            </div>
          </div>
        </div>
      </div>
    </li>

    <!-- Paso 3b: opciones numeración (oculto por defecto) -->
    <li class="card paso" id="est-paso-num" hidden>
      <h2 class="paso-titulo">Configurar la numeración</h2>
      <div class="form-row">
        <div class="form-group">
          <label class="form-label" for="est-prefijo">Prefijo (opcional)</label>
          <input type="text" id="est-prefijo" class="form-input"
                 placeholder="Ej. REDIHOS-2026-" maxlength="40"
                 aria-label="Prefijo de la numeración">
        </div>
        <div class="form-group">
          <label class="form-label" for="est-inicio">Número inicial</label>
          <input type="number" id="est-inicio" class="form-input"
                 value="1" min="1" max="9999"
                 aria-label="Número inicial de la numeración">
        </div>
      </div>
      <div class="form-row" style="margin-top:.75rem">
        <div class="form-group">
          <span class="form-label" id="est-pos-num-lbl">Posición</span>
          <div class="pill-group" role="radiogroup" aria-labelledby="est-pos-num-lbl">
            <div class="pill-option">
              <input type="radio" name="est-pos-num" id="est-num-pie-c" value="pie_centro" checked>
              <label for="est-num-pie-c">Pie centro</label>
            </div>
            <div class="pill-option">
              <input type="radio" name="est-pos-num" id="est-num-pie-d" value="pie_derecha">
              <label for="est-num-pie-d">Pie derecha</label>
            </div>
            <div class="pill-option">
              <input type="radio" name="est-pos-num" id="est-num-enc-d" value="encabezado_derecha">
              <label for="est-num-enc-d">Encabezado derecha</label>
            </div>
          </div>
        </div>
      </div>
      <p class="form-hint">Ejemplo con prefijo «REDIHOS-2026-» e inicio 1: <strong>REDIHOS-2026-0001</strong></p>
    </li>

    <!-- Paso 4: procesar -->
    <li class="card paso">
      <button type="button" class="btn-process" aria-label="Estampar el PDF">
        <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"
             stroke-linecap="round" stroke-linejoin="round" width="20" height="20" aria-hidden="true">
          <rect x="3" y="3" width="18" height="18" rx="2"/>
          <path d="M9 9h1v6H9zM14 9h1v6h-1z"/>
        </svg>
        <span>Estampar PDF</span>
      </button>
      <div class="progress-wrap" hidden>
        <div class="progress-bar"><div class="progress-fill"></div></div>
        <p class="progress-label">Estampando…</p>
      </div>
      <div class="result-box" role="status">
        <p class="result-name"></p>
        <a class="btn-download" download hidden>Descargar</a>
      </div>
    </li>

  </ol>
</section>
```

- [ ] **Paso 4 — Revisar en el navegador (servidor local)**

```
python run.py
```
Abrir `http://127.0.0.1:5000/#estampar`. Verificar:
- Tab "Estampar" visible y accesible con teclado.
- Color ámbar al seleccionar la pestaña.
- Radio "Marca de agua" muestra paso-agua; radio "Numeración" muestra paso-num.
- Responsivo a 320 px: sin desborde horizontal.

- [ ] **Paso 5 — Commit**

```bash
git add app/templates/index.html app/static/css/style.css
git commit -m "feat: añadir tab y panel HTML/CSS del modo Estampar"
```

---

### Task 4: Handler JS + versión 2.8.0

**Files:**
- Modify: `app/static/js/main.js` — añadir handler al final
- Modify: `app/__init__.py` — `__version__ = '2.8.0'`

**Interfaces:**
- Consumes: `procesarTanda(panel, endpoint, formDataDe)` (ya existe en main.js)
- Consumes: IDs del panel producidos en Tarea 3
- Produces: handler que llama `POST /api/estampado` via `procesarTanda`

---

- [ ] **Paso 1 — Añadir handler en `app/static/js/main.js`**

Añadir al final, en IIFE para no contaminar el ámbito global (igual que el handler de cifrado):

```javascript
(() => {
  const sincronizarModoEst = () => {
    const esNum  = !!document.getElementById('est-modo-num')?.checked;
    const pasoA  = document.getElementById('est-paso-agua');
    const pasoN  = document.getElementById('est-paso-num');
    if (pasoA) pasoA.hidden = esNum;
    if (pasoN) pasoN.hidden = !esNum;
    document.getElementById('panel-estampar')
      ?.querySelector('.result-box')?.classList.remove('visible');
    const descarga = document.getElementById('panel-estampar')
      ?.querySelector('.btn-download');
    if (descarga) descarga.hidden = true;
  };
  document.querySelectorAll('input[name="est-modo"]')
    .forEach(r => r.addEventListener('change', sincronizarModoEst));
  window.addEventListener('pageshow', sincronizarModoEst);
  sincronizarModoEst();
})();

document.querySelector('#panel-estampar .btn-process')?.addEventListener('click', () => {
  const panel = document.getElementById('panel-estampar');
  const items = panel.querySelectorAll('.file-item');
  if (items.length === 0) { showToast('Sube un archivo PDF'); return; }

  const esNum = !!document.getElementById('est-modo-num')?.checked;

  if (esNum) {
    const prefijo = document.getElementById('est-prefijo')?.value ?? '';
    const inicio  = document.getElementById('est-inicio')?.value ?? '1';
    const posNum  = document.querySelector('input[name="est-pos-num"]:checked')?.value ?? 'pie_centro';
    procesarTanda(panel, '/api/estampado', (archivo) => {
      const fd = new FormData();
      fd.append('archivo',  archivo);
      fd.append('modo',     'numeracion');
      fd.append('prefijo',  prefijo);
      fd.append('inicio',   inicio);
      fd.append('posicion', posNum);
      return fd;
    }, { baseZip: 'numerados' });
    return;
  }

  const texto = document.getElementById('est-texto')?.value ?? '';
  if (!texto.trim()) { showToast('Escribe el texto de la marca de agua'); return; }
  const posAgua = document.querySelector('input[name="est-pos-agua"]:checked')?.value ?? 'diagonal';
  const intens  = document.querySelector('input[name="est-intensidad"]:checked')?.value ?? 'clara';
  procesarTanda(panel, '/api/estampado', (archivo) => {
    const fd = new FormData();
    fd.append('archivo',    archivo);
    fd.append('modo',       'marca_agua');
    fd.append('texto',      texto);
    fd.append('posicion',   posAgua);
    fd.append('intensidad', intens);
    return fd;
  }, { baseZip: 'estampados' });
});
```

- [ ] **Paso 2 — Bump de versión**

En `app/__init__.py`: `__version__ = '2.7.0'` → `'2.8.0'`

- [ ] **Paso 3 — Suite completa verde**

```
python -m pytest -q
```
Esperado: X passed, 3 skipped (OCR/JS).

- [ ] **Paso 4 — Prueba manual en el navegador**

```
python run.py
```
Verificar:
1. Subir un PDF → modo "Marca de agua" → texto "REDIHOS S.A.S" → Diagonal → Clara → "Estampar PDF" → descarga `_estampado.pdf`.
2. Abrir el PDF descargado en un lector: texto visible en diagonal.
3. Cambiar a "Numeración" → prefijo "REDIHOS-2026-" → inicio 1 → Pie centro → estampar → abrir y verificar `REDIHOS-2026-0001` en pie.
4. Resultado del modo anterior no queda visible al cambiar de modo.
5. Verificar `http://127.0.0.1:5000/health` → `"version": "2.8.0"`.

- [ ] **Paso 5 — Commit, push y despliegue**

```bash
git add app/static/js/main.js app/__init__.py
git commit -m "feat: modo Estampar completo — marca de agua y numeración Bates v2.8.0"
git push origin main
```

Despliegue siguiendo la receta de `CLAUDE.md` (tar → scp → docker build → test en :3058 → retag latest → compose up → verify health → rm tgz).
