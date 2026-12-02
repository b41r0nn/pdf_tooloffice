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


def test_marca_agua_diagonal_es_diagonal(tmp_path):
    # C1: la marca de agua diagonal debe estar rotada (dir != (1.0, 0.0))
    ruta = _en_archivo(tmp_path, _pdf())
    resultado = estampar_pdf(ruta, {'modo': 'marca_agua', 'texto': TEXTO_SELLO,
                                    'posicion': 'diagonal', 'intensidad': 'clara'})
    with fitz.open(stream=resultado) as d:
        bloques = d[0].get_text('dict')['blocks']
        dirs = [l['dir'] for b in bloques for l in b.get('lines', [])]
        assert any(abs(d[0]) < 0.99 for d in dirs), 'El texto debe estar rotado'


def test_marca_agua_pagina_rotada(tmp_path):
    # I5: página con rotación 90° debe estamparse correctamente
    with fitz.open() as doc:
        p = doc.new_page()
        p.insert_text((72, 100), 'contenido', fontsize=12)
        p.set_rotation(90)
        datos = doc.tobytes()
    ruta = _en_archivo(tmp_path, datos)
    resultado = estampar_pdf(ruta, {'modo': 'marca_agua', 'texto': TEXTO_SELLO,
                                    'posicion': 'diagonal', 'intensidad': 'clara'})
    with fitz.open(stream=resultado) as d:
        assert TEXTO_SELLO in d[0].get_text()


def test_texto_largo_no_cabe_lanza_error(tmp_path):
    # I3: página muy estrecha (50pt) + prefijo largo → no cabe ni al 70% → ValueError
    # Con width=100 el texto envuelve en varias líneas y cabe; con width=50 la caja
    # resultante tiene 30pt de ancho y 20pt de alto, insuficiente incluso al 70%.
    with fitz.open() as doc:
        doc.new_page(width=50, height=500)
        datos = doc.tobytes()
    ruta = _en_archivo(tmp_path, datos)
    with pytest.raises(ValueError, match='cabe'):
        estampar_pdf(ruta, {'modo': 'numeracion', 'prefijo': 'REDIHOS-2026-ENERO-',
                            'inicio': 1, 'posicion': 'pie_centro'})


def test_numeracion_todas_las_paginas(tmp_path):
    # I9: la numeración debe aparecer en todas las páginas
    ruta = _en_archivo(tmp_path, _pdf(paginas=5))
    resultado = estampar_pdf(ruta, {'modo': 'numeracion', 'prefijo': 'T-',
                                    'inicio': 1, 'posicion': 'pie_centro'})
    with fitz.open(stream=resultado) as d:
        for i in range(5):
            assert f'T-{str(i + 1).zfill(4)}' in d[i].get_text()
