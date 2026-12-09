"""Pruebas unitarias de la carga masiva: lectura del CSV y conversión de filas (sin base de datos)."""
import datetime

import pytest

from calificaciones import carga
from calificaciones.factores import NUMEROS


def cabecera(tipo="Factor", extra=""):
    base = "Ejercicio;Mercado;Instrumento;Fecha;Secuencia;Numero de dividendo;Tipo sociedad;Valor Historico;"
    return base + ";".join(f"{tipo} {n}" for n in NUMEROS) + extra


def fila(valores=None, sec="10050", mercado="ACN", fecha="10-05-2025", tipo_soc="A"):
    valores = valores or {8: "0.6", 9: "0.4"}
    return ";".join(["2025", mercado, "COPEC", fecha, sec, "123456", tipo_soc, "0"]
                    + [valores.get(n, "0") for n in NUMEROS])


def csv_bytes(*lineas, cod="utf-8"):
    return "\n".join(lineas).encode(cod)


def test_lee_archivo_de_factores_con_nombres_del_hdu():
    modo, filas = carga.leer_archivo(csv_bytes(cabecera(), fila()))
    assert modo == "factores" and len(filas) == 1
    linea, reg = filas[0]
    assert linea == 2 and reg["instrumento"] == "COPEC" and reg["factor_8"] == "0.6"
    assert reg["dividendo"] == "123456" and reg["secuencia_evento"] == "10050"


def test_lee_archivo_de_montos():
    modo, filas = carga.leer_archivo(csv_bytes(cabecera("Monto"), fila({8: "100", 9: "300"})))
    assert modo == "montos" and filas[0][1]["monto_9"] == "300"


def test_acepta_nombres_con_guion_bajo_y_delimitador_coma():
    cab = ",".join(["ejercicio", "mercado", "instrumento", "fecha_pago", "secuencia_evento"]
                   + [f"factor_{n}" for n in NUMEROS])
    datos = ",".join(["2025", "CFI", "X", "2025-05-10", "10050"] + ["0"] * len(NUMEROS))
    modo, filas = carga.leer_archivo(csv_bytes(cab, datos))
    assert modo == "factores" and filas[0][1]["mercado"] == "CFI"


def test_acepta_latin1_y_tildes_en_la_cabecera():
    cab = cabecera().replace("Numero de dividendo", "Número de dividendo")
    modo, filas = carga.leer_archivo(csv_bytes(cab, fila(), cod="latin-1"))
    assert filas[0][1]["dividendo"] == "123456"


def test_ignora_lineas_en_blanco_y_columnas_desconocidas():
    modo, filas = carga.leer_archivo(csv_bytes(cabecera(extra=";Comentario"), fila() + ";hola", "", ";;;"))
    assert len(filas) == 1


def test_archivo_vacio_o_binario_se_rechaza():
    with pytest.raises(carga.ErrorArchivo):
        carga.leer_archivo(b"")
    with pytest.raises(carga.ErrorArchivo):
        carga.leer_archivo(b"PK\x03\x04\x00\x00")


def test_solo_cabecera_sin_filas_se_rechaza():
    with pytest.raises(carga.ErrorArchivo, match="no tiene filas"):
        carga.leer_archivo(csv_bytes(cabecera()))


def test_columnas_obligatorias_faltantes():
    with pytest.raises(carga.ErrorArchivo, match="obligatorias"):
        carga.leer_archivo(csv_bytes("Ejercicio;Mercado;Factor 8", "2025;ACN;0.5"))


def test_faltan_columnas_de_factores():
    cab = cabecera().rsplit(";", 1)[0]          # sin Factor 37
    with pytest.raises(carga.ErrorArchivo, match="Factor 37"):
        carga.leer_archivo(csv_bytes(cab, fila()))


def test_factores_y_montos_a_la_vez_se_rechaza():
    cab = cabecera() + ";" + ";".join(f"Monto {n}" for n in NUMEROS)
    with pytest.raises(carga.ErrorArchivo, match="a la vez"):
        carga.leer_archivo(csv_bytes(cab, fila()))


def test_columna_repetida_se_rechaza():
    with pytest.raises(carga.ErrorArchivo, match="repetida"):
        carga.leer_archivo(csv_bytes(cabecera() + ";Instrumento", fila()))


def test_limite_de_filas_borde():
    lineas = [cabecera()] + [fila(sec=str(20000 + i)) for i in range(carga.MAX_FILAS)]
    assert len(carga.leer_archivo(csv_bytes(*lineas))[1]) == carga.MAX_FILAS       # justo en el límite
    with pytest.raises(carga.ErrorArchivo, match="máximo"):
        carga.leer_archivo(csv_bytes(*(lineas + [fila(sec="99999")])))             # una más


def test_limite_de_tamano():
    with pytest.raises(carga.ErrorArchivo, match="tamaño"):
        carga.leer_archivo(b"a" * (carga.MAX_BYTES + 1))


@pytest.mark.parametrize("texto,esperada", [
    ("2025-05-10", datetime.date(2025, 5, 10)),
    ("10-05-2025", datetime.date(2025, 5, 10)),
    ("10/05/2025", datetime.date(2025, 5, 10)),
])
def test_formatos_de_fecha(texto, esperada):
    assert carga.parsear_fecha(texto) == esperada


@pytest.mark.parametrize("texto", ["", "2025-13-45", "mañana", "10.05.2025"])
def test_fecha_invalida(texto):
    with pytest.raises(ValueError):
        carga.parsear_fecha(texto)


def test_a_formulario_convierte_mercado_y_fecha():
    _, filas = carga.leer_archivo(csv_bytes(cabecera(), fila(mercado="acn")))
    form, previos, _ = carga.a_formulario(filas[0][1], "factores")
    assert form["mercado"] == "Acciones" and form["fecha_pago"] == "2025-05-10" and previos == []
    assert form["factor_8"] == "0.6" and form["modo"] == "factores"


def test_a_formulario_mercado_desconocido_y_fecha_mala():
    _, filas = carga.leer_archivo(csv_bytes(cabecera(), fila(mercado="XYZ", fecha="ayer")))
    form, previos, suprimir = carga.a_formulario(filas[0][1], "factores")
    assert len(previos) == 2 and "XYZ" in previos[0]
    assert carga.MSG_MERCADO_GENERICO in suprimir and carga.MSG_FECHA_GENERICA in suprimir


def test_tipo_sociedad_solo_a_o_c():
    _, filas = carga.leer_archivo(csv_bytes(cabecera(), fila(tipo_soc="Z")))
    _, previos, _ = carga.a_formulario(filas[0][1], "factores")
    assert any("tipo de sociedad" in p for p in previos)


def test_plantilla_descargable_es_legible_por_el_propio_lector():
    for modo in ("factores", "montos"):
        m, filas = carga.leer_archivo(carga.plantilla_csv(modo).encode("utf-8"))
        assert m == modo and len(filas) == 1
