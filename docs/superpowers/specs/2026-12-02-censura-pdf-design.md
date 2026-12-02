# Diseño: Modo "Censurar" en el editor de PDF

**Fecha:** 2026-12-02
**Versión objetivo:** 2.7.0
**Autor:** Bairon Nicolas Calle Rivera

---

## Intención y por qué

REDIHOS maneja documentos con datos sensibles (NITs, números de cuenta, nombres de pacientes, valores de contratos) que a veces hay que compartir con terceros con partes ocultas. La censura "de verdad" exige que el texto desaparezca del archivo, no que quede cubierto con un rectángulo negro pintado encima: un PDF con texto tapado visualmente sigue entregando ese texto al copiar/pegar o al buscarlo con `Ctrl+F`.

El estándar ISO 32000-1 §12.5.6.23 define las anotaciones `/Redact` exactamente para esto: marcar zonas, aplicar de forma irreversible eliminando el contenido del content stream y rellenando con un rectángulo sólido.

---

## Objetivos

1. El usuario puede dibujar rectángulos sobre cualquier página para marcar zonas a censurar.
2. El usuario puede buscar texto en todo el documento y marcar todas sus ocurrencias de golpe.
3. Las marcas pendientes son visibles (previsualización en rojo translúcido) antes de aplicar.
4. Al aplicar, el contenido es eliminado de forma **irreversible** del content stream del PDF.
5. El botón "Deshacer" retrocede a la versión anterior (antes de la censura): la censura no es deshacer dentro de la misma versión, sino crear una nueva versión desde la que ya no se puede "recuperar" el texto.
6. El usuario puede limpiar los metadatos del documento (Autor, Título, Creador, etc.) al aplicar.
7. La integración reutiliza el sistema de sesiones/versiones existente sin cambios en ese núcleo.

## No-objetivos

- No censura automática (reconocimiento de entidades, NLP, regex).
- No censura en PDFs escaneados donde el "texto" es una imagen: el rectángulo se pinta, pero no hay texto en el content stream que eliminar. Se avisa al usuario.
- No censura en lote de varios archivos (eso es un sprint distinto).

## Anti-objetivos (que harían que esto sea un fracaso aunque "funcione")

- Dar una falsa sensación de seguridad: si la función se usa y el texto sigue recuperable, es un fallo de seguridad real.
- Romper los otros modos del editor (anotar, corregir texto) o el sistema de versiones.

---

## Restricciones

- Sin dependencias Python nuevas: PyMuPDF ya tiene `add_redact_annot` / `apply_redactions`.
- Sin dependencias JS nuevas: todo en vanilla JS clásico.
- Los scripts del navegador comparten ámbito global: no declarar `const`/`let`/`function` a nivel de módulo fuera de una IIFE.
- Español en toda la interfaz y en los nombres de función.
- Finales de línea LF (`.gitattributes` lo fuerza).
- Accesibilidad AA: controles `<button>` reales, `aria-label`, foco visible.
- Responsivo de 320 a 1440 px.

---

## Opciones evaluadas

| Opción | Redacción irreversible | Autoalojado | Licencia | Nueva dep. |
|---|---|---|---|---|
| **PyMuPDF** `add_redact_annot` + `apply_redactions` | ✅ | ✅ | AGPL (ya usada) | ❌ |
| pikepdf | ✅ | ✅ | MIT | ⚠️ sí |
| QPDF via subprocess | ✅ | ✅ | Apache-2.0 | ⚠️ binario |
| pdf-redact-tools (Guardian) | ✅ (convierte a imagen, destructivo total) | ✅ | MIT | ⚠️ sí |
| Adobe PDF Services API | ✅ | ❌ cloud | Comercial | ⚠️ sí |
| Redactable.ai | ✅ | ❌ cloud | SaaS $29+/mes | ⚠️ sí |

**Elegida: PyMuPDF.** Ya es una dependencia del proyecto, implementa correctamente la spec ISO 32000, y el código es directo.

### Enfoques de UI evaluados

**A — Tercer modo en el editor (elegido):** nuevo tab "Censurar" junto a "Anotar" y "Corregir texto". Renderiza la página como imagen (infraestructura ya existente), canvas overlay para dibujar. Integra con versiones y deshacer.

**B — Herramienta independiente:** nueva pestaña al nivel de Comprimir/Dividir. Más simple, pero el usuario no puede combinar censura con firma o corrección en el mismo flujo.

**C — Integración con PDF.js via anotaciones /Redact:** PDF.js 6.4.x no expone herramienta de redacción nativa. Requeriría parchear el visor. Frágil.

---

## Diseño

### Backend — dos funciones nuevas en `services.py`

#### `redactar_pdf(ruta, zonas, limpiar_metadata=False) → bytes`

```
zonas = [
  {'pagina': int,  # 0-based
   'bbox': [x0, y0, x1, y1]},  # puntos PDF
  ...
]
```

Pasos:
1. Abrir con `fitz.open(ruta)`.
2. Para cada zona, `doc.load_page(zona['pagina']).add_redact_annot(fitz.Rect(...))`.
3. Para cada página que tenga marcas: `pagina.apply_redactions(images=fitz.PDF_REDACT_IMAGE_PIXELS, graphics=0)`.
   - `PDF_REDACT_IMAGE_PIXELS`: pinta en negro los píxeles de imágenes que caen bajo la zona (no las elimina del archivo, pero oculta su contenido visualmente en esa área). Esto cubre el caso de logos o fotos con texto superpuesto.
   - `graphics=0`: conserva trazos vectoriales (bordes de tabla, líneas decorativas).
4. Si `limpiar_metadata=True`: `doc.set_metadata({})`.
5. `doc.tobytes(garbage=3, deflate=True)` — `garbage=3` elimina objetos huérfanos que podrían contener el texto original.

**Nota crítica de verificación:** `apply_redactions()` en PyMuPDF elimina los operadores de texto (`Tj`, `TJ`, etc.) del content stream de la página para las zonas marcadas. El texto no queda en ningún objeto PDF accesible. Se verifica llamando `page.get_text()` después: no debe devolver ninguna cadena que estuviera dentro de la zona.

#### `buscar_texto_en_pdf(ruta, texto) → list[dict]`

```python
resultados = []
with fitz.open(ruta) as doc:
    for i, pagina in enumerate(doc):
        for rect in pagina.search_for(texto, quads=False):
            resultados.append({'pagina': i, 'bbox': [rect.x0, rect.y0, rect.x1, rect.y1]})
return resultados
```

- `search_for` es case-insensitive en PyMuPDF ≥ 1.18 (el proyecto usa 1.24.14).
- Texto vacío: retorna lista vacía sin abrir el documento.
- Texto no encontrado: retorna lista vacía.
- Límite: se impone un tope de 500 resultados (mismo criterio que `MAX_ARCHIVOS_DIVISION`) para evitar peticiones absurdas en documentos enormes.

### Backend — dos endpoints nuevos en `routes_edicion.py`

#### `POST /api/edicion/<id>/censurar`

Body JSON:
```json
{
  "zonas": [{"pagina": 0, "bbox": [120.5, 200.0, 350.0, 215.5]}],
  "limpiar_metadata": false
}
```

Validaciones:
- `zonas` debe ser lista no vacía.
- Cada zona: `pagina` entero ≥ 0 y < número de páginas de la sesión; `bbox` lista de 4 números; `x1 > x0`, `y1 > y0` (rectángulo válido).
- Ningún campo del body es de entrada de usuario libre: se valida todo antes de pasarlo a PyMuPDF.

Respuesta: mismo formato que `/reemplazar` (info de sesión con versión nueva).

Registra en log: `'censura'`, detalle: `'N zonas en P páginas; metadata=sí/no'`. **El texto buscado no se registra en el log** (puede ser el dato sensible que se está censurando).

#### `POST /api/edicion/<id>/buscar`

Body JSON: `{"texto": "NIT 900.123.456"}`

Validaciones:
- `texto` debe ser string no vacío con al menos 2 caracteres (evitar búsquedas de un carácter que devuelvan miles de resultados).
- Máximo 200 caracteres.
- Sin caracteres de control (`\x00`–`\x1f`): `if any(c < '\x20' for c in texto): raise ValueError(...)`. PyMuPDF no ejecuta código, pero un byte NUL produce comportamiento indefinido en la búsqueda.

Respuesta:
```json
{
  "resultados": [{"pagina": 0, "bbox": [120.5, 200.0, 350.0, 215.5]}],
  "total": 3
}
```

No registra en log qué texto se buscó.

### Frontend — nuevo modo `'censurar'` en `editor.js`

#### Nuevos elementos HTML en `index.html` (dentro del panel editar)

```html
<!-- Tab nuevo en .ed-modos -->
<button type="button" class="ed-modo" data-modo="censurar"
        role="tab" aria-selected="false">Censurar</button>

<!-- Vista nueva, oculta por defecto, gemela de #ed-vista-texto -->
<div id="ed-vista-censurar" hidden>

  <!-- Aviso fijo de irreversibilidad -->
  <div class="ed-aviso-censura" role="note">
    ⚠ La censura es permanente. Usa <strong>Deshacer</strong> para volver
    al estado anterior si te equivocas.
  </div>

  <!-- Buscar y marcar -->
  <div class="ed-buscar-censura">
    <label for="ed-buscar-texto">Buscar y marcar:</label>
    <input id="ed-buscar-texto" type="text" autocomplete="off"
           placeholder="Escribe el texto a censurar en todo el documento"
           maxlength="200">
    <button type="button" id="ed-buscar-btn"
            aria-label="Buscar texto en el documento">Buscar</button>
  </div>
  <p id="ed-buscar-resultado" aria-live="polite" hidden></p>

  <!-- Navegación de páginas (igual que modo texto) -->
  <!-- (reutiliza ed-pagina, ed-total, ed-prev, ed-next) -->

  <!-- Escenario: imagen + canvas de dibujo (gemelo de #ed-escenario) -->
  <div id="ed-escenario-censura" class="ed-escenario">
    <img id="ed-img-censura" alt="Página del documento">
    <canvas id="ed-canvas-censura"
            aria-label="Área de dibujo — arrastra para marcar zonas a censurar"
            role="img"></canvas>
  </div>

  <!-- Marcas pendientes + opciones de aplicar -->
  <div class="ed-censura-pie">
    <span id="ed-censura-contador" aria-live="polite"></span>
    <button type="button" id="ed-censura-borrar-todo"
            aria-label="Borrar todas las marcas pendientes">Borrar marcas</button>
    <label class="ed-chk">
      <input type="checkbox" id="ed-limpiar-metadata">
      Limpiar metadatos del documento (autor, título, etc.)
    </label>
    <button type="button" id="ed-censura-aplicar"
            class="btn-primary btn-peligro">Aplicar censura</button>
  </div>

</div>
```

#### Lógica JS (dentro de la IIFE existente de `editor.js`)

**Estado del modo censurar:**
```js
// dentro del objeto `estado` existente
// marcasCensura: Array de {pagina: int, bbox: [x0,y0,x1,y1]}
// dibujando: {activo, x0, y0, x1, y1} en coordenadas de canvas CSS
// versionCensura: null | string — análogo a versionTexto, evita recargas innecesarias
//   Formato: `${s.version}:${pagina}` (igual que versionTexto)
```

**`cargarPaginaCensura(pagina)`** — gemelo de `cargarPaginaTexto`:
1. Pide imagen al servidor (mismo endpoint `/paginas/<n>/imagen`).
2. Ajusta `#ed-canvas-censura`:
   - `canvas.width = img.naturalWidth`, `canvas.height = img.naturalHeight` (resolución interna del buffer de dibujo).
   - `canvas.style.width` y `canvas.style.height` al mismo valor CSS que la imagen (`img.clientWidth/Height`).
   - **Crítico:** sin este doble ajuste la API 2D opera en 300×150 (tamaño por defecto) y los rectángulos quedan desplazados.
3. Dibuja las marcas pendientes de esa página en el canvas.
4. Actualiza `estado.versionCensura = \`${s.version}:${pagina}\`` al finalizar.

**`dibujarCanvas()`** — redibuja el canvas:
- Fondo transparente (la imagen se ve por debajo).
- Por cada marca de la página actual: rectángulo relleno `rgba(200, 0, 0, 0.35)` con borde `2px solid rgba(180, 0, 0, 0.8)`.
- Si hay un rectángulo en curso (drag activo): igual pero con borde punteado.

**Conversión de coordenadas CSS → PDF:**
```js
function cssToPdf(cssX, cssY, anchoPdf, altoPdf) {
  const img = document.getElementById('ed-img-censura');
  return [
    (cssX / img.clientWidth)  * anchoPdf,
    (cssY / img.clientHeight) * altoPdf,
  ];
}
```
(El ancho y alto PDF de la página llegan junto con la imagen al pedir `/campos` del modo texto, o en un campo nuevo del endpoint `/imagen` si se decide enriquecer esa respuesta. Ver sección "Lo que queda al constructor".)

**Eventos del canvas:**
- `mousedown` / `touchstart`: iniciar rectángulo.
- `mousemove` / `touchmove`: actualizar esquina final, redibujar.
- `mouseup` / `touchend`: finalizar; solo guardar si el rectángulo tiene área mínima (~10×10 pt en PDF) para evitar clics accidentales.

**`buscarYMarcar()`:**
1. Lee `#ed-buscar-texto`.
2. Llama `POST /api/edicion/<id>/buscar` con `{texto}`.
3. Agrega todos los resultados a `marcasCensura`.
4. Muestra en `#ed-buscar-resultado` usando **`textContent`** (nunca `innerHTML`): "X ocurrencia(s) marcada(s) en Y página(s)". Si 0: "No se encontró el texto en el documento". No interpoler el valor del input en el mensaje para evitar XSS.
5. Recarga la página actual para mostrar las marcas nuevas.

**`aplicarCensura()`:**
1. Si no hay marcas: avisa y sale.
2. Llama `POST /api/edicion/<id>/censurar` con `{zonas: marcasCensura, limpiar_metadata: chk.checked}`.
3. `aplicarSesion(resp)` → la sesión avanza de versión.
4. Limpia `marcasCensura`.
5. Recarga la página actual.
6. Toast: "Censura aplicada · N zonas en P páginas".

**`cambiarModo` (ampliación):**
- Cuando se sale del modo censurar y hay marcas pendientes: preguntar si descartar (mismo patrón que el visor).
- `vistaAnotar.hidden`, `vistaTexto.hidden`, `vistaCensura.hidden` según el modo activo.

#### Cambios en `cambiarModo`

```js
// nueva línea en las tres ramas de la función
vistaCensura.hidden = modo !== 'censurar';

// en la rama `else` (modos no-anotar):
if (modo === 'censurar') await cargarPaginaCensura(estado.pagina);
else                     await cargarPaginaTexto(estado.pagina);
```

#### Dispatcher para navegación de páginas

Los listeners de `btnPrev`, `btnNext` e `inputPagina` actualmente hardcodean `cargarPaginaTexto`. Deben reemplazarse por un dispatcher:

```js
function cargarPaginaActual(pagina) {
  if (estado.modo === 'censurar') return cargarPaginaCensura(pagina);
  return cargarPaginaTexto(pagina);
}
// Los tres listeners usan cargarPaginaActual en vez de cargarPaginaTexto.
// Lo mismo aplica al handler de resize (línea ~611 de editor.js).
```

---

## Pruebas — `tests/test_censura.py`

| Test | Qué verifica |
|---|---|
| `test_redactar_elimina_texto_del_content_stream` | Crear PDF con texto conocido; censurar su zona; `page.get_text()` no devuelve ese texto. |
| `test_texto_no_en_bytes_del_archivo` | El string censurado no aparece como bytes en el archivo resultante (para texto ASCII no codificado). |
| `test_redactar_deja_rectangulo_visible` | La página resultante tiene al menos un trayecto de relleno negro en la zona censurada (comprobado via `page.get_drawings()`). |
| `test_limpiar_metadata_vacia_campos` | Con `limpiar_metadata=True`: `doc.metadata` retorna dict con todos los valores vacíos. |
| `test_limpiar_metadata_false_conserva` | Con `limpiar_metadata=False`: el `Author` del documento original se conserva. |
| `test_buscar_texto_encuentra_ocurrencias` | PDF con texto repetido; `buscar_texto_en_pdf` retorna N resultados en las páginas correctas. |
| `test_buscar_texto_no_encontrado` | Texto que no está: retorna lista vacía sin error. |
| `test_buscar_texto_vacio_retorna_vacio` | Cadena vacía: retorna lista vacía sin abrir el doc. |
| `test_redactar_pagina_fuera_de_rango` | `ValueError` si `pagina >= total_paginas`. |
| `test_redactar_bbox_invalido` | `ValueError` si `x1 <= x0` o `y1 <= y0`. |
| `test_redactar_multiples_paginas` | Censurar en 3 páginas distintas en una sola llamada: todas las zonas eliminadas. |
| `test_redactar_pagina_escaneada_no_falla` | Página que solo contiene una imagen: `apply_redactions` no lanza excepción. |
| `test_endpoint_censurar_200` | POST `/api/edicion/<id>/censurar` con JSON válido retorna 200 y versión incrementada. |
| `test_endpoint_censurar_zonas_vacias` | Lista vacía: retorna 400. |
| `test_endpoint_buscar_200` | POST `.../buscar` retorna 200 con lista de resultados. |
| `test_endpoint_buscar_texto_corto` | Texto de 1 carácter: retorna 400. |

---

## Criterios de aceptación

1. El usuario abre el editor, carga un PDF con un NIT visible y dibuja un rectángulo sobre él. Al aplicar, el archivo descargado no muestra ese NIT en ninguna aplicación de lectura de PDF.
2. `page.get_text()` sobre la zona censurada del archivo resultante retorna cadena vacía.
3. Los bytes del texto censurado no aparecen en el archivo resultante (para texto ASCII).
4. "Deshacer" después de aplicar devuelve el documento al estado anterior a la censura (con el texto recuperado).
5. La búsqueda de texto marca correctamente todas las ocurrencias en un documento de varias páginas.
6. Con la casilla de metadatos marcada, el archivo resultante no contiene el nombre del autor original.
7. La suite completa sigue en verde después del sprint.

---

## Lo que queda al constructor

- **Dimensiones PDF de la página en el modo censurar:** el endpoint `/paginas/<n>/imagen` actualmente no devuelve `ancho`/`alto` en puntos PDF (eso viene de `/paginas/<n>/campos`). Opciones: (a) llamar también a `/campos` al entrar al modo censurar para obtener las dimensiones —tiene el costo de leer todos los campos de texto, que no se necesitan—, (b) agregar un endpoint ligero `/paginas/<n>/dimensiones` que devuelva solo `{ancho, alto, escaneada}`, (c) incluir esos campos en la respuesta de `/imagen` via query param. **Recomendación del constructor: opción (b)**, un endpoint barato de 5 líneas que no contamina los demás.

- **Área mínima de un rectángulo:** se propone ≥ 10×10 puntos PDF. Ajustar si en pruebas los clics accidentales siguen colándose.

- **Aviso en página escaneada:** cuando el modo censurar carga una página y el servidor informa que es escaneada (igual que lo hace el modo texto), mostrar: "Esta página es una imagen escaneada. La censura tapará la zona visualmente, pero no hay texto real que eliminar del archivo."

- **CSS para `btn-peligro`:** botón de acción destructiva con color diferenciado (rojo / variante del color de la pestaña Censurar). Seguir el sistema de tokens ya en uso.

- **Color del tab Censurar:** los otros tabs tienen un color de acento. Propuesta: magenta/púrpura oscuro (`#6B21A8`), diferenciado de los existentes. Decisión visual del constructor si no se indica.
