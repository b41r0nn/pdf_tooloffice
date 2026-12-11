"""Quitar el fondo de una firma escaneada o fotografiada (firma-imagen.js).

`quitarFondo` no toca el DOM a propósito: recibe los píxeles RGBA y devuelve otros
nuevos, recortados al trazo. Así se ejecuta con node igual que grupos.js. Las imágenes
de prueba son sintéticas: papel blanco, papel con una sombra fuerte de lado a lado y
papel con manchas y ruido de cámara. En todas, el papel tiene que salir transparente y
el trazo opaco.
"""

import json
import os
import shutil
import subprocess

import pytest

RAIZ = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
FIRMA_JS = os.path.join(RAIZ, 'app', 'static', 'js', 'firma-imagen.js')

# Pinta una "firma" (dos trazos) sobre un fondo y mide el resultado. Devuelve, por caso,
# cuánto papel quedó visible, cuánto trazo quedó opaco y el tamaño del recorte.
GUION = r'''
const { quitarFondo } = require(process.argv[2]);
const casos = JSON.parse(process.argv[3]);

// Generador fijo: el ruido sale igual en cada ejecución.
let semilla = 12345;
const azar = () => ((semilla = (semilla * 1103515245 + 12345) % 2147483648) / 2147483648);

function papel(fondo, x, y, w, h) {
  if (fondo === 'blanco') return 245;
  if (fondo === 'sombra') return 250 - 140 * (x / (w - 1));           // de 250 a 110
  if (fondo === 'irregular') {
    const mancha = 30 * Math.sin(x / 23) * Math.cos(y / 17) + 20 * Math.sin((x + y) / 41);
    return 215 + mancha + (azar() - 0.5) * 16;                          // manchas + ruido
  }
  throw new Error('fondo desconocido: ' + fondo);
}

// Dos trazos gruesos: uno horizontal y uno inclinado. La tinta oscurece el papel
// (multiplica), como pasa en una foto real: bajo la sombra, la tinta también es más oscura.
let grosor = 3;
function esTrazo(x, y, w, h) {
  const horizontal = Math.abs(y - h * 0.5) < grosor && x > w * 0.2 && x < w * 0.8;
  const inclinado = Math.abs((y - h * 0.25) - (x - w * 0.3) * 0.6) < 3 && x > w * 0.3 && x < w * 0.6;
  return horizontal || inclinado;
}

const salida = casos.map(({ fondo, w, h, tinta, transparente, trazo }) => {
  grosor = trazo || 3;
  const datos = new Uint8ClampedArray(w * h * 4);
  for (let y = 0; y < h; y++) for (let x = 0; x < w; x++) {
    const i = (y * w + x) * 4;
    const p = papel(fondo, x, y, w, h);
    const t = esTrazo(x, y, w, h);
    const [r, g, b] = t ? tinta : [255, 255, 255];
    datos[i] = p * r / 255; datos[i + 1] = p * g / 255; datos[i + 2] = p * b / 255;
    datos[i + 3] = transparente && !t ? 0 : 255;
  }
  const copia = Uint8ClampedArray.from(datos);
  const res = quitarFondo(datos, w, h);
  const intacta = datos.every((v, i) => v === copia[i]);
  if (!res) return { vacio: true, intacta };

  // Se recorre la imagen original y se mira el píxel equivalente del recorte.
  let papelVisible = 0, papelTotal = 0, trazoOpaco = 0, trazoTotal = 0;
  let azulSobreRojo = 0;
  for (let y = 0; y < h; y++) for (let x = 0; x < w; x++) {
    const t = esTrazo(x, y, w, h);
    // Los bordes del trazo son mezcla: no cuentan ni como papel ni como trazo.
    const cerca = !t && [[-2,0],[2,0],[0,-2],[0,2]].some(([dx, dy]) => esTrazo(x + dx, y + dy, w, h));
    if (cerca) continue;
    const rx = x - res.x, ry = y - res.y;
    const dentro = rx >= 0 && ry >= 0 && rx < res.ancho && ry < res.alto;
    const j = (ry * res.ancho + rx) * 4;
    const alfa = dentro ? res.datos[j + 3] : 0;
    if (t) {
      trazoTotal++;
      if (alfa >= 230) trazoOpaco++;
      if (dentro) azulSobreRojo += res.datos[j + 2] - res.datos[j];
    } else {
      papelTotal++;
      if (alfa > 25) papelVisible++;
    }
  }
  return {
    vacio: false, intacta,
    papelVisible: papelVisible / papelTotal,
    trazoOpaco: trazoOpaco / trazoTotal,
    azulSobreRojo: azulSobreRojo / trazoTotal,
    recorte: [res.x, res.y, res.ancho, res.alto],
    largoDatos: res.datos.length,
  };
});
console.log(JSON.stringify(salida));
'''

NEGRA = [30, 30, 30]
AZUL = [40, 60, 170]


def _node(tmp_path, casos):
    ruta = tmp_path / 'guion.js'
    ruta.write_text(GUION, encoding='utf-8')
    salida = subprocess.run(['node', str(ruta), FIRMA_JS, json.dumps(casos)],
                            capture_output=True, text=True, timeout=60)
    assert salida.returncode == 0, salida.stderr
    return json.loads(salida.stdout)


necesita_node = pytest.mark.skipif(not shutil.which('node'), reason='node no está instalado')


@necesita_node
@pytest.mark.parametrize('fondo', ['blanco', 'sombra', 'irregular'])
def test_el_papel_queda_transparente_y_el_trazo_opaco(tmp_path, fondo):
    r = _node(tmp_path, [{'fondo': fondo, 'w': 400, 'h': 200, 'tinta': NEGRA}])[0]
    assert not r['vacio']
    assert r['papelVisible'] < 0.005, r      # menos del 0,5 % del papel queda a la vista
    assert r['trazoOpaco'] > 0.97, r          # el trazo se conserva entero


@necesita_node
def test_un_trazo_mas_ancho_que_varios_bloques_no_se_toma_por_papel(tmp_path):
    # Con 400 px de ancho cada bloque mide 10 px; el trazo horizontal mide 24.
    r = _node(tmp_path, [{'fondo': 'sombra', 'w': 400, 'h': 200, 'tinta': NEGRA, 'trazo': 12}])[0]
    assert r['trazoOpaco'] > 0.97, r
    assert r['papelVisible'] < 0.005, r


@necesita_node
def test_la_imagen_original_no_se_modifica(tmp_path):
    r = _node(tmp_path, [{'fondo': 'irregular', 'w': 300, 'h': 150, 'tinta': NEGRA}])[0]
    assert r['intacta']


@necesita_node
def test_recorta_al_trazo_y_devuelve_pixeles_del_tamano_del_recorte(tmp_path):
    r = _node(tmp_path, [{'fondo': 'blanco', 'w': 400, 'h': 200, 'tinta': NEGRA}])[0]
    x, y, ancho, alto = r['recorte']
    # Los trazos van de x=80 a x=320 y de y≈50 a y≈103; el recorte los abraza con margen.
    assert 60 <= x <= 80 and 30 <= y <= 50, r['recorte']
    assert 240 <= ancho <= 290 and 50 <= alto <= 100, r['recorte']
    assert r['largoDatos'] == ancho * alto * 4


@necesita_node
def test_conserva_el_color_de_la_tinta(tmp_path):
    r = _node(tmp_path, [{'fondo': 'sombra', 'w': 400, 'h': 200, 'tinta': AZUL}])[0]
    assert r['trazoOpaco'] > 0.97, r
    assert r['azulSobreRojo'] > 60, r         # sigue siendo azul, no gris ni negro


@necesita_node
def test_un_png_ya_transparente_no_gana_fondo(tmp_path):
    r = _node(tmp_path, [{'fondo': 'blanco', 'w': 300, 'h': 150, 'tinta': NEGRA,
                          'transparente': True}])[0]
    assert r['papelVisible'] == 0
    assert r['trazoOpaco'] > 0.97


@necesita_node
def test_una_hoja_sin_trazo_no_devuelve_nada(tmp_path):
    guion = tmp_path / 'vacia.js'
    guion.write_text(
        "const { quitarFondo } = require(process.argv[2]);\n"
        "const d = new Uint8ClampedArray(200 * 100 * 4).fill(240);\n"
        "console.log(JSON.stringify(quitarFondo(d, 200, 100)));\n", encoding='utf-8')
    salida = subprocess.run(['node', str(guion), FIRMA_JS], capture_output=True, text=True, timeout=30)
    assert salida.returncode == 0, salida.stderr
    assert salida.stdout.strip() == 'null'
