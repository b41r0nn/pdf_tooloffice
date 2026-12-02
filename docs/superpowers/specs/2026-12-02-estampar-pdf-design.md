# Estampar PDF — Diseño

> **Estado:** borrador para aprobación · 2026-12-02

**Goal:** Añadir una pestaña "Estampar" a PDF ToolOffice que permita imprimir texto sobre
todas las páginas de un PDF — como marca de agua diagonal o como numeración secuencial
(Bates / número de página) — sin dependencias nuevas.

---

## Contexto y por qué

Los documentos que salen de REDIHOS deben llevar el nombre de la empresa u otro texto
identificador en cada página. Hoy ese paso es manual (Word, Adobe, etc.). La app ya tiene
las herramientas vecinas (Proteger, Editor), pero ninguna stampa texto en lote sobre un PDF
sin modificar el contenido editorial.

---

## Goals

- El usuario escribe libremente el texto que quiere estampar.
- Funciona sobre cualquier PDF de hasta 50 MB (tope actual de la app).
- El PDF resultante descarga con sufijo `_estampado.pdf`.
- El texto estampado es seleccionable/copiable (no rasteriza la página).

## Non-goals

- Selección de rango de páginas (siempre todas).
- Imágenes o logos como marca de agua.
- Transparencia real con canal alfa (se simula con color gris claro).
- Eliminar una marca de agua ya existente.

## Anti-goals

- No debe rasterizar las páginas: un PDF de texto sigue siendo buscable.
- No debe añadir dependencias a `requirements.txt`.

---

## Restricciones del proyecto (de CLAUDE.md)

- Sin dependencias nuevas — solo PyMuPDF, PDF.js (ya incluido), LibreOffice y stdlib.
- `ValueError` = culpa del usuario → `error_response` → 400 con mensaje legible.
- LF forzado en `.gitattributes`.
- Accesibilidad: `<button>` reales, `aria-label`, foco visible, contraste AA.
- Responsivo 320–1440 px sin desborde horizontal.
- Nunca menciones a Claude/IA en commits ni en PR.

---

## Approaches consideradas

### A — Pestaña independiente (elegida)
Mismo patrón que Comprimir y Proteger: el usuario sube el PDF, configura el estampado y
descarga. Sin sesión de edición. Sin estado en el servidor más allá del temporal de siempre.
**Ventaja:** simple, sin riesgo de perder trabajo; consistente con las pestañas existentes.
**Desventaja:** no se puede previsualizaar antes de descargar (aceptable para v1).

### B — Modo en el editor
El usuario abre el PDF en el editor, cambia al modo "Estampar", ve el resultado en
tiempo real y aplica. **Ventaja:** previsualización. **Desventaja:** requiere integrar
canvas + conversión de página a imagen para previsualizar, mucho más trabajo para un caso
de uso que no lo necesita.

### C — Dentro del flujo de descarga del editor (casilla, como Aplanar)
Añadir una casilla "Estampar al descargar" en el editor. **Desventaja:** obliga a abrir
el editor para lo que es una operación de lote, y la configuración queda sepultada.

**Elegida A** — pestaña independiente, implementación más directa, misma UX que las demás
herramientas de lote.

---

## Diseño

### Pestaña

Nombre visible: **Estampar**. `data-herramienta="estampar"` en `<body>`.
Token CSS: `--c-estampar: #FDE68A; --f-estampar: #92400E;` (ámbar, evoca un sello).
Se inserta entre "Proteger" y "Editar" en la barra de pestañas.

### Dos modos (radio buttons, igual que Proteger)

```
Modo:  ● Marca de agua   ○ Numeración de páginas
```

#### Modo Marca de agua

| Campo | Tipo | Valores | Defecto |
|---|---|---|---|
| Texto | text input | libre, 1–80 chars | — (vacío, obliga a escribir) |
| Posición | radio | Diagonal centro / Encabezado / Pie | Diagonal centro |
| Intensidad | radio | Clara / Media / Oscura | Clara |

Colores de intensidad (gris neutro, sin channel alpha):
- Clara  → `(0.80, 0.80, 0.80)`
- Media  → `(0.65, 0.65, 0.65)`
- Oscura → `(0.40, 0.40, 0.40)`

Implementación diagonal: `Shape.insert_text()` + `shape.finish(morph=(pivot, fitz.Matrix(45)))` + `shape.commit(overlay=False)` — confirmado en PyMuPDF 1.24.14.
Implementación encabezado/pie: `page.insert_text(punto, texto, overlay=True)`.

Tamaño de fuente:
- Diagonal: `fontsize = max(12, min(page.rect.width, page.rect.height) * 0.07)` — escala con la página.
- Encabezado/pie: 10 pt fijo.

#### Modo Numeración de páginas

| Campo | Tipo | Valores | Defecto |
|---|---|---|---|
| Prefijo | text input | libre, 0–40 chars | — (puede quedar vacío) |
| Número inicial | number | 1–9999 | 1 |
| Posición | radio | Pie centro / Pie derecha / Encabezado derecha | Pie centro |

Formato del número: `{prefijo}{n:0Nd}` donde `N = max(4, len(str(inicio + total_pages - 1)))`.
Ejemplo: prefijo `"REDIHOS-2026-"`, inicio 1, 12 páginas → `REDIHOS-2026-0001` … `REDIHOS-2026-0012`.
Color fijo: `(0.20, 0.20, 0.20)`. Tamaño fijo: 9 pt.

---

### Función de servicio

```python
def estampar_pdf(ruta, opciones):
    """
    Estampa texto en todas las páginas del PDF.

    opciones (marca_agua):
      {'modo': 'marca_agua', 'texto': str, 'posicion': 'diagonal'|'encabezado'|'pie',
       'intensidad': 'clara'|'media'|'oscura'}

    opciones (numeracion):
      {'modo': 'numeracion', 'prefijo': str, 'inicio': int,
       'posicion': 'pie_centro'|'pie_derecha'|'encabezado_derecha'}

    Retorna bytes del PDF resultante.
    Lanza ValueError con mensaje en español ante entradas inválidas.
    """
```

Validaciones que lanzan `ValueError`:
- `modo` desconocido.
- `texto` vacío o > 80 chars (marca de agua).
- `inicio` < 1 o > 9999 (numeración).
- `prefijo` > 40 chars (numeración).
- `posicion` fuera de los valores válidos de cada modo.

### Endpoint

```
POST /api/estampado
Content-Type: multipart/form-data

Campos:
  archivo     — PDF obligatorio
  modo        — 'marca_agua' | 'numeracion'
  texto       — str (marca_agua)
  posicion    — str
  intensidad  — str (marca_agua; defecto 'clara')
  prefijo     — str (numeracion; defecto '')
  inicio      — int (numeracion; defecto 1)
```

Respuesta exitosa: `Content-Disposition: attachment; filename*=UTF-8''<nombre>_estampado.pdf`

Nombre de módulo en logs: `'estampado'`.

### Archivos a tocar

| Archivo | Cambio |
|---|---|
| `app/services.py` | Añadir `estampar_pdf(ruta, opciones)` |
| `app/routes.py` | Añadir `POST /api/estampado` |
| `app/templates/index.html` | Nueva pestaña + panel `#panel-estampar` |
| `app/static/css/style.css` | Tokens `--c-estampar`/`--f-estampar` + estilos del panel |
| `app/static/js/main.js` | Handler del formulario de estampado |
| `tests/test_estampado.py` | Suite nueva (≈ 15–18 pruebas) |

### Pruebas clave

- `test_marca_agua_diagonal_aparece_en_texto` — `get_text()` contiene el texto estampado.
- `test_marca_agua_encabezado` y `_pie` — mismo check, posición diferente.
- `test_intensidad_clara_oscura` — píxeles de diferente luminosidad (como `test_redactar_deja_rectangulo_visible`).
- `test_numeracion_formato_ceros` — página 3 con prefijo "X-" inicio 10 → "X-0012".
- `test_numeracion_todas_las_paginas` — PDF de 5 páginas, todos los textos presentes.
- `test_texto_vacio_lanza_error` — `ValueError`.
- `test_inicio_fuera_de_rango` — `ValueError`.
- `test_endpoint_200_marca_agua` y `_numeracion`.
- `test_endpoint_sin_archivo_400`.
- `test_endpoint_texto_largo_400`.

---

## Calls del builder (decisiones mías, revisables)

1. **Tamaño de fuente diagonal proporcional** al lado corto de la página × 0.07. En A4
   (595 pt) → ≈ 41 pt. En carta (612 pt) → ≈ 43 pt. Es mi estimación; si queda muy
   grande o pequeño se ajusta en la misma función.
2. **Sin previsualización** en v1 — se descarga y se ve. Puede añadirse en un sprint
   posterior como modo en el editor.
3. **Siempre todas las páginas** — el caso de uso descrito (documentos que salen de la
   empresa) es de lote total.
4. **Token ámbar** (`#FDE68A`) para distinguir visualmente la pestaña de Proteger
   (rojo/rosa) y Censurar (violeta).
