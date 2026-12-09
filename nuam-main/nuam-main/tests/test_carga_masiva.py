"""Pruebas integrales de la carga masiva (CSV): revisión, confirmación, actualización por llave,
errores, seguridad, auditoría y estrés."""
import base64
import time

import pytest
from django.core.files.uploadedfile import SimpleUploadedFile

from calificaciones.carga import MAX_BYTES, MAX_FILAS
from calificaciones.factores import NUMEROS
from calificaciones.models import Calificacion, LogAuditoria
from conftest import datos_calificacion, nuevo_cliente, token

pytestmark = pytest.mark.django_db

CAB_FACTORES = ("Ejercicio;Mercado;Instrumento;Fecha;Secuencia;Numero de dividendo;Tipo sociedad;Valor Historico;"
                + ";".join(f"Factor {n}" for n in NUMEROS))
CAB_MONTOS = CAB_FACTORES.replace("Factor ", "Monto ")


def fila(valores=None, instrumento="COPEC", sec=10050, mercado="ACN", fecha="10-05-2025", ejercicio=2025):
    valores = {8: "0.6", 9: "0.4"} if valores is None else valores
    return ";".join([str(ejercicio), mercado, instrumento, fecha, str(sec), "123456", "A", "0"]
                    + [valores.get(n, "0") for n in NUMEROS])


def archivo(*filas, cab=CAB_FACTORES):
    return "\n".join([cab, *filas]).encode("utf-8")


def subir(cli, contenido, nombre="carga.csv"):
    t = token(cli, "/carga-masiva")
    return cli.post("/carga-masiva", data={
        "csrfmiddlewaretoken": t, "accion": "previsualizar",
        "archivo": SimpleUploadedFile(nombre, contenido, content_type="text/csv")})


def confirmar(cli, contenido, nombre="carga.csv"):
    t = token(cli, "/carga-masiva")
    return cli.post("/carga-masiva", data={
        "csrfmiddlewaretoken": t, "accion": "confirmar", "nombre": nombre,
        "contenido": base64.b64encode(contenido).decode()})


def ingreso_manual(cli, **extra):
    t = token(cli, "/calificaciones/nueva")
    return cli.post("/calificaciones/nueva", data=datos_calificacion(csrfmiddlewaretoken=t, **extra))


# ---------- Flujo principal ----------
def test_revisar_el_archivo_no_guarda_nada(admin):
    r = subir(admin, archivo(fila()))
    html = r.content.decode()
    assert r.status_code == 200 and "Confirmar carga" in html and "Nueva" in html
    assert Calificacion.objects.count() == 0


def test_confirmar_crea_las_calificaciones(admin):
    r = confirmar(admin, archivo(fila(), fila(instrumento="ENEL", sec=10051, mercado="CFI")))
    assert r.status_code == 302 and r["Location"].endswith("/mantenedor")
    assert Calificacion.objects.count() == 2
    c = Calificacion.objects.get(instrumento="COPEC")
    assert c.mercado == "Acciones" and c.origen == "archivo"
    assert c.factor_8 == 0.6 and c.factor_9 == 0.4 and c.dividendo == 123456
    assert Calificacion.objects.get(instrumento="ENEL").mercado == "CFI"


def test_actualiza_la_calificacion_existente_por_llave(admin):
    ingreso_manual(admin)                                     # CHILE / Acciones / 2025 / 10050, origen manual
    assert Calificacion.objects.get().origen == "manual"
    confirmar(admin, archivo(fila(instrumento="CHILE", mercado="Acciones")))
    assert Calificacion.objects.count() == 1                  # no duplica
    c = Calificacion.objects.get()
    assert c.factor_8 == 0.6 and c.origen == "archivo"


def test_la_revision_distingue_nuevas_y_actualizaciones(admin):
    ingreso_manual(admin)
    html = subir(admin, archivo(fila(instrumento="CHILE", mercado="Acciones"), fila(instrumento="NUEVA", sec=10077))).content.decode()
    assert "Actualiza existente" in html and "Nueva" in html


def test_carga_por_montos_calcula_los_factores(admin):
    confirmar(admin, archivo(fila({8: "100", 9: "100"}), cab=CAB_MONTOS))
    c = Calificacion.objects.get()
    assert c.monto_8 == 100 and c.factor_8 == 0.5 and c.factor_9 == 0.5


def test_acepta_decimales_con_coma_y_fechas_en_ambos_formatos(admin):
    confirmar(admin, archivo(fila({8: "0,6", 9: "0,4"}, fecha="10-05-2025"),
                             fila({8: "0,6", 9: "0,4"}, instrumento="OTRA", sec=10051, fecha="2025-05-10")))
    assert Calificacion.objects.count() == 2
    assert {str(c.fecha_pago) for c in Calificacion.objects.all()} == {"2025-05-10"}


def test_acepta_separador_coma(admin):
    confirmar(admin, archivo(fila()).replace(b";", b","))
    assert Calificacion.objects.count() == 1


# ---------- Errores: todo o nada ----------
def test_una_fila_con_error_bloquea_toda_la_carga(admin):
    contenido = archivo(fila(), fila(instrumento="ENEL", sec=500))
    html = subir(admin, contenido).content.decode()
    assert "10.000" in html and "Confirmar carga" not in html
    r = confirmar(admin, contenido)                           # aunque se fuerce la confirmación
    assert r.status_code == 200 and Calificacion.objects.count() == 0


def test_clave_repetida_dentro_del_archivo(admin):
    r = confirmar(admin, archivo(fila(), fila()))
    assert r.status_code == 200 and "Clave repetida" in r.content.decode()
    assert Calificacion.objects.count() == 0


def test_suma_de_factores_mayor_a_uno_se_rechaza(admin):
    r = confirmar(admin, archivo(fila({8: "0.7", 9: "0.5"})))
    assert r.status_code == 200 and "superar 1" in r.content.decode()


def test_fecha_de_otro_ejercicio_o_con_anio_absurdo_se_rechaza(admin):
    for fecha in ("18-05-2001", "10-05-1009"):
        html = subir(admin, archivo(fila(fecha=fecha))).content.decode()
        assert "Confirmar carga" not in html and ("debe pertenecer al ejercicio" in html or "entre 1990 y 2100" in html)


def test_mercado_desconocido_y_fecha_invalida(admin):
    html = subir(admin, archivo(fila(mercado="XYZ", fecha="ayer"))).content.decode()
    assert "no reconocido" in html and "DD-MM-AAAA" in html


def test_columnas_obligatorias_faltantes(admin):
    html = subir(admin, b"Ejercicio;Mercado\n2025;ACN").content.decode()
    assert "Faltan columnas obligatorias" in html


def test_archivo_sin_extension_csv(admin):
    assert "extensión .csv" in subir(admin, archivo(fila()), nombre="datos.xlsx").content.decode()


def test_archivo_demasiado_grande(admin):
    assert "tamaño máximo" in subir(admin, b"a" * (MAX_BYTES + 10)).content.decode()


def test_sin_archivo_seleccionado(admin):
    t = token(admin, "/carga-masiva")
    r = admin.post("/carga-masiva", data={"csrfmiddlewaretoken": t, "accion": "previsualizar"})
    assert "Seleccione un archivo" in r.content.decode()


def test_contenido_manipulado_en_la_confirmacion(admin):
    t = token(admin, "/carga-masiva")
    r = admin.post("/carga-masiva", data={"csrfmiddlewaretoken": t, "accion": "confirmar",
                                          "nombre": "x.csv", "contenido": "@@@no-es-base64"})
    assert r.status_code == 200 and Calificacion.objects.count() == 0


# ---------- Seguridad y autorización ----------
def test_requiere_sesion():
    for url in ("/carga-masiva", "/carga-masiva/formato"):
        r = nuevo_cliente().get(url)
        assert r.status_code == 302 and "/login" in r["Location"]


def test_post_sin_token_csrf_es_rechazado(admin):
    assert admin.post("/carga-masiva", data={"accion": "confirmar", "contenido": "", "nombre": "x.csv"}).status_code == 400


def test_cada_corredor_carga_solo_en_su_cuenta(admin, corredor):
    ingreso_manual(admin)                                     # fila del administrador
    confirmar(corredor, archivo(fila(instrumento="CHILE", mercado="Acciones")))   # misma llave, otro usuario
    assert Calificacion.objects.count() == 2                  # no pisó la del administrador
    ajena = Calificacion.objects.get(usuario__correo="admin@nuam.cl")
    propia = Calificacion.objects.get(usuario__correo="corredor1@nuam.cl")
    assert ajena.origen == "manual" and ajena.factor_8 == 0.52277431
    assert propia.origen == "archivo" and propia.factor_8 == 0.6


def test_xss_en_el_archivo_se_escapa(admin):
    malicioso = archivo(fila(instrumento="<script>alert(1)</script>"))
    assert "<script>alert(1)</script>" not in subir(admin, malicioso).content.decode()
    confirmar(admin, malicioso)
    html = admin.get("/mantenedor").content.decode()
    assert "<script>alert(1)</script>" not in html and "&lt;script&gt;" in html


# ---------- Auditoría y formato ----------
def test_la_carga_queda_en_el_log(admin):
    confirmar(admin, archivo(fila()), nombre="mi_carga.csv")
    log = LogAuditoria.objects.get(accion="CARGA_MASIVA")
    assert "mi_carga.csv" in log.detalle and "1 nuevas" in log.detalle and log.usuario_nombre == "Administrador"


def test_descarga_del_formato_esperado(admin):
    r = admin.get("/carga-masiva/formato")
    assert r.status_code == 200 and r["Content-Type"].startswith("text/csv") and "attachment" in r["Content-Disposition"]
    assert "Factor 8" in r.content.decode("utf-8-sig")
    assert "Monto 8" in admin.get("/carga-masiva/formato?tipo=montos").content.decode("utf-8-sig")


def test_el_formato_descargado_se_puede_cargar(admin):
    cuerpo = admin.get("/carga-masiva/formato").content
    assert confirmar(admin, cuerpo).status_code == 302
    assert Calificacion.objects.count() == 1


# ---------- Estrés ----------
def test_estres_carga_de_1000_filas(admin):
    contenido = archivo(*[fila(instrumento=f"INST{i}", sec=20000 + i) for i in range(MAX_FILAS)])
    t0 = time.perf_counter()
    r = confirmar(admin, contenido)
    total = time.perf_counter() - t0
    print(f"\n[PERF] carga masiva de {MAX_FILAS} filas: {total:.2f} s")
    assert r.status_code == 302 and Calificacion.objects.count() == MAX_FILAS
    assert total < 30
