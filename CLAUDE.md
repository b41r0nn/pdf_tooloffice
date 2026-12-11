# PDF ToolOffice — notas para trabajar en este proyecto

Herramienta web de PDF para la oficina de REDIHOS. **La usan personas no técnicas desde
la red interna**, no desarrolladores. Todo lo que ve el usuario va en español y escrito
para alguien que no sabe lo que es un endpoint.

El `README.md` explica qué hace la aplicación. Este archivo explica cómo trabajar en ella.

---

## Reglas que no se negocian

- **Español** en nombres de función, variables, comentarios y mensajes.
- **`ValueError` = culpa del usuario** → `error_response` lo convierte en 400 con el
  mensaje visible tal cual. Cualquier otra excepción → 500 con texto genérico. Si lanzas
  `ValueError`, su mensaje se le enseña a una persona: escríbelo para ella.
- **Sin dependencias nuevas.** PyMuPDF, PDF.js (ya incluido en `app/static/pdfjs`),
  LibreOffice y la biblioteca estándar. Añadir algo a `app/requirements.txt` es una
  decisión del dueño, no una conveniencia.
- **Nunca** `Co-Authored-By`, "Generated with Claude Code" ni menciones a Claude o a una
  IA en commits ni en PR. Regla permanente del dueño.
- **Finales de línea LF**, forzado en `.gitattributes`. El contenedor corre en Linux y con
  CRLF el Dockerfile falla.
  Para COMPROBARLO no sirve `grep -c $'\r'` en Git Bash: la cuenta sale igual al número
  de líneas (el patrón llega vacío). Usa `git ls-files --eol` o
  `python -c "b=open(f,'rb').read(); print(b.count(b'\n'))"`.
- **Accesibilidad:** controles que son `<button>` de verdad, `aria-label` que nombra lo que
  afecta, foco visible, contraste AA. Nada comunicado solo por color.
- **Responsivo de 320 a 1440 px** sin desbordes horizontales. Se verifica, no se supone.

## Comandos

```bash
python -m pytest -q                                    # suite completa
python -m pytest tests/test_division.py -v             # un archivo
FLASK_HOST=127.0.0.1 FLASK_PORT=5077 python run.py     # servidor local
```

Las pruebas de JavaScript corren **node desde pytest** (`tests/test_grupos_js.py`,
`tests/test_vista_paginas_js.py`); se omiten solas si no hay node. Las de OCR y Camelot se
omiten fuera de Docker: 3 omitidas es lo normal en Windows.

## Despliegue — NO es `git push` ni `tar` desde OneDrive

Producción es el contenedor `pdf_tooloffice` en **192.168.1.250:3000**, desde
`~/pdf_tooloffice` en el servidor. **Esa carpeta no es un repositorio**.
Acceso por `ssh sysadmin-prod` (llave, nunca contraseña).

**⚠️ No usar `tar` desde OneDrive para copiar al servidor**: OneDrive marca los archivos
como solo-lectura; el tar preserva esos permisos; en Linux los directorios quedan sin
escritura y el build queda incompleto (templates/ y static/ vacíos → 500 en producción).

**Receta correcta (`docker cp` + `scp`):**

```bash
# En el servidor — copiar base desde el contenedor corriente
docker cp pdf_tooloffice:/srv/app/. ~/pdf_deploy/app

# Desde el PC — sobrescribir solo los archivos que cambiaron en el sprint
scp app/__init__.py app/services.py app/routes.py \
    sysadmin-prod:~/pdf_deploy/app/
scp app/templates/index.html          sysadmin-prod:~/pdf_deploy/app/templates/
scp app/static/css/style.css          sysadmin-prod:~/pdf_deploy/app/static/css/
scp app/static/js/main.js             sysadmin-prod:~/pdf_deploy/app/static/js/
# Un archivo NUEVO también hay que nombrarlo (v2.9.0: app/static/js/firma-imagen.js);
# si falta, la página carga pero ese script da 404 y sus botones no hacen nada.
```

```bash
# En el servidor — build, prueba y swap
docker tag pdf_tooloffice:latest pdf_tooloffice:pre-<versión>   # punto de retorno
cd ~/pdf_deploy/app && docker build -t pdf_tooloffice:<nueva> .

# Probar en contenedor aparte ANTES de tocar producción
docker run -d --name pdf_test -p 127.0.0.1:3058:5000 \
  -v ~/pdf_tooloffice/app/database:/app/database \
  -v ~/pdf_tooloffice/app/uploads:/app/uploads \
  --env-file ~/pdf_tooloffice/.env pdf_tooloffice:<nueva>
curl http://127.0.0.1:3058/health   # debe devolver {"version":"<nueva>",...}
curl -o /dev/null -w '%{http_code}' http://127.0.0.1:3058/   # debe ser 200

# Si OK: promover a producción
docker stop pdf_test && docker rm pdf_test
docker tag pdf_tooloffice:<nueva> pdf_tooloffice:latest
cd ~/pdf_tooloffice && docker compose -f docker-compose.prod.yml up -d
curl http://192.168.1.250:3000/health   # verificar por la red
rm -rf ~/pdf_deploy
```

**Nunca copiar el `.env` del PC al servidor**: el del servidor tiene su propia contraseña.
Volver atrás = `docker tag pdf_tooloffice:pre-<versión> pdf_tooloffice:latest` + `compose up -d`.

## Arquitectura, lo que no se deduce leyendo

**Los scripts del navegador son scripts clásicos que comparten un único ámbito global.**
`grupos.js`, `main.js`, `editor.js` y `vista-paginas.js` se cargan con `<script src>`. Un
`const` de nivel superior repetido entre dos de ellos es un `SyntaxError` que **mata la
página entera**, no solo esa función. `vista-paginas.js` se envuelve en una IIFE y no
expone nada; imita eso. Hay una prueba que fija que `grupos.js` carga antes que `main.js`.

**La sintaxis de grupos (`1-2,3-5,6`) está escrita dos veces a propósito**, en
`app/services.py` y en `app/static/js/grupos.js`. El servidor es la autoridad; el navegador
solo adelanta la cuenta de archivos. **Si tocas una, tienes que tocar la otra**: tres redes
de pruebas de paridad lo exigen, incluida una que recorre los 63 488 caracteres del plano
básico comprobando que ambas recortan los mismos espacios.

**Una tanda se procesa archivo por archivo, no en una sola petición.** `procesarTanda`
(`main.js`) manda una petición por archivo al endpoint de siempre, así que el tope de peso
del servidor (`MAX_CONTENT_LENGTH`, 50 MB) no se toca. Los 100 MB de la tanda son del
navegador: se comprueban al elegir los archivos. Si hay un solo archivo y sin ZIP,
`procesarTanda` **delega en `procesarConFetch`**, el camino de siempre, que es el que deja
el botón de volver a descargar.

**El reparto en partes vive SOLO en el navegador** (`tandas.js`), al contrario que la
sintaxis de grupos. El motivo: las partes se deciden por el peso de lo YA procesado, que
solo se conoce ahí. Por eso `services.empaquetar_en_zip` usa `ZIP_STORED` y **no
recomprime**: el peso del ZIP es la suma de sus archivos y las partes salen exactas. Si
alguna vez se recomprime, el reparto por el tope del correo deja de ser fiable.

**`/api/empaquetar` acepta PDF, XLSX y DOCX** (`EXT_EMPAQUETABLES`), que es lo que la
aplicación entrega: una tanda de Convertir produce `.xlsx`. Las entradas del ZIP conservan
su extensión y sus tildes, y los nombres repetidos se numeran (`factura_2.pdf`) en vez de
pisarse.

**En Convertir, `multiple` lo decide el manejador del radio**, no la plantilla: `imagen_a_pdf`
junta varias imágenes en UN PDF y `pdf_a_jpg` ya devuelve un ZIP propio, así que ahí la
casilla del ZIP se esconde (`#conv-zip`, el paso entero con `hidden`). `procesarTanda`
ignora la casilla si su paso está escondido.

**La vista de páginas deriva los grupos de dos conjuntos** (páginas descartadas y puntos de
corte) y nunca los guarda. Cortar, unir y descartar son operaciones sobre esos conjuntos.
El invariante que sostiene todo: **la vista y el campo de texto no pueden discrepar**,
porque el servidor actúa sobre el texto. `refrescar()` es el único que escribe el campo.

## Trampas nuevas del sprint v2.8.0 (Estampar)

- **`Shape.finish(morph=…)` NO rota texto** insertado con `shape.insert_text`. Solo transforma los paths dibujados. Para rotar texto diagonal usar `page.insert_text(..., morph=(pivot, fitz.Matrix(45)))` directamente.
- **`page.insert_textbox` escribe aunque devuelva negativo**: si el texto no cabe escribe lo que cupo antes de retornar. No llamar dos veces al mismo rect sin revertir. Medir primero con `fitz.get_text_length`.
- **Páginas con `/Rotate` tienen coordenadas desalineadas**: llamar `page.remove_rotation()` antes de insertar texto en páginas estampadas (desde PyMuPDF 1.22).

## Firma desde una imagen (v2.9.0), lo que no se deduce leyendo

- **La pestaña «Imagen» del diálogo Firma de PDF.js sí funciona.** Lo que confunde es que
  reduce la foto a 512 px y la **redibuja como contorno siempre negro**; no admite HEIC y,
  si el formato no le gusta, culpa a «la conexión de red». Por eso existe `firma-imagen.js`,
  que conserva el trazo y el color.
- **La firma entra al visor con un `drop` sintético** sobre `iframe.contentDocument`: el
  gestor de editores de PDF.js escucha `drop` siempre, y la convierte en un StampEditor
  centrado en la página visible. `paste` **no** sirve: sus oyentes solo existen con una
  herramienta de edición activa. El `DataTransfer`, el `File` y el `DragEvent` se crean
  con los constructores de la ventana del iframe (`win.DataTransfer`…).
- **Quitar el fondo = dividir por el papel estimado.** Tres decisiones medidas, no gustos:
  1. La rejilla de papel usa la **mediana 5×5** de los bloques vecinos, no el máximo: el
     máximo aclaraba las zonas en sombra y dejaba el 4 % del papel a la vista; con 3×3 un
     trazo de dos bloques de ancho se tomaba por papel.
  2. Un **suavizado 1-2-1** previo de la luz quita el grano de cámara; la media plana 3×3
     aclaraba los bordes de un trazo fino de tinta clara.
  3. Solo cuenta para el recorte lo que tenga **opacidad ≥ 64**: el grano de una esquina
     en sombra deja motas de ~40 que estiraban el recorte hasta el borde de la foto.
  Las pruebas (`tests/test_firma_imagen_js.py`) usan imágenes **sintéticas**; si se toca un
  umbral, medir además con una foto real.

## Trampas que ya nos costaron tiempo

**PDF.js 6.4.299**
- `PDFDocumentProxy.destroy()` **no existe**. Es `loadingTask.destroy()`.
- `viewer.html` trae una CSP con `style-src 'self'`: los `<style>` en línea se bloquean
  en silencio. Los ajustes al visor van en `static/css/visor.css`, enlazado.
- `#mainContainer` tiene `min-width: 350px`, que rompe el móvil. Se anula en `visor.css`.
- `viewerCssTheme`: 1 = claro, 2 = oscuro.

**Python / Flask**
- `int()` sobre más de 4300 dígitos lanza el `ValueError` propio de CPython **en inglés**,
  y `error_response` se lo enseña al usuario. Acota los dígitos en la expresión regular.
- `str.strip()` y `trim()` de JS recortan conjuntos **distintos** (el BOM, `\x1c-\x1f`,
  `\x85`). Hay un conjunto explícito compartido en `services.py` y `grupos.js`: van en pareja.
- `?v=<mtime>` se añade solo a las URLs estáticas (`url_defaults` en `__init__.py`), menos
  a `fonts/`. El JS no puede escribir rutas a mano: llegan desde la plantilla en `data-…`.

**PyMuPDF (cifrado de PDF)**
- **`doc.is_encrypted` es `False` en un PDF que solo tiene contraseña de dueño**, aunque no deje imprimir ni copiar. Las restricciones se detectan comparando `doc.permissions` con `PERMISOS_COMPLETOS` (el OR de los 8 `PDF_PERM_*`, que vale 3900), nunca con `is_encrypted`.
- **Guardar un documento ya autenticado con `tobytes()` pierde el cifrado y las restricciones**, también con `encryption=fitz.PDF_ENCRYPT_KEEP` (medido en PyMuPDF 1.24.14, con contraseña de usuario y con solo contraseña de dueño).
- Por eso `desbloquear_pdf` pasa `encryption=fitz.PDF_ENCRYPT_NONE` **de forma explícita**: no porque haga falta para que funcione, sino para dejar escrito lo que se quiere y no depender del comportamiento por omisión de una versión.
- **Consecuencia en otras herramientas:** `_guardar()` (garbage + deflate) tampoco conserva la protección. Comprimir o unir un PDF protegido, dando su contraseña, devuelve hoy un PDF **sin** contraseña. Es comportamiento conocido y pendiente de decisión del dueño; no se ha cambiado el código.

**Avisos en la pantalla**
- **`showToast` REEMPLAZA el aviso anterior.** Un aviso dado antes del mensaje final
  («Listo: …») no se lee nunca. Lo accionable va al final y además al `.result-box`, que
  es `role="status"` y no se borra solo. Pasó con el aviso del archivo que no cabe en el
  correo: estaba bien calculado y era invisible.
- El nombre con el que se descarga sale del `Content-Disposition`, y el ayudante toma el
  `filename=` ASCII, no el `filename*=UTF-8''…`. Por eso «facturación.pdf» se descarga
  como «facturacion.pdf» (y así entra al ZIP). Es de antes de las tandas; si se cambia,
  cambia para todas las herramientas.

**CSS**
- `var()` dentro de una propiedad personalizada se resuelve **donde se declara**. Por eso
  `--marca: var(--acento)` va en `body` y no en `:root`.

## Si vas a verificar algo en el navegador

Chrome headless por CDP con Node (que ya trae `WebSocket`). **Errores de medición reales,
atribuidos primero a la aplicación y ninguno cierto:**

1. **Navegar a la misma URL con el mismo `#hash` NO recarga la página.** El DOM sobrevive
   entre vueltas y los conmutadores alternan. Añade una consulta única por iteración.
2. **`canvas.width > 0` es cierto para un lienzo vacío** (mide 300×150 por defecto). Usa la
   marca que pone el propio código: `canvas[data-listo]`.
3. **Buscar un botón por el final de su `aria-label`** casa con varios: "Cortar después de
   la página 5" y "Descartar la página 5" acaban igual. Compara la etiqueta completa.
4. **`const` repetido entre dos `Runtime.evaluate`** en la misma página lanza `SyntaxError`
   y la acción no ocurre. Envuelve cada evaluación en una IIFE.
5. **`Page.captureScreenshot` con `captureBeyondViewport` se cuelga** si hay lienzos de
   PDF.js. Usa ventana alta y captura solo el viewport.
6. **El objetivo del navegador NO atiende `Page.navigate` ni `Runtime.evaluate`.** El
   `webSocketDebuggerUrl` de `/json/version` es el del navegador; hay que pedir
   `/json/list` y conectarse al objetivo de tipo `page`.
7. **Lo que no se puede provocar con archivos de 1 KB se provoca sustituyendo la función
   ya probada.** El ZIP partido en varias partes se verificó reemplazando
   `window.repartirEnPartes` (probada con node) para ejercitar el ENVÍO de las partes.
8. **Recargar con cambios sin guardar en el visor abre un `beforeunload`** que bloquea
   la automatización (Playwright se queda en «modal state»). Cierra el navegador y abre
   otro, o guarda antes de navegar.

Y la regla de fondo: **comprueba la herramienta de medición antes de acusar al código.**

## Documentos del proyecto

| Archivo | Qué es |
|---|---|
| `README.md` | **Al día.** Qué hace y cómo se despliega |
| `CLAUDE.md` | Este archivo: cómo trabajar aquí |
| `DISENO_DIVISION_BLOQUES.md` | Diseño de la división en bloques (v2.4.0), con las decisiones y por qué |
| `AUDITORIA_2026-10.md` | Registro histórico de la auditoría de seguridad de octubre |
| `ANALISIS_PROFUNDO_PDF_TOOLS.md` | **Foto de abril de 2026, no el estado actual.** Tiene cabecera de aviso |
| `docs/superpowers/plans/` | Planes de implementación por tarea |
