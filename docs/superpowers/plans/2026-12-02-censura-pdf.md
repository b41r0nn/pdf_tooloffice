# Censura de PDF — Plan de implementación

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Agregar un modo "Censurar" al editor que elimine contenido PDF de forma irreversible usando PyMuPDF `add_redact_annot` / `apply_redactions`.

**Architecture:** Tercer modo en el editor de sesiones existente. Backend: dos nuevas funciones en `services.py` + tres nuevos endpoints en `routes_edicion.py`. Frontend: canvas de dibujo sobre la imagen renderizada de la página (mismo patrón que el modo "Corregir texto") con búsqueda de texto en todo el documento.

**Tech Stack:** Python / Flask / PyMuPDF 1.24.14 (ya instalado), vanilla JS, HTML/CSS.

**Spec:** `docs/superpowers/specs/2026-12-02-censura-pdf-design.md`

---

## Global Constraints

- Sin dependencias Python ni JS nuevas.
- Español en interfaz y en nombres de función/variable.
- Finales de línea LF (`.gitattributes` lo fuerza — verificar con `git ls-files --eol`).
- Scripts del navegador son clásicos (scope global compartido): todo código nuevo en JS va dentro de la IIFE existente de `editor.js`; no declarar `const`/`let`/`function` a nivel de módulo.
- `ValueError` → 400 con mensaje visible al usuario; cualquier otra excepción → 500 genérico.
- Accesibilidad AA: `<button>` reales, `aria-label`, foco visible, nada comunicado solo por color.
- Responsivo 320–1440 px.

---

## Review Focus

1. **Touch events en canvas:** `touchmove` necesita `e.preventDefault()` para evitar scroll mientras se dibuja, pero solo cuando el toque está activo sobre el canvas — si se llama siempre, bloquea el scroll general. → Verificar manualmente en dispositivo móvil tras la Tarea 4.
2. **Búsqueda truncada:** cuando los resultados superan `MAX_RESULTADOS_BUSQUEDA`, la respuesta incluye `truncado: true`. El test `test_endpoint_buscar_tope_resultados` (Tarea 2) verifica que el campo aparece; el frontend muestra aviso. → Tarea 2, paso 10.
3. **`marcasCensura` al cerrar sesión:** si el usuario dibuja marcas y cierra sin aplicar, el array debe vaciarse. → Tarea 4, paso de implementación de `cerrarSesion`.
4. **Páginas de tamaño no estándar (landscape, Letter):** `cssToPdf` divide por `img.clientWidth * anchoPdf`. El endpoint `/dimensiones` devuelve las dimensiones exactas de cada página. → `test_redactar_pagina_landscape` en Tarea 1.
5. **Texto en encodings no-ASCII (UTF-16, CIDFont):** `get_text()` puede devolver vacío pero los bytes crudos del content stream podrían seguir presentes en otra forma. `test_texto_no_en_bytes_del_archivo` cubre solo ASCII; documentar la limitación en el test. → Tarea 1, nota en `test_texto_no_en_bytes_del_archivo`.

---

## Mapa de archivos

| Archivo | Acción | Qué cambia |
|---|---|---|
| `app/services.py` | Modificar | Añadir `MAX_RESULTADOS_BUSQUEDA`, `redactar_pdf()`, `buscar_texto_en_pdf()` |
| `app/routes_edicion.py` | Modificar | Importar nuevas funciones; añadir `/dimensiones`, `/censurar`, `/buscar` |
| `app/templates/index.html` | Modificar | Tab "Censurar" (línea 569) + panel `#ed-vista-censurar` (tras línea 630) |
| `app/static/css/style.css` | Modificar | Tokens de color censurar + CSS del modo + `.btn-peligro` |
| `app/static/js/editor.js` | Modificar | Modo `'censurar'`: estado, canvas, búsqueda, aplicar, dispatcher de paginación |
| `tests/test_censura.py` | Crear | 17 pruebas: 12 de servicio + 5 de endpoints |

---

## Tarea 1 — Funciones Python de redacción

**Archivos:**
- Modificar: `app/services.py` (tras la línea de `MAX_ARCHIVOS_DIVISION = 500`)
- Crear: `tests/test_censura.py`

**Interfaces producidas:**
```python
MAX_RESULTADOS_BUSQUEDA: int = 500

def redactar_pdf(ruta: str, zonas: list[dict], limpiar_metadata: bool = False) -> bytes:
    # zonas = [{'pagina': int, 'bbox': [x0, y0, x1, y1]}, ...]
    # Raises ValueError para lista vacía, página fuera de rango, bbox inválido

def buscar_texto_en_pdf(ruta: str, texto: str) -> list[dict]:
    # Retorna [{'pagina': int, 'bbox': [x0, y0, x1, y1]}, ...]
    # texto vacío → []  |  trunca a MAX_RESULTADOS_BUSQUEDA
```

- [ ] **Paso 1 — Escribir los tests de servicio**

Crear `tests/test_censura.py` con los siguientes helpers y tests:

```python
import io
import pytest
import pymupdf as fitz
from tests.conftest import pdf_bytes, pixeles_oscuros
from app.services import redactar_pdf, buscar_texto_en_pdf

TEXTO_SECRETO = 'NIT 900.123.456'
BBOX_TEXTO    = [50.0, 85.0, 400.0, 115.0]   # cubre insert_text en (72, 100)

def _pdf_simple(texto=TEXTO_SECRETO, paginas=1):
    with fitz.open() as doc:
        for _ in range(paginas):
            doc.new_page().insert_text((72, 100), texto, fontsize=12)
        return doc.tobytes()

def _en_archivo(tmp_path, datos, nombre='entrada.pdf'):
    ruta = tmp_path / nombre
    ruta.write_bytes(datos)
    return str(ruta)
```

Tests de redacción:

```python
def test_redactar_elimina_texto_del_content_stream(tmp_path):
    ruta = _en_archivo(tmp_path, _pdf_simple())
    resultado = redactar_pdf(ruta, [{'pagina': 0, 'bbox': BBOX_TEXTO}])
    with fitz.open(stream=resultado) as doc:
        assert TEXTO_SECRETO not in doc[0].get_text()

def test_texto_no_en_bytes_del_archivo(tmp_path):
    # Cubre texto ASCII; tildes y UTF-16 pueden quedar en otra forma binaria
    ruta = _en_archivo(tmp_path, _pdf_simple('SECRETO123'))
    resultado = redactar_pdf(ruta, [{'pagina': 0, 'bbox': BBOX_TEXTO}])
    assert b'SECRETO123' not in resultado

def test_redactar_deja_rectangulo_visible(tmp_path):
    ruta = _en_archivo(tmp_path, _pdf_simple())
    resultado = redactar_pdf(ruta, [{'pagina': 0, 'bbox': BBOX_TEXTO}])
    # Al menos un trayecto de relleno negro en la zona
    oscuros = pixeles_oscuros(resultado, fitz.Rect(BBOX_TEXTO))
    assert oscuros > 10

def test_limpiar_metadata_vacia_campos(tmp_path):
    with fitz.open() as doc:
        doc.new_page().insert_text((72, 100), 'x', fontsize=12)
        doc.set_metadata({'author': 'Autor Original', 'title': 'Título'})
        datos = doc.tobytes()
    ruta = _en_archivo(tmp_path, datos)
    resultado = redactar_pdf(ruta, [{'pagina': 0, 'bbox': BBOX_TEXTO}], limpiar_metadata=True)
    with fitz.open(stream=resultado) as doc:
        assert all(not v for v in doc.metadata.values())

def test_limpiar_metadata_false_conserva(tmp_path):
    with fitz.open() as doc:
        doc.new_page().insert_text((72, 100), 'x', fontsize=12)
        doc.set_metadata({'author': 'Autor Conservado'})
        datos = doc.tobytes()
    ruta = _en_archivo(tmp_path, datos)
    resultado = redactar_pdf(ruta, [{'pagina': 0, 'bbox': BBOX_TEXTO}], limpiar_metadata=False)
    with fitz.open(stream=resultado) as doc:
        assert doc.metadata.get('author') == 'Autor Conservado'

def test_redactar_pagina_fuera_de_rango(tmp_path):
    ruta = _en_archivo(tmp_path, _pdf_simple())
    with pytest.raises(ValueError, match='página'):
        redactar_pdf(ruta, [{'pagina': 5, 'bbox': BBOX_TEXTO}])

def test_redactar_bbox_invalido_x(tmp_path):
    ruta = _en_archivo(tmp_path, _pdf_simple())
    with pytest.raises(ValueError):
        redactar_pdf(ruta, [{'pagina': 0, 'bbox': [200.0, 85.0, 50.0, 115.0]}])  # x1 < x0

def test_redactar_bbox_invalido_y(tmp_path):
    ruta = _en_archivo(tmp_path, _pdf_simple())
    with pytest.raises(ValueError):
        redactar_pdf(ruta, [{'pagina': 0, 'bbox': [50.0, 115.0, 200.0, 85.0]}])  # y1 < y0

def test_redactar_multiples_paginas(tmp_path):
    with fitz.open() as doc:
        for i in range(3):
            doc.new_page().insert_text((72, 100), f'SECRETO_PAG{i}', fontsize=12)
        ruta = _en_archivo(tmp_path, doc.tobytes())
    zonas = [{'pagina': i, 'bbox': BBOX_TEXTO} for i in range(3)]
    resultado = redactar_pdf(ruta, zonas)
    with fitz.open(stream=resultado) as doc:
        for i in range(3):
            assert f'SECRETO_PAG{i}' not in doc[i].get_text()

def test_redactar_pagina_escaneada_no_falla(tmp_path):
    with fitz.open() as doc:
        page = doc.new_page(width=595, height=842)
        pix = fitz.Pixmap(fitz.csRGB, fitz.IRect(0, 0, 10, 10), False)
        pix.set_rect(pix.irect, (200, 200, 200))
        page.insert_image(fitz.Rect(0, 0, 100, 100), pixmap=pix)
        ruta = _en_archivo(tmp_path, doc.tobytes())
    resultado = redactar_pdf(ruta, [{'pagina': 0, 'bbox': [10.0, 10.0, 80.0, 80.0]}])
    assert len(resultado) > 0

def test_redactar_pagina_landscape(tmp_path):
    # Página A4 apaisada (842 × 595 pt)
    with fitz.open() as doc:
        page = doc.new_page(width=842, height=595)
        page.insert_text((100, 300), 'SECRETO_LAND', fontsize=12)
        ruta = _en_archivo(tmp_path, doc.tobytes())
    resultado = redactar_pdf(ruta, [{'pagina': 0, 'bbox': [80.0, 285.0, 500.0, 315.0]}])
    with fitz.open(stream=resultado) as doc:
        assert 'SECRETO_LAND' not in doc[0].get_text()
```

Tests de búsqueda:

```python
def test_buscar_texto_encuentra_ocurrencias(tmp_path):
    ruta = _en_archivo(tmp_path, _pdf_simple(paginas=3))
    resultados = buscar_texto_en_pdf(ruta, TEXTO_SECRETO)
    assert len(resultados) == 3
    paginas = [r['pagina'] for r in resultados]
    assert paginas == [0, 1, 2]
    assert all(len(r['bbox']) == 4 for r in resultados)

def test_buscar_texto_no_encontrado(tmp_path):
    ruta = _en_archivo(tmp_path, _pdf_simple())
    assert buscar_texto_en_pdf(ruta, 'INEXISTENTE_XYZ') == []

def test_buscar_texto_vacio_retorna_vacio(tmp_path):
    ruta = _en_archivo(tmp_path, _pdf_simple())
    assert buscar_texto_en_pdf(ruta, '') == []
```

- [ ] **Paso 2 — Correr los tests para verificar que fallan**

```
python -m pytest tests/test_censura.py -v
```
Esperado: todos fallan con `ImportError` o `ModuleNotFoundError`.

- [ ] **Paso 3 — Implementar `redactar_pdf` y `buscar_texto_en_pdf` en `app/services.py`**

Agregar tras la línea `MAX_ARCHIVOS_DIVISION = 500`:
```python
MAX_RESULTADOS_BUSQUEDA = 500
```

`redactar_pdf(ruta, zonas, limpiar_metadata=False)`:
1. `if not zonas: raise ValueError('Se requiere al menos una zona para censurar')`
2. Abrir con `fitz.open(ruta)` (context manager).
3. Validar todas las zonas: `pagina` entero ≥ 0 y < `doc.page_count`; `bbox` lista de 4 números con `bbox[2] > bbox[0]` y `bbox[3] > bbox[1]`. Mensaje de error legible en español.
4. Agrupar zonas por página con `por_pagina = {}`.
5. Para cada `(num_pagina, bboxes)` en `por_pagina`: llamar `add_redact_annot(fitz.Rect(bbox))` por cada bbox, luego `apply_redactions(images=fitz.PDF_REDACT_IMAGE_PIXELS, graphics=0)` una vez.
6. Si `limpiar_metadata`: `doc.set_metadata({})`.
7. Retornar `doc.tobytes(garbage=3, deflate=True)`.

`buscar_texto_en_pdf(ruta, texto)`:
1. `if not texto: return []`
2. `resultados = []`; abrir con `fitz.open(ruta)`.
3. `for i, pagina in enumerate(doc): for rect in pagina.search_for(texto, quads=False):`
4. Agregar `{'pagina': i, 'bbox': [rect.x0, rect.y0, rect.x1, rect.y1]}`.
5. Si `len(resultados) >= MAX_RESULTADOS_BUSQUEDA`: retornar ya.
6. Retornar `resultados`.

- [ ] **Paso 4 — Correr los tests de servicio**

```
python -m pytest tests/test_censura.py -v -k "not endpoint"
```
Esperado: 14 PASSED.

- [ ] **Paso 5 — Commit**

```bash
git add app/services.py tests/test_censura.py
git commit -m "feat: añadir redactar_pdf y buscar_texto_en_pdf en services"
```

---

## Tarea 2 — Endpoints Flask

**Archivos:**
- Modificar: `app/routes_edicion.py`
- Modificar: `tests/test_censura.py` (añadir sección de endpoints)

**Interfaces consumidas:** `redactar_pdf`, `buscar_texto_en_pdf` de Tarea 1.

**Interfaces producidas:**
```
GET  /api/edicion/<id>/paginas/<n>/dimensiones → {ancho, alto, escaneada}
POST /api/edicion/<id>/censurar   body: {zonas, limpiar_metadata} → {id, nombre, version, paginas, puede_deshacer}
POST /api/edicion/<id>/buscar     body: {texto} → {resultados, total, truncado}
```

- [ ] **Paso 6 — Añadir tests de endpoints a `tests/test_censura.py`**

Añadir al final del archivo:

```python
import io
from tests.conftest import ADMIN   # noqa: F811

def _crear_sesion(client):
    datos = _pdf_simple()
    resp = client.post(
        '/api/edicion',
        data={'archivo': (io.BytesIO(datos), 'test.pdf')},
        content_type='multipart/form-data',
    )
    assert resp.status_code == 201
    return resp.get_json()['id']


def test_endpoint_dimensiones(client):
    sid = _crear_sesion(client)
    resp = client.get(f'/api/edicion/{sid}/paginas/0/dimensiones')
    assert resp.status_code == 200
    datos = resp.get_json()
    assert datos['ancho'] > 0 and datos['alto'] > 0
    assert 'escaneada' in datos


def test_endpoint_censurar_200(client):
    sid = _crear_sesion(client)
    resp = client.post(
        f'/api/edicion/{sid}/censurar',
        json={'zonas': [{'pagina': 0, 'bbox': BBOX_TEXTO}], 'limpiar_metadata': False},
    )
    assert resp.status_code == 200
    assert resp.get_json()['version'] == 2


def test_endpoint_censurar_zonas_vacias(client):
    sid = _crear_sesion(client)
    resp = client.post(
        f'/api/edicion/{sid}/censurar',
        json={'zonas': [], 'limpiar_metadata': False},
    )
    assert resp.status_code == 400


def test_endpoint_buscar_200(client):
    sid = _crear_sesion(client)
    resp = client.post(f'/api/edicion/{sid}/buscar', json={'texto': 'NIT'})
    assert resp.status_code == 200
    datos = resp.get_json()
    assert 'resultados' in datos and 'total' in datos and 'truncado' in datos


def test_endpoint_buscar_texto_corto(client):
    sid = _crear_sesion(client)
    resp = client.post(f'/api/edicion/{sid}/buscar', json={'texto': 'a'})
    assert resp.status_code == 400


def test_endpoint_buscar_tope_resultados(client, monkeypatch):
    # Cuando buscar_texto_en_pdf devuelve exactamente MAX_RESULTADOS_BUSQUEDA,
    # el endpoint marca truncado=True en la respuesta.
    from app import services as svc
    monkeypatch.setattr(svc, 'MAX_RESULTADOS_BUSQUEDA', 2)
    # Crear sesión con PDF de 3 páginas (cada una con el texto buscado)
    with fitz.open() as doc:
        for _ in range(3):
            doc.new_page().insert_text((72, 100), 'X', fontsize=12)
        datos = doc.tobytes()
    resp_ses = client.post(
        '/api/edicion',
        data={'archivo': (io.BytesIO(datos), 'multi.pdf')},
        content_type='multipart/form-data',
    )
    sid = resp_ses.get_json()['id']
    resp = client.post(f'/api/edicion/{sid}/buscar', json={'texto': 'X'})
    assert resp.status_code == 200
    assert resp.get_json()['truncado'] is True
```

- [ ] **Paso 7 — Correr los tests para verificar que fallan**

```
python -m pytest tests/test_censura.py::test_endpoint_dimensiones tests/test_censura.py::test_endpoint_censurar_200 -v
```
Esperado: FAILED con 404.

- [ ] **Paso 8 — Implementar los tres endpoints en `app/routes_edicion.py`**

Añadir en el bloque de imports:
```python
from .services import abrir_pdf, aplanar_pdf, redactar_pdf, buscar_texto_en_pdf, MAX_RESULTADOS_BUSQUEDA
```

**`GET /api/edicion/<id>/paginas/<n>/dimensiones`**

```python
@bp_edicion.route('/<sesion_id>/paginas/<int:pagina>/dimensiones', methods=['GET'])
def dimensiones_pagina(sesion_id, pagina):
    sesion = _sesion(sesion_id)
    try:
        with fitz.open(sesion.ruta_actual) as doc:
            if pagina >= doc.page_count:
                raise ValueError(f'Página {pagina + 1} fuera de rango')
            page = doc.load_page(pagina)
            rect = page.rect
            escaneada = not page.get_text().strip() and bool(page.get_images())
        return jsonify({'ancho': rect.width, 'alto': rect.height, 'escaneada': escaneada})
    except ValueError as e:
        return jsonify({'error': sanitizar_error(str(e))}), 400
```

**`POST /api/edicion/<id>/censurar`**

```python
@bp_edicion.route('/<sesion_id>/censurar', methods=['POST'])
def censurar(sesion_id):
    sesion = _sesion(sesion_id)
    datos = request.get_json(silent=True) or {}
    try:
        zonas = datos.get('zonas')
        limpiar = bool(datos.get('limpiar_metadata', False))
        if not isinstance(zonas, list) or not zonas:
            raise ValueError('Se requiere al menos una zona para censurar')
        # Validación de estructura mínima (redactar_pdf valida rangos y bbox)
        for z in zonas:
            if not isinstance(z, dict) or 'pagina' not in z or 'bbox' not in z:
                raise ValueError('Cada zona debe tener "pagina" y "bbox"')
            if not isinstance(z['pagina'], int) or isinstance(z['pagina'], bool):
                raise ValueError('"pagina" debe ser un entero')
            bbox = z['bbox']
            if (not isinstance(bbox, list) or len(bbox) != 4
                    or not all(isinstance(v, (int, float)) and not isinstance(v, bool) for v in bbox)):
                raise ValueError('"bbox" debe ser una lista de 4 números')
        with sesion.bloqueo():
            resultado = redactar_pdf(sesion.ruta_actual, zonas, limpiar_metadata=limpiar)
            sesion.guardar_version(resultado)
        paginas_afectadas = len({z['pagina'] for z in zonas})
        registrar_log_seguro('censura', sesion.nombre, len(resultado), 'exito',
                             f'{len(zonas)} zona(s) en {paginas_afectadas} página(s); metadata={limpiar}')
        return jsonify({'ok': True, **_info(sesion)})
    except (SesionNoEncontrada, SesionOcupada):
        raise
    except Exception as e:
        return error_response('censura', sesion.nombre, 0, e)
```

**`POST /api/edicion/<id>/buscar`**

```python
@bp_edicion.route('/<sesion_id>/buscar', methods=['POST'])
def buscar_en_sesion(sesion_id):
    sesion = _sesion(sesion_id)
    datos = request.get_json(silent=True) or {}
    try:
        texto = datos.get('texto', '')
        if not isinstance(texto, str):
            raise ValueError('"texto" debe ser texto')
        texto = texto.strip()
        if len(texto) < 2:
            raise ValueError('El texto de búsqueda debe tener al menos 2 caracteres')
        if len(texto) > 200:
            raise ValueError('El texto de búsqueda no puede superar 200 caracteres')
        if any(c < '\x20' for c in texto):
            raise ValueError('El texto de búsqueda contiene caracteres no válidos')
        resultados = buscar_texto_en_pdf(sesion.ruta_actual, texto)
        truncado = len(resultados) >= MAX_RESULTADOS_BUSQUEDA
        return jsonify({'resultados': resultados, 'total': len(resultados), 'truncado': truncado})
    except (SesionNoEncontrada, SesionOcupada):
        raise
    except Exception as e:
        return error_response('buscar', sesion.nombre, 0, e)
```

- [ ] **Paso 9 — Correr la suite completa**

```
python -m pytest tests/test_censura.py -v
```
Esperado: 17 PASSED.

- [ ] **Paso 10 — Correr la suite completa del proyecto**

```
python -m pytest -q
```
Esperado: todos los tests existentes siguen en verde.

- [ ] **Paso 11 — Commit**

```bash
git add app/routes_edicion.py tests/test_censura.py
git commit -m "feat: añadir endpoints /dimensiones, /censurar y /buscar al editor"
```

---

## Tarea 3 — HTML + CSS del modo censurar

**Archivos:**
- Modificar: `app/templates/index.html`
- Modificar: `app/static/css/style.css`

**Interfaces consumidas:** IDs del HTML referenciados por `editor.js` en la Tarea 4.

**Interfaces producidas:** Los siguientes IDs disponibles en el DOM:
`ed-vista-censurar`, `ed-img-censura`, `ed-canvas-censura`, `ed-buscar-texto`, `ed-buscar-btn`, `ed-buscar-resultado`, `ed-censura-contador`, `ed-censura-borrar-todo`, `ed-limpiar-metadata`, `ed-censura-aplicar`.

- [ ] **Paso 12 — Añadir el tab "Censurar" en `index.html`**

Tras la línea:
```html
          <button type="button" class="ed-modo" data-modo="texto" role="tab" aria-selected="false">Corregir texto</button>
```
Añadir:
```html
          <button type="button" class="ed-modo" data-modo="censurar" role="tab" aria-selected="false">Censurar</button>
```

- [ ] **Paso 13 — Añadir el panel `#ed-vista-censurar` en `index.html`**

Tras el cierre de `#ed-vista-texto` (línea que contiene `</div>` inmediatamente antes de `</div>` que cierra `#ed-espacio`), añadir:

```html
      <div id="ed-vista-censurar" hidden>
        <div class="ed-aviso ed-aviso-censura" role="note">
          ⚠ La censura es permanente e irreversible. Usa <strong>Deshacer</strong> para volver al estado anterior si te equivocas.
        </div>
        <div class="ed-buscar-censura">
          <label for="ed-buscar-texto" class="form-label">Buscar y marcar en todo el documento:</label>
          <div class="ed-buscar-fila">
            <input id="ed-buscar-texto" type="text" class="form-input" autocomplete="off"
                   placeholder="Escribe el texto exacto a censurar" maxlength="200">
            <button type="button" class="btn-secondary" id="ed-buscar-btn"
                    aria-label="Buscar texto en el documento y marcar todas las ocurrencias">Buscar</button>
          </div>
          <p id="ed-buscar-resultado" aria-live="polite" class="form-hint" hidden></p>
        </div>
        <div class="ed-texto-barra">
          <div class="ed-paginador">
            <button type="button" class="btn-secondary btn-icono" id="ed-prev-censura" aria-label="Página anterior">‹</button>
            <span>Pág.</span>
            <input id="ed-pagina-censura" type="number" min="1" class="ed-pagina-input" aria-label="Número de página">
            <span>de <span id="ed-total-censura">—</span></span>
            <button type="button" class="btn-secondary btn-icono" id="ed-next-censura" aria-label="Página siguiente">›</button>
          </div>
          <span class="form-hint">Arrastra para marcar una zona a censurar</span>
        </div>
        <div id="ed-aviso-censura-pag" class="ed-aviso" hidden></div>
        <div id="ed-escenario-censura-wrap">
          <div id="ed-escenario-censura" class="ed-escenario">
            <img id="ed-img-censura" alt="Página del PDF">
            <canvas id="ed-canvas-censura"
                    aria-label="Área de dibujo — arrastra para marcar zonas a censurar"
                    role="img"></canvas>
          </div>
        </div>
        <div class="ed-censura-pie">
          <span id="ed-censura-contador" aria-live="polite" class="form-hint"></span>
          <button type="button" class="btn-secondary" id="ed-censura-borrar-todo"
                  aria-label="Borrar todas las marcas pendientes">Borrar marcas</button>
          <label class="check ed-check">
            <input type="checkbox" id="ed-limpiar-metadata">
            Limpiar metadatos del documento (autor, título, etc.)
          </label>
          <button type="button" class="btn-primary btn-peligro" id="ed-censura-aplicar">
            Aplicar censura
          </button>
        </div>
      </div>
```

**Nota:** `#ed-vista-censurar` tiene sus propios controles de paginación (`ed-prev-censura`, `ed-next-censura`, `ed-pagina-censura`, `ed-total-censura`) para no compartir IDs con el modo texto — así el JS los maneja independientemente sin dispatcher de IDs.

- [ ] **Paso 14 — Añadir tokens de color y CSS en `app/static/css/style.css`**

**En el bloque `:root` (tras la línea `--c-editar: #FFE066; --f-editar: #856400;`):**
```css
  --c-censurar:   #C4B5FD;  --f-censurar:   #6B21A8;
```

**En el bloque de selectores `body[data-herramienta=...]` (tras la línea de `editar`):**
```css
body[data-herramienta="censurar"]  { --acento: var(--c-censurar);  --acento-fuerte: var(--f-censurar); }
```

**Nuevas reglas CSS (añadir tras el último bloque `.ed-modo`):**
```css
/* ── Modo censurar ── */
.ed-aviso-censura {
  padding: 10px 14px;
  border-radius: 10px;
  background: color-mix(in srgb, var(--f-censurar) 12%, var(--campo));
  border: 1px solid color-mix(in srgb, var(--f-censurar) 35%, transparent);
  color: var(--f-censurar);
  font-size: 14px;
  margin-bottom: 12px;
}

.ed-buscar-censura { margin-bottom: 14px; }
.ed-buscar-fila { display: flex; gap: 8px; margin-top: 6px; }
.ed-buscar-fila .form-input { flex: 1; }

#ed-escenario-censura-wrap { position: relative; }

#ed-escenario-censura {
  position: relative;
  display: inline-block;
  max-width: 100%;
}

#ed-img-censura {
  display: block;
  max-width: 100%;
  height: auto;
  border-radius: 8px;
}

#ed-canvas-censura {
  position: absolute;
  top: 0; left: 0;
  width: 100%; height: 100%;
  cursor: crosshair;
  border-radius: 8px;
}

.ed-censura-pie {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 10px;
  margin-top: 14px;
  padding-top: 14px;
  border-top: 1px solid var(--relleno);
}

.btn-peligro {
  background: var(--f-censurar);
  color: #fff;
}
.btn-peligro:hover { filter: brightness(1.1); }

@media (max-width: 600px) {
  .ed-buscar-fila { flex-direction: column; }
  .ed-censura-pie { flex-direction: column; align-items: stretch; }
}
```

- [ ] **Paso 15 — Verificar visualmente en el navegador local**

```
FLASK_HOST=127.0.0.1 FLASK_PORT=5077 python run.py
```
Abrir `http://127.0.0.1:5077`, ir a Editar PDF, verificar que el tab "Censurar" aparece y el panel se muestra al hacer clic.

- [ ] **Paso 16 — Commit**

```bash
git add app/templates/index.html app/static/css/style.css
git commit -m "feat: añadir tab y panel HTML/CSS del modo censurar"
```

---

## Tarea 4 — JavaScript del modo censurar

**Archivos:**
- Modificar: `app/static/js/editor.js` (dentro de la IIFE existente)

**Interfaces consumidas:**
- `GET /api/edicion/<id>/paginas/<n>/dimensiones` → `{ancho, alto, escaneada}`
- `GET /api/edicion/<id>/paginas/<n>/imagen?dpi=N&v=V` → imagen PNG
- `POST /api/edicion/<id>/censurar` → info de sesión
- `POST /api/edicion/<id>/buscar` → `{resultados, total, truncado}`
- IDs del HTML de Tarea 3

**Cambios a funciones existentes:**
- `estado`: añadir `marcasCensura`, `versionCensura`, `dibujando`
- `cerrarSesion()`: añadir `marcasCensura.length = 0`
- `cambiarModo()`: manejar modo `'censurar'`
- Listener resize: invocar `cargarPaginaCensura` cuando corresponde
- Línea 620 (`const pendiente = ...`): añadir `'censurar'` como modo no-anotar

- [ ] **Paso 17 — Añadir el estado y las referencias DOM del modo censurar**

Dentro de la IIFE, **tras** la declaración del objeto `estado`:

Añadir al objeto `estado`:
```js
marcasCensura: [],   // [{pagina, bbox:[x0,y0,x1,y1]}]
versionCensura: null,
dibujando: { activo: false, x0: 0, y0: 0, x1: 0, y1: 0 },
```

Añadir referencias DOM (en el bloque de `const $ = ...`):
```js
const vistaCensura    = $('ed-vista-censurar');
const imgCensura      = $('ed-img-censura');
const canvasCensura   = $('ed-canvas-censura');
const inputBuscar     = $('ed-buscar-texto');
const btnBuscar       = $('ed-buscar-btn');
const lblBuscarRes    = $('ed-buscar-resultado');
const inputPaginaC    = $('ed-pagina-censura');
const lblTotalC       = $('ed-total-censura');
const btnPrevC        = $('ed-prev-censura');
const btnNextC        = $('ed-next-censura');
const lblContadorC    = $('ed-censura-contador');
const btnBorrarTodo   = $('ed-censura-borrar-todo');
const chkMetadata     = $('ed-limpiar-metadata');
const btnAplicarC     = $('ed-censura-aplicar');
const avisoCensuraPag = $('ed-aviso-censura-pag');
```

- [ ] **Paso 18 — Implementar `cargarPaginaCensura(pagina)` y `dibujarCanvas()`**

`cargarPaginaCensura(pagina)`:
1. Clampear pagina al rango válido; actualizar `estado.pagina`.
2. Actualizar `inputPaginaC.value`, `lblTotalC.textContent`, `btnPrevC.disabled`, `btnNextC.disabled`.
3. `setOcupado(true, 'Cargando página…')`.
4. Llamar `await api(\`/${s.id}/paginas/${pagina}/dimensiones\`)` → `{ancho, alto, escaneada}`.
5. Calcular `dpi = dpiParaPantalla(ancho)` (reutilizar la función existente).
6. Cargar `imgCensura.src = \`${API}/${s.id}/paginas/${pagina}/imagen?dpi=${dpi}&v=${s.version}\``.
7. En el `onload` de la imagen: ajustar canvas — `canvasCensura.width = imgCensura.naturalWidth; canvasCensura.height = imgCensura.naturalHeight; canvasCensura.style.width = imgCensura.clientWidth + 'px'; canvasCensura.style.height = imgCensura.clientHeight + 'px'`.
8. Llamar `dibujarCanvas()`.
9. Actualizar `estado.versionCensura = \`${s.version}:${pagina}\``.
10. Si `escaneada`: mostrar `avisoCensuraPag` con "Esta página es una imagen escaneada. La censura tapará la zona visualmente, pero no hay texto real que eliminar del archivo."; else ocultar.
11. `setOcupado(false)`.

`dibujarCanvas()`:
1. `const ctx = canvasCensura.getContext('2d'); ctx.clearRect(0, 0, canvasCensura.width, canvasCensura.height)`.
2. `const sx = canvasCensura.width / imgCensura.clientWidth` (escala canvas→CSS).
3. Para cada marca en `estado.marcasCensura` donde `marca.pagina === estado.pagina`: convertir bbox de puntos PDF a píxeles de canvas: `cx0 = marca.bbox[0] / ancho * canvasCensura.width`, etc. (donde `ancho` = ancho PDF de la página, obtenido de la última llamada a `/dimensiones`, guardar en `estado.anchoPdfActual` y `estado.altoPdfActual`). Dibujar `fillStyle = 'rgba(200,0,0,0.35)'` y `strokeStyle = 'rgba(180,0,0,0.9)'` con `lineWidth = 2`.
4. Si `estado.dibujando.activo`: dibujar el rectángulo en curso con `setLineDash([6,3])`.

- [ ] **Paso 19 — Implementar los eventos del canvas (dibujo de rectángulos)**

Función `cssToPdf(cssX, cssY)`:
```js
function cssToPdf(cssX, cssY) {
  return [
    (cssX / imgCensura.clientWidth)  * estado.anchoPdfActual,
    (cssY / imgCensura.clientHeight) * estado.altoPdfActual,
  ];
}
```

Eventos `mousedown/mousemove/mouseup` y `touchstart/touchmove/touchend` sobre `canvasCensura`:
- `mousedown`/`touchstart`: `estado.dibujando = {activo:true, x0:offsetX, y0:offsetY, x1:offsetX, y1:offsetY}`. Para touch: `e.preventDefault()` y leer desde `e.touches[0]` con `getBoundingClientRect`.
- `mousemove`/`touchmove`: actualizar `x1, y1`; `dibujarCanvas()`. Para touch: `e.preventDefault()` solo si `estado.dibujando.activo`.
- `mouseup`/`touchend`: `estado.dibujando.activo = false`; verificar área mínima en PDF de ≥ 10×10 pt; si pasa, `estado.marcasCensura.push({pagina: estado.pagina, bbox: [px0,py0,px1,py1]})` (con `px < px2`, `py < py2`); `dibujarCanvas()`; `actualizarContadorCensura()`.

`actualizarContadorCensura()`:
```js
function actualizarContadorCensura() {
  const n = estado.marcasCensura.length;
  const p = new Set(estado.marcasCensura.map(m => m.pagina)).size;
  lblContadorC.textContent = n ? `${n} zona(s) pendiente(s) en ${p} página(s)` : 'Sin marcas pendientes';
  btnAplicarC.disabled = n === 0;
}
```

- [ ] **Paso 20 — Implementar `buscarYMarcar()` y `aplicarCensura()`**

`buscarYMarcar()`:
1. `const texto = inputBuscar.value.trim(); if (!texto) return`.
2. `setOcupado(true, 'Buscando…')`.
3. Llamar `await api(\`/${s.id}/buscar\`, {method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify({texto})})`.
4. Agregar todos los `resultados` a `estado.marcasCensura`.
5. Actualizar `lblBuscarRes.textContent` (nunca `innerHTML`) — sin interpolar el texto buscado: `"${datos.total} ocurrencia(s) marcada(s) en ${paginas} página(s)."` Si 0: `"No se encontró el texto en el documento."`. Si `datos.truncado`: añadir `" (se muestran las primeras ${MAX_RESULTADOS_BUSQUEDA})"`.
6. `lblBuscarRes.hidden = false`.
7. Recargue la página actual con `cargarPaginaCensura(estado.pagina)`.
8. `actualizarContadorCensura()`.

`aplicarCensura()`:
1. Si `estado.marcasCensura.length === 0`: `showToast('No hay zonas marcadas para censurar')`.
2. `setOcupado(true, 'Aplicando censura…')`.
3. Llamar `await api(\`/${s.id}/censurar\`, {method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify({zonas: estado.marcasCensura, limpiar_metadata: chkMetadata.checked})})`.
4. `estado.marcasCensura = []; estado.versionCensura = null`.
5. `aplicarSesion(resp)`.
6. `actualizarContadorCensura()`.
7. `await cargarPaginaCensura(estado.pagina)`.
8. `showToast('Censura aplicada ✓')`.

- [ ] **Paso 21 — Integrar el modo censurar en `cambiarModo()` y en los listeners existentes**

En `cambiarModo(modo, forzar)`, en el bloque que maneja `vistaAnotar.hidden`, `vistaTexto.hidden`:
- Añadir: `vistaCensura.hidden = modo !== 'censurar'`.
- En la rama `else` (modos no-anotar), cambiar:
  ```js
  if (modo === 'censurar') await cargarPaginaCensura(estado.pagina);
  else                     await cargarPaginaTexto(estado.pagina);
  ```
- Cuando se sale del modo censurar y `estado.marcasCensura.length > 0`: mismo patrón de doble confirmación que el visor — aviso en primer clic, limpiar en segundo.

En `cerrarSesion()`: añadir `estado.marcasCensura = []; estado.versionCensura = null;` antes del `espacio.hidden = true`.

En el listener del tab `editar` (línea ~620):
```js
// Antes: const pendiente = estado.modo === 'anotar' ? ... : !estado.versionTexto;
const pendiente = estado.modo === 'anotar'
  ? estado.versionVisor !== s.version
  : estado.modo === 'censurar'
    ? !estado.versionCensura
    : !estado.versionTexto;
```

Añadir listeners específicos del modo censurar:
```js
btnPrevC.addEventListener('click',  () => cargarPaginaCensura(estado.pagina - 1));
btnNextC.addEventListener('click',  () => cargarPaginaCensura(estado.pagina + 1));
inputPaginaC.addEventListener('change', () => {
  const n = parseInt(inputPaginaC.value, 10);
  if (Number.isFinite(n)) cargarPaginaCensura(n - 1);
});
btnBuscar.addEventListener('click', buscarYMarcar);
inputBuscar.addEventListener('keydown', e => { if (e.key === 'Enter') { e.preventDefault(); buscarYMarcar(); } });
btnBorrarTodo.addEventListener('click', () => { estado.marcasCensura = []; dibujarCanvas(); actualizarContadorCensura(); });
btnAplicarC.addEventListener('click', aplicarCensura);
```

En el listener `resize` (línea ~611), añadir rama:
```js
if (estado.sesion && estado.modo === 'censurar' && !vistaCensura.hidden) cargarPaginaCensura(estado.pagina);
```

- [ ] **Paso 22 — Verificar la feature completa en el navegador local**

```
FLASK_HOST=127.0.0.1 FLASK_PORT=5077 python run.py
```

Checklist manual:
- [ ] Tab "Censurar" aparece y es accesible con teclado.
- [ ] Cargar un PDF, cambiar a "Censurar": se renderiza la página con instrucción de arrastrar.
- [ ] Arrastrar: aparece rectángulo rojo translúcido; al soltar se fija.
- [ ] El contador muestra "1 zona pendiente en 1 página".
- [ ] Buscar "texto": si está en el doc, aparecen las marcas y el contador se actualiza.
- [ ] "Borrar marcas" limpia todas.
- [ ] "Aplicar censura": la versión sube a 2, las marcas desaparecen y el texto censurado no es seleccionable.
- [ ] "Deshacer" vuelve a versión 1 con el texto recuperado.
- [ ] "Descargar" entrega el PDF con la censura aplicada.
- [ ] Verificar de 320 px a 1440 px sin desbordes.
- [ ] Verificar en touch (o DevTools móvil): arrastrar funciona, el scroll de la página no se bloquea fuera del canvas.

- [ ] **Paso 23 — Correr la suite completa**

```
python -m pytest -q
```
Esperado: todos los tests en verde (incluidos los 17 nuevos).

- [ ] **Paso 24 — Commit final**

```bash
git add app/static/js/editor.js
git commit -m "feat: modo censurar en el editor — redacción irreversible y búsqueda de texto"
```

---

## Cierre del sprint

- [ ] Actualizar `__version__` en `app/__init__.py` a `2.7.0`.
- [ ] Actualizar `README.md`: sección del Editor de PDF, agregar el modo Censurar en la tabla de herramientas y en el Changelog.
- [ ] Actualizar la memoria `pdf-tooloffice` con el nuevo estado.
- [ ] Confirmar suite verde y desplegar según la receta de `CLAUDE.md`.
