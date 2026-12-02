import io

import pymupdf as fitz
import pytest

from app.services import MAX_RESULTADOS_BUSQUEDA, buscar_texto_en_pdf, redactar_pdf

TEXTO_SECRETO = 'NIT 900.123.456'
BBOX_TEXTO = [50.0, 85.0, 400.0, 115.0]   # cubre insert_text en (72, 100)


def _pdf_simple(texto=TEXTO_SECRETO, paginas=1):
    with fitz.open() as doc:
        for _ in range(paginas):
            doc.new_page().insert_text((72, 100), texto, fontsize=12)
        return doc.tobytes()


def _en_archivo(tmp_path, datos, nombre='entrada.pdf'):
    ruta = tmp_path / nombre
    ruta.write_bytes(datos)
    return str(ruta)


def _pixeles_oscuros(datos_pdf, clip, pagina=0):
    with fitz.open('pdf', datos_pdf) as doc:
        pix = doc[pagina].get_pixmap(dpi=72, clip=fitz.Rect(clip), colorspace=fitz.csGRAY)
        return sum(1 for b in pix.samples if b < 128)


# ── Tests de redacción ──────────────────────────────────────────────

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
    oscuros = _pixeles_oscuros(resultado, BBOX_TEXTO)
    assert oscuros > 10


def test_limpiar_metadata_vacia_campos(tmp_path):
    with fitz.open() as doc:
        doc.new_page().insert_text((72, 100), 'x', fontsize=12)
        doc.set_metadata({'author': 'Autor Original', 'title': 'Titulo'})
        datos = doc.tobytes()
    ruta = _en_archivo(tmp_path, datos)
    resultado = redactar_pdf(ruta, [{'pagina': 0, 'bbox': BBOX_TEXTO}], limpiar_metadata=True)
    with fitz.open(stream=resultado) as doc:
        meta = doc.metadata
        assert not meta.get('author')
        assert not meta.get('title')


def test_limpiar_metadata_borra_xmp(tmp_path):
    with fitz.open() as doc:
        doc.new_page().insert_text((72, 100), 'x', fontsize=12)
        doc.set_metadata({'author': 'Autor', 'title': 'Titulo'})
        datos = doc.tobytes()
    ruta = _en_archivo(tmp_path, datos)
    resultado = redactar_pdf(ruta, [{'pagina': 0, 'bbox': BBOX_TEXTO}], limpiar_metadata=True)
    with fitz.open(stream=resultado) as doc:
        xmp = doc.get_xml_metadata()
        assert not xmp or b'Autor' not in xmp.encode()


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
        redactar_pdf(ruta, [{'pagina': 0, 'bbox': [200.0, 85.0, 50.0, 115.0]}])


def test_redactar_bbox_invalido_y(tmp_path):
    ruta = _en_archivo(tmp_path, _pdf_simple())
    with pytest.raises(ValueError):
        redactar_pdf(ruta, [{'pagina': 0, 'bbox': [50.0, 115.0, 200.0, 85.0]}])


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
    with fitz.open() as doc:
        page = doc.new_page(width=842, height=595)
        page.insert_text((100, 300), 'SECRETO_LAND', fontsize=12)
        ruta = _en_archivo(tmp_path, doc.tobytes())
    resultado = redactar_pdf(ruta, [{'pagina': 0, 'bbox': [80.0, 285.0, 500.0, 315.0]}])
    with fitz.open(stream=resultado) as doc:
        assert 'SECRETO_LAND' not in doc[0].get_text()


# ── Tests de búsqueda ───────────────────────────────────────────────

def test_buscar_texto_encuentra_ocurrencias(tmp_path):
    ruta = _en_archivo(tmp_path, _pdf_simple(paginas=3))
    resultados = buscar_texto_en_pdf(ruta, TEXTO_SECRETO)
    assert len(resultados) == 3
    assert [r['pagina'] for r in resultados] == [0, 1, 2]
    assert all(len(r['bbox']) == 4 for r in resultados)


def test_buscar_texto_no_encontrado(tmp_path):
    ruta = _en_archivo(tmp_path, _pdf_simple())
    assert buscar_texto_en_pdf(ruta, 'INEXISTENTE_XYZ') == []


def test_buscar_texto_vacio_retorna_vacio(tmp_path):
    ruta = _en_archivo(tmp_path, _pdf_simple())
    assert buscar_texto_en_pdf(ruta, '') == []


# ── Tests de endpoints ──────────────────────────────────────────────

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
    import app.routes_edicion as re_mod
    monkeypatch.setattr(re_mod, 'MAX_RESULTADOS_BUSQUEDA', 2)
    with fitz.open() as doc:
        for _ in range(3):
            doc.new_page().insert_text((72, 100), 'XX', fontsize=12)
        datos = doc.tobytes()
    resp_ses = client.post(
        '/api/edicion',
        data={'archivo': (io.BytesIO(datos), 'multi.pdf')},
        content_type='multipart/form-data',
    )
    sid = resp_ses.get_json()['id']
    resp = client.post(f'/api/edicion/{sid}/buscar', json={'texto': 'XX'})
    assert resp.status_code == 200
    assert resp.get_json()['truncado'] is True
