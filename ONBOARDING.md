# Onboarding · PDF ToolOffice

> Generado el 2026-12-04 a partir del README, la documentación y el código. Fuente de verdad: el código.

## 1. Resumen

**Qué hace.** Aplicación web de herramientas PDF: unir, dividir (rango, pares/impares, cada N páginas, grupos personalizados con vista de miniaturas), convertir (PDF ↔ Word, PDF ↔ Excel, Word/Excel → PDF, imágenes → PDF, PDF → JPG), comprimir (4 niveles), proteger con contraseña AES-256 y **quitar** contraseña, **estampar** (marca de agua y numeración Bates) y **editar** (anotar/firmar con PDF.js, insertar una firma desde una foto quitándole el fondo, editar texto existente con PyMuPDF y **censurar** de forma irreversible). Origen del código: `app/__init__.py` define `__version__ = '2.9.0'`.

**Para quién.** Personas de oficina de REDIHOS **sin perfil técnico**, desde la red interna (`CLAUDE.md`). Todo lo que ve el usuario va en español y escrito para no técnicos. Casos de uso citados en la documentación: comprimir decenas de facturas escaneadas para el contador, partir un escaneo a doble cara en un archivo por documento, quitar la contraseña de un PDF propio.

**Estado.**

| Dato | Valor | Fuente |
| --- | --- | --- |
| Versión en el código | 2.9.0 | `app/__init__.py:11` |
| Último commit de código | `1c2ad4f` (2026-12-11) merge del PR #5 «Insertar firma desde una imagen quitando el fondo (v2.9.0)» | `git log` |
| Producción | contenedor `pdf_tooloffice` en `192.168.1.250:3000`, en 2.9.0 desde el 2026-12-11 (verificado con `/health`); punto de retorno `pdf_tooloffice:pre-2.9.0` | `curl http://192.168.1.250:3000/health` |
| Repositorio | `https://github.com/b41r0nn/pdf_tooloffice` (rama `main`) | `git remote -v` |
| CI | no hay (`.github/workflows` no existe) | memoria `pdf-tooloffice` |
| Licencia | CC BY-NC 4.0, solo uso no comercial; PyMuPDF es AGPL-3.0 | `app/__init__.py`, `README.md` |
| Dueño / único desarrollador | Bairon Nicolás Calle Rivera (`b41r0nn`) | `app/__init__.py`, handoff |

> Ojo: el `README.md` está **desactualizado** (dice v2.6.0 y no menciona Censurar ni Estampar). Para el estado real manda el código y `CLAUDE.md`. Ver sección 9.

## 2. Stack y versiones

| Componente | Tecnología | Versión | Fuente |
| --- | --- | --- | --- |
| Lenguaje servidor | Python | 3.12 (imagen `python:3.12-slim`); local verificado con 3.12.10 | `app/Dockerfile`, `.venv_test/pyvenv.cfg` |
| Framework web | Flask | `>=3.0,<4` | `app/requirements.txt` |
| Servidor WSGI | gunicorn | `>=21.0`, 4 hilos, timeout 300 s, `WEB_CONCURRENCY` workers | `app/requirements.txt`, `app/Dockerfile` |
| Motor PDF | PyMuPDF | `>=1.24.14,<2` (las pruebas de comportamiento se midieron en 1.24.14) | `app/requirements.txt`, `CLAUDE.md` |
| PDF → Word | pdf2docx | `>=0.5.8` | `app/requirements.txt` |
| Word | python-docx | `>=1.1` | `app/requirements.txt` |
| Excel | openpyxl | `>=3.1` | `app/requirements.txt` |
| Tablas sin bordes / escaneadas | camelot-py | `>=2.0,<3` (trae opencv-python-headless y pandas) | `app/requirements.txt` |
| Generación PDF | reportlab | `>=4.0` | `app/requirements.txt` |
| Imágenes | Pillow | `>=10.0` | `app/requirements.txt` |
| Utilidades | werkzeug `>=3.0`, python-dotenv `>=1.0` | | `app/requirements.txt` |
| Pruebas | pytest | `>=8` | `app/requirements-dev.txt` |
| Visor/editor en navegador | PDF.js (build *legacy*) | 6.4.299 | `README.md`, `CLAUDE.md`, `app/static/pdfjs/` |
| Front | HTML + JS clásico (sin framework, sin bundler) | — | `app/templates/index.html`, `app/static/js/` |
| Pruebas de JS | Node (lo invoca pytest; se omiten si no hay node) | no fijada; local con v24.18.0 | `CLAUDE.md` |
| Base de logs | SQLite (stdlib) | la del Python | `app/database.py` |
| Conversión Office → PDF | LibreOffice (`libreoffice-writer-nogui`, `libreoffice-calc-nogui`), opcional en la imagen | versión de Debian de la imagen | `app/Dockerfile` |
| OCR | Tesseract `spa` + `eng` | versión de Debian de la imagen | `app/Dockerfile` |
| Fuentes del sistema | Liberation 2, Carlito, Caladea, DejaVu | Debian | `app/Dockerfile` |
| Contenedores | Docker + Docker Compose | no fijada | `docker-compose*.yml` |
| Tipografías de la UI | Bricolage Grotesque, Atkinson Hyperlegible Next (en `app/static/fonts`) | — | `README.md` |

Las dependencias de `requirements.txt` no fijan versión exacta (solo rangos mínimos), así que dos instalaciones en fechas distintas pueden diferir. Servicios externos: ninguno (sin SMTP ni APIs; todo corre local).

## 3. Arquitectura y diseño

### Árbol relevante

```
pdf_tooloffice/
├── run.py                    # Arranque local (usa FLASK_HOST/FLASK_PORT)
├── docker-compose.yml        # Desarrollo/local, proyecto "app", contenedor app-web-1, puerto 5000
├── docker-compose.prod.yml   # Producción, contenedor pdf_tooloffice, 192.168.1.250:3000
├── CLAUDE.md                 # Cómo trabajar aquí (LEER PRIMERO)
├── README.md                 # Qué hace + changelog (desactualizado desde v2.6.0)
├── AUDITORIA_2026-10.md      # Auditoría de seguridad/bugs de octubre 2026 (histórico)
├── ANALISIS_PROFUNDO_PDF_TOOLS.md  # Foto de abril 2026 (v1.x), NO es el estado actual
├── DISENO_DIVISION_BLOQUES.md      # Diseño de la v2.4.0 (dividir en bloques)
├── app/
│   ├── __init__.py           # Factory create_app, versión, cabeceras de seguridad, límite 50 MB
│   ├── routes.py             # Blueprint "main": páginas, /api/*, /admin/logs
│   ├── routes_edicion.py     # Blueprint "edicion" (/api/edicion): sesiones, reemplazar, censurar, buscar
│   ├── services.py           # Lógica PDF/Office: unir, dividir, comprimir, cifrar, desbloquear, estampar, redactar
│   ├── conversion_excel.py   # PDF → Excel (PyMuPDF/Camelot/OCR) y base del PDF → Word escaneado
│   ├── edicion_texto.py      # Reemplazo de texto conservando fuente
│   ├── sesiones.py           # Sesiones de edición con versiones (carpeta por sesión) y bloqueo
│   ├── database.py           # Logs en SQLite
│   ├── cleanup.py            # Hilo de limpieza periódica
│   ├── templates/index.html  # Única página (pestañas por herramienta)
│   ├── static/{css,js,fonts,icons,pdfjs}
│   │   └── js/               # main.js, editor.js, firma-imagen.js, grupos.js, vista-paginas.js, tandas.js
│   ├── Dockerfile, .dockerignore, requirements.txt, requirements-dev.txt
│   ├── uploads/              # temporales y sesiones (volumen; no versionado)
│   └── database/             # logs.db (volumen; no versionado)
├── tests/                    # pytest (15 archivos test_*.py + conftest.py)
├── docs/superpowers/{specs,plans}/   # diseños y planes por sprint (v2.6.0, v2.7.0, v2.8.0)
├── .superpowers/sdd/         # ledgers de los agentes (ignorado por git)
└── legacy/                   # versión anterior, no se usa
```

### Componentes y flujo

```mermaid
flowchart LR
  U["Navegador (red interna)"] -->|"HTTP"| G["gunicorn + Flask (create_app)"]
  G --> R["routes.py"]
  G --> RE["routes_edicion.py"]
  R --> S["services.py"]
  R --> CE["conversion_excel.py"]
  RE --> ET["edicion_texto.py"]
  RE --> SE["sesiones.py"]
  S --> PM["PyMuPDF"]
  S --> LO["LibreOffice (soffice)"]
  CE --> TE["Tesseract + Camelot"]
  R --> DB[("SQLite logs.db")]
  SE --> FS[("uploads/ediciones")]
  U -->|"visor"| PJ["PDF.js estático"]
```

- Cada endpoint recibe `multipart/form-data`, guarda el archivo en un temporal en `uploads/`, llama a `services.py`, registra en SQLite y devuelve el archivo; el temporal se borra en `finally` (`routes.py`).
- **Errores:** `ValueError` = culpa del usuario → 400 con el mensaje tal cual; cualquier otra excepción → 500 con texto genérico (`error_response`). Los mensajes de `ValueError` los lee una persona: escríbelos para ella.
- **Editor:** el documento se sube una vez; `sesiones.py` guarda `meta.json` + `v0001.pdf`, `v0002.pdf`… (hasta 30 versiones, `MAX_VERSIONES`), con bloqueo por archivo `O_EXCL` (válido con varios workers). Id validado con `^[0-9a-f]{32}$`.
- **Tandas** (Comprimir, Convertir, Proteger): el navegador manda **una petición por archivo** (`procesarTanda` en `main.js`); el ZIP opcional se arma con `/api/empaquetar` y el reparto en partes de 25 MB vive solo en `tandas.js`.
- **Scripts del navegador:** clásicos con **un único ámbito global** (`grupos.js`, `main.js`, `editor.js`, `firma-imagen.js`, `vista-paginas.js`, `tandas.js`). Un `const` de nivel superior repetido entre dos mata la página entera.
- **Sintaxis de grupos (`1-2,3-5,6`) duplicada a propósito** en `services.py` y `grupos.js`; si tocas una, toca la otra (hay pruebas de paridad).
- **Estáticos:** `?v=<mtime>` automático vía `url_defaults` (excepto `fonts/`).
- **Cabeceras:** `nosniff`, `X-Frame-Options: SAMEORIGIN`, `Referrer-Policy: same-origin`.

### Dependencias con otros proyectos / servidor

Convive en `192.168.1.250` con SysAdmin (`:6060`), OCS (`:8081`), Hikvision (80/443) y Kyocera (el puerto 5000 del servidor lo usa `kyocera-web`, por eso `docker-compose.yml` lo avisa). No consume datos de ningún otro proyecto. El respaldo (`~/pdf_respaldo.sh`, restic) está mencionado en la memoria, no en el repo.

## 4. Bases de datos

No hay servidor de base de datos. Persistencia:

| Qué | Dónde | Detalle |
| --- | --- | --- |
| Registro de actividad | SQLite, `app/database/logs.db` (en el contenedor: `/srv/app/database/logs.db`) | Motor: SQLite con `journal_mode=WAL`. Sin host, puerto, usuario ni contraseña. Ruta fija en `app/__init__.py` (`DATABASE_PATH`); no se cambia por variable de entorno |
| Archivos temporales y sesiones del editor | `app/uploads/` y `app/uploads/ediciones/<id>/` (contenedor `/srv/app/uploads`) | Volumen montado desde el host |

**Tabla única `logs`** (`app/database.py`): `id` (PK autoincremental), `fecha`, `hora`, `modulo`, `archivo`, `tamano_kb`, `resultado`, `detalle`; índice `idx_logs_fecha`. Se crea con `CREATE TABLE IF NOT EXISTS` al arrancar: **no hay migraciones** ni herramienta para ello.

- **Retención:** `DATABASE_LOG_RETENTION_DAYS` (30 por defecto); se purga al iniciar (`limpiar_logs_antiguos`).
- **Consulta:** `/admin/logs` (HTML) y `/admin/logs/export` (Excel), con el header `X-Admin-Password`.
- **La contraseña de un PDF nunca se escribe en el log** (probado en `tests/test_desbloqueo.py`).
- **Local vs producción:** misma estructura; en producción los volúmenes son `~/pdf_tooloffice/app/uploads` y `~/pdf_tooloffice/app/database`. `logs.db` **no debe viajar** en un despliegue (está en `.gitignore`).
- **Respaldos:** no hay en el repo. La memoria cita `~/pdf_respaldo.sh` en el servidor (copia consistente de `logs.db`, excluyendo `app/uploads`), con ejecución pendiente desde 2026-10-23 (necesita `sudo`).
- **Riesgo visto:** el 2026-11-25 el `logs.db` local estaba corrupto e impedía arrancar la app; se reparó y quedó `app/database/logs-corrupta-20261125.db` (handoff). Si la app no arranca en local, sospecha de ese archivo.

## 5. Configuración del entorno

Se lee con `python-dotenv` (`load_dotenv()` en `app/__init__.py`). El `.env` va en la **raíz del proyecto** (junto a `docker-compose.yml`), no se versiona y **no existe un `.env.example`** en el repo.

| Variable | Obligatoria | Propósito | Dónde se lee |
| --- | --- | --- | --- |
| `ADMIN_PASSWORD` | No (sin ella `/admin/logs` queda deshabilitado; el valor `cambiar_esto_en_produccion` también lo deshabilita) | Contraseña del panel de logs, se envía en el header `X-Admin-Password` | `app/__init__.py` (`create_app`) |
| `DATABASE_LOG_RETENTION_DAYS` | No (30) | Días de logs que se conservan | `app/__init__.py` |
| `UPLOAD_CLEANUP_DAYS` | No (7) | Antigüedad para borrar temporales huérfanos | `app/__init__.py`, `app/cleanup.py` |
| `EDIT_SESSION_HOURS` | No (8) | Horas sin uso tras las que se borra una sesión del editor | `app/__init__.py` |
| `DEBUG` | No (`False`) | Si es `true`, los errores no se sanitizan | `app/__init__.py`, `app/routes.py` (`sanitizar_error`) |
| `LOG_LEVEL` | No (`INFO`) | Nivel de logging de Python | `app/__init__.py` |
| `FLASK_HOST` | No (`127.0.0.1`) | Host de `python run.py` (gunicorn no lo usa) | `run.py`, `app/run.py` |
| `FLASK_PORT` | No (`5000`) | Puerto de `python run.py` | `run.py`, `app/run.py` |
| `SOFFICE_PATH` | No | Ruta a `soffice` si no está en un sitio estándar | `app/services.py` (`ruta_libreoffice`) |
| `PDF_FONTS_DIR` | No | Carpeta de fuentes extra para la edición de texto | `app/edicion_texto.py` |
| `TESSDATA_PREFIX` | No | Carpeta de datos de Tesseract | `app/conversion_excel.py` |
| `WEB_CONCURRENCY` | No (3 en la imagen; 2 en prod) | Workers de gunicorn; se fija en el compose/Dockerfile, no en `.env` | `app/Dockerfile`, `docker-compose.prod.yml` |

Argumento de build (no es variable de entorno): `INSTALAR_LIBREOFFICE` (1 por defecto; `0` da una imagen sin LibreOffice).

Constantes fijas en código (no configurables): 50 MB por archivo (`MAX_CONTENT_LENGTH`), 500 archivos por división (`MAX_ARCHIVOS_DIVISION`), 200 archivos por ZIP (`MAX_ARCHIVOS_EMPAQUETAR`), 40 páginas de OCR (`MAX_PAGINAS_OCR`).

```env
# .env de ejemplo (valores ficticios)
ADMIN_PASSWORD=cambia-esto
DATABASE_LOG_RETENTION_DAYS=30
UPLOAD_CLEANUP_DAYS=7
EDIT_SESSION_HOURS=8
DEBUG=False
FLASK_HOST=127.0.0.1
FLASK_PORT=5000
LOG_LEVEL=INFO
# Opcionales
# SOFFICE_PATH=C:\Program Files\LibreOffice\program\soffice.com
# PDF_FONTS_DIR=/ruta/a/fuentes/extra
```

Genera una contraseña real con `python -c "import secrets; print(secrets.token_hex(16))"` (sugerido por el README). **Nunca copies el `.env` del PC al servidor**: el del servidor es propio.

## 6. Puesta en marcha

### Prerequisitos

- Git y Python 3.12 (el de la imagen y el probado localmente).
- Opcional según lo que vayas a tocar: Node (para correr las pruebas de JS), LibreOffice (fidelidad de Word/Excel → PDF; Windows: `winget install TheDocumentFoundation.LibreOffice`), Docker con Compose (para OCR, Camelot completo y la receta de producción).

### Local sin Docker

1. Clona: `git clone https://github.com/b41r0nn/pdf_tooloffice.git` y entra en `pdf_tooloffice`.
2. Crea `.env` en la raíz (bloque de la sección 5; con `ADMIN_PASSWORD` si quieres probar `/admin/logs`).
3. Entorno virtual e instalación.
   - Windows (PowerShell):
     ```powershell
     python -m venv .venv
     .\.venv\Scripts\Activate.ps1
     pip install -r app\requirements.txt
     ```
   - Linux / WSL:
     ```bash
     python3 -m venv .venv && source .venv/bin/activate
     pip install -r app/requirements.txt
     ```
4. Para pruebas: `pip install -r app/requirements-dev.txt`.
5. Arranca desde la **raíz** del proyecto: `python run.py` (no `python app/run.py`). Para otros equipos de la red: `FLASK_HOST=0.0.0.0`.
6. Comprueba: `http://127.0.0.1:5000/health` debe devolver JSON con `"status":"ok"` y `"version":"2.9.0"`; `http://127.0.0.1:5000/` carga la interfaz.

No hay migraciones ni datos iniciales: `logs.db` y las carpetas `uploads/` se crean solas al arrancar. No hay usuarios ni superusuario (la interfaz no tiene login; solo `/admin/logs` pide contraseña).

### Local con Docker

```bash
docker compose up -d --build        # contenedor app-web-1, puerto 5000
docker compose logs -f web
docker compose build --build-arg INSTALAR_LIBREOFFICE=0   # imagen sin LibreOffice
```

Comprobar: `curl http://127.0.0.1:5000/health`. Los volúmenes son `./app/uploads` y `./app/database`.

### Producción (resumen; el detalle está en `CLAUDE.md`, sección «Despliegue»)

Acceso `ssh sysadmin-prod` (llave). `~/pdf_tooloffice` en el servidor **no es un repo git**. **No uses `tar` desde OneDrive** (arrastra permisos de solo lectura y el build queda incompleto: `templates/` y `static/` vacíos → 500). Receta vigente: `docker cp` del contenedor corriente a `~/pdf_deploy/app`, `scp` solo de los archivos cambiados, `docker tag` de punto de retorno, `docker build`, prueba en contenedor aparte en `127.0.0.1:3058`, retag a `latest` y `docker compose -f docker-compose.prod.yml up -d`, verificación con `curl http://192.168.1.250:3000/health`. Nunca copiar el `.env` del PC.

## 7. Problemas conocidos y solución

| Síntoma | Causa probable | Solución |
| --- | --- | --- |
| `ImportError: attempted relative import` | Se ejecutó `python app/run.py` | `python run.py` desde la raíz del proyecto |
| La app no arranca en local; error de SQLite | `app/database/logs.db` corrupto (pasó el 2026-11-25) | Mover/borrar `logs.db*`; se recrea al arrancar |
| 500 en producción tras desplegar; `TemplateNotFound`, `templates/` y `static/` vacíos | Se copió con `tar` desde OneDrive (permisos de solo lectura) | Usar `docker cp` + `scp` (sección 6) |
| El Dockerfile falla en el servidor | Finales de línea CRLF | `.gitattributes` fuerza LF. Compruébalo con `git ls-files --eol`, no con `grep -c $'\r'` en Git Bash (da falsos positivos) |
| Pantalla en blanco / página muerta tras tocar JS | `const` de nivel superior repetido entre scripts clásicos (ámbito global compartido) | Envolver en IIFE como `vista-paginas.js`; renombrar |
| El editor no carga | Navegador muy antiguo | Actualizar Chrome/Edge/Firefox |
| Ajustes del visor PDF.js sin efecto | `viewer.html` tiene CSP `style-src 'self'`: bloquea `<style>` en línea | Poner el CSS en `static/css/visor.css` |
| `PDFDocumentProxy.destroy()` no existe | API de PDF.js 6.4.299 | Usar `loadingTask.destroy()` |
| «Fuente similar…» al editar texto | La fuente original no está instalada donde corre la app | Instalarla o usar Docker (trae equivalentes libres) |
| Word/Excel → PDF pierde formato | Sin LibreOffice | Instalarlo o definir `SOFFICE_PATH` |
| `/admin/logs` siempre 401 | `ADMIN_PASSWORD` vacía o con el valor de ejemplo | Definirla en `.env` y enviarla en `X-Admin-Password` |
| Puerto en uso | Otro servicio (en el servidor el 5000 lo usa `kyocera-web`) | Cambiar `FLASK_PORT` / el mapeo de puertos |
| Un mensaje de error en inglés llega al usuario | `int()` de CPython con más de 4300 dígitos lanza su propio `ValueError` | Acotar los dígitos en la expresión regular |
| Dividir: Python y JS cuentan distinto los grupos | `str.strip()` y `trim()` recortan conjuntos distintos | Conjunto explícito compartido en `services.py` y `grupos.js` |
| Un aviso previo no se lee nunca | `showToast` reemplaza el anterior | Lo accionable va al final y al `.result-box` (`role="status"`) |
| Pruebas fallan al verificar con navegador (mediciones falsas) | Misma URL con mismo `#hash` no recarga; `canvas.width>0` con lienzo vacío; etc. | Ver la lista de 7 trampas en `CLAUDE.md` («Si vas a verificar algo en el navegador») |
| Comprimir/unir un PDF protegido devuelve un PDF **sin** contraseña, sin aviso | `_guardar()` (garbage+deflate) no conserva el cifrado en PyMuPDF 1.24.14 | Comportamiento conocido, pendiente de decisión del dueño (sección 9) |
| `doc.is_encrypted` es `False` en un PDF restringido | Un PDF con solo contraseña de dueño no cuenta como cifrado | Comparar `doc.permissions` con `PERMISOS_COMPLETOS` (3900) |
| Estampar: texto sale solapado en un rango estrecho de longitud | `_textbox()` escribe dos veces (a 10 pt parcial y a 7 pt completo) | Bug conocido, pendiente (sección 9) |
| Censurar: la zona queda blanca en vez de negra | `add_redact_annot` sin `fill=(0, 0, 0)` | Pasar siempre el color |
| Censurar: quedan metadatos | `set_metadata({})` no borra el XMP | Usar además `del_xml_metadata()` |
| Estampar texto diagonal no rota | `Shape.finish(morph=…)` no rota texto de `insert_text` | `page.insert_text(..., morph=(pivot, fitz.Matrix(45)))` |
| Estampar en páginas con `/Rotate` sale desalineado | Coordenadas de página rotada | `page.remove_rotation()` antes de insertar |
| Un PDF firmado digitalmente sale con la firma invalidada | El archivo se reescribe | Esperable en todas las herramientas |

## 8. Comandos útiles

```bash
# Pruebas
python -m pytest -q                              # suite completa
python -m pytest tests/test_division.py -v       # un archivo
node --check app/static/js/main.js               # sintaxis de un script del navegador

# Servidor local en otro puerto
FLASK_HOST=127.0.0.1 FLASK_PORT=5077 python run.py

# Docker local
docker compose up -d --build
docker compose logs -f web

# Producción (desde el PC; alias SSH sysadmin-prod)
ssh sysadmin-prod 'docker logs -f pdf_tooloffice'
curl http://192.168.1.250:3000/health
# Volver atrás: docker tag pdf_tooloffice:pre-<versión> pdf_tooloffice:latest
#   y cd ~/pdf_tooloffice && docker compose -f docker-compose.prod.yml up -d

# Finales de línea (comprobación fiable)
git ls-files --eol
```

- **Despliegue:** receta completa en `CLAUDE.md` («Despliegue — NO es `git push` ni `tar` desde OneDrive»). El `README.md` aún muestra una receta con `tar` que `CLAUDE.md` desaconseja: seguir `CLAUDE.md`.
- **Pruebas:** no hay CI; la cadena es suite verde → push + PR → merge → despliegue. Se corre en dos entornos que se complementan: Windows omite 3 (OCR y Camelot) y la imagen Docker omite las de JS (no trae `node`). `python -m pytest --collect-only -q` recoge hoy 294 pruebas (coincide con la memoria: 291 + 3 omitidas en Windows, al 2026-12-02). Para correr las 3 de Windows dentro de la imagen: `docker run --rm --user root -v ~/pdf_tooloffice:/src:ro --entrypoint sh pdf_tooloffice:<tag> -c "cp -r /src /work && cd /work && pip install -q pytest && python -m pytest -q"`.
- **Lint:** no hay configuración de linter en el repo (`no documentado`).
- **Respaldos:** `sudo bash ~/pdf_respaldo.sh` en el servidor (pendiente de ejecutar; ver sección 4).
- **Logs de actividad:** `/admin/logs` y `/admin/logs/export` con `X-Admin-Password`.
- **Endpoints:** `/api/paginas`, `/api/union`, `/api/division`, `/api/conversion`, `/api/compresion`, `/api/cifrado`, `/api/desbloqueo`, `/api/estampado`, `/api/empaquetar`, y `/api/edicion/...` (incluye `censurar` y `buscar`), `/health`. Atajos de pestaña: `/#compresion`, `#union`, `#division`, `#conversion`, `#cifrado`, `#editar`.

### Reglas de trabajo (de `CLAUDE.md`)

Español en código, mensajes y commits; **sin dependencias nuevas** (decisión del dueño); sin `Co-Authored-By` ni menciones a una IA en commits/PR; LF; accesibilidad (`<button>` reales, `aria-label`, foco visible, contraste AA); responsivo de 320 a 1440 px sin desbordes. No hacer commit, push ni despliegue sin que el dueño lo pida.

## 9. Pendientes y deuda técnica

| Pendiente | Detalle | Origen |
| --- | --- | --- |
| Pérdida silenciosa de cifrado | Comprimir, unir, dividir o editar un PDF protegido (dando su contraseña) devuelve un PDF sin contraseña y sin aviso. Opciones: (a) `form-hint` en esas pestañas, (b) que `_guardar()` conserve el cifrado, (c) dejarlo documentado. Sin decidir | handoff §12, `CLAUDE.md`, `app/services.py` (`_guardar`) |
| Bug `_textbox()` (v2.8.1 prevista) | Doble escritura cuando el texto cabe parcialmente a 10 pt y completo a 7 pt. Fix: medir antes con `get_text_length` o hacer dry-run. **Sigue presente en el código** | memoria `pdf-tooloffice`, `app/services.py:945` |
| Caracteres fuera de Latin-1 en estampar | Pueden salir como `?` con Helvetica integrada; aceptado por ahora | comentario en `_textbox` |
| Sin pruebas de la mitad asíncrona de `vista-paginas.js` | La guarda de generación (carga lenta vs PDF reemplazado) solo tiene verificación manual | memoria, handoff §11 |
| README desactualizado | Dice v2.6.0 y 244 pruebas; no documenta Censurar (v2.7.0) ni Estampar (v2.8.0), ni `/api/estampado`, ni los endpoints `censurar`/`buscar`; conserva la receta de despliegue con `tar` | `README.md` frente a `app/__init__.py` |
| `CLAUDE.md` con comando de prueba inconsistente | El ejemplo de `docker run` de prueba monta `/app/database` y `/app/uploads`, pero la imagen usa `/srv/app/...` | `CLAUDE.md` frente a `docker-compose.prod.yml` |
| Menores aparcados en v2.6.0 | En una tanda con fallos se pierde el resumen de pesos; el icono verde sale aunque no se procese ninguno; la prueba del encabezado solo mira el JS; ids `paso-poner`/`paso-quitar` sin prefijo `cif-`; `/api/desbloqueo` sin límite de intentos | handoff §10 |
| Sin autenticación ni límite de peticiones en la interfaz | Aceptable solo en red interna; recomendado HTTPS con proxy inverso | `AUDITORIA_2026-10.md`, `README.md` |
| Licencia | PyMuPDF es AGPL-3.0 y la app declara CC BY-NC 4.0; revisar si se distribuye o se ofrece a terceros | `AUDITORIA_2026-10.md` |
| Medir una tanda real escaneada | Contra el límite de 50 MB; con PDF sintético de 100 páginas: 50 archivos en 0,20 s y 130 MB de memoria | memoria `pdf-tooloffice` |
| Respaldo del servidor | `sudo bash ~/pdf_respaldo.sh` pendiente desde 2026-10-23 | memoria `pdf-tooloffice` |
| Ramas ya mezcladas por borrar | `feat/division-bloques`, `feat/varios-archivos`, `feat/desbloquear-pdf` (locales y remotas; el borrado remoto lo denegó el entorno) | handoff §11 |
| PDF → Excel: escaneados | 80 % de filas reconstruidas con OCR; Docling descartado por peso y tiempo | `AUDITORIA_2026-10.md` |
| Aviso `The fitz API is deprecated` en el log | Lo emite `pdf2docx` (dependencia externa) | `AUDITORIA_2026-10.md` |
| Excel/Word protegidos | Quitar contraseña solo funciona con PDF; Office exigiría `msoffcrypto-tool` (dependencia nueva, decisión del dueño) | handoff §6 |

### Basura y restos en la raíz

- **`test_editado*.pdf`**: 17 archivos de pruebas manuales del editor (`test_editado.pdf`, `test_editado_base14*.pdf`, `test_editado_manual*.pdf`, `test_editado_embedded*.pdf`…), más `test_editar.pdf`, `test_editar_embedded.pdf`, `test_editar_antes.png`, `test_editar_despues.png` y `test_compresion.ps1`. No están en git (los cubre `.gitignore`: `/test_editad*.pdf`, `/test_editar*.pdf`, `/test_editar_*.png`); la auditoría dice que se pueden borrar a mano. No se abrieron.
- `legacy/` (versión anterior, no se usa), `database/` en la raíz (carpeta vacía), `app/run.py` (duplica `run.py`; el README admite ambos), `Flujo PDF tools` (archivo sin extensión de 19 KB fechado 2026-04-16, sin documentar) y `mapa_procesos_front_pdf_tooloffice.svg` (único archivo suelto versionado; no documentado).
- `.venv_test` y `.venv_wsl`: entornos virtuales locales ignorados por git.
- `.superpowers/sdd/*/progress.md`: ledger de cada sprint; al retomar trabajo, el estado está ahí y en `git log`/`git status`.

## Preguntas abiertas

- ¿Qué se hace con la pérdida de cifrado en `_guardar()`? (decisión del dueño, sin resolver).
- Producción verificada en 2.9.0 el 2026-12-11 contra `http://192.168.1.250:3000/health`.
- Pruebas: resuelto. `pytest --collect-only` da 294 (237 funciones `def test` más las parametrizadas); la suite no se ejecutó. Ojo: `.venv_test` no tiene pytest instalado (solo pip y greenlet); hay que ejecutar `pip install -r app/requirements-dev.txt` en un venv.
- ¿Para qué sirve el archivo `Flujo PDF tools` y se puede borrar?
- ¿Qué carpeta del servidor es la real: `/home/sistemas/pdf_tooloffice` (README) o `~/pdf_tooloffice` (CLAUDE.md)? Se asumen la misma (el usuario es `sistemas`).
- ¿Se desplegó con éxito el respaldo `pdf_respaldo.sh`? No consta.
- No hay `.env.example`, linter configurado ni versiones fijadas de `requirements.txt`: `no documentado` si existe una versión exacta usada en producción (la imagen actual de producción tiene la respuesta).
