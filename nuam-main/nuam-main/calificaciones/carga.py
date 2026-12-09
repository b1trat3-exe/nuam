"""Carga masiva: lectura de archivos CSV y conversión de cada fila al formato del formulario web.

Este módulo no depende de Django: solo interpreta el archivo. La validación de negocio
(secuencia > 10.000, suma de factores, etc.) la hace views.procesar_formulario, la misma
que usa el ingreso manual, para que ambas vías apliquen exactamente las mismas reglas.
"""
import csv
import io
import re
import unicodedata
from datetime import datetime

from .factores import NUMEROS

MAX_BYTES = 512 * 1024        # tamaño máximo del archivo
MAX_FILAS = 1000              # filas de datos por archivo

OBLIGATORIAS = ("ejercicio", "mercado", "instrumento", "fecha_pago", "secuencia_evento")

# Nombre de columna (normalizado) -> nombre interno. Acepta los nombres del HDU ("Factor 8",
# "Numero de dividendo", "Valor Historico") y también la forma con guion bajo.
ALIAS_COLUMNAS = {
    "ejercicio": "ejercicio",
    "mercado": "mercado",
    "instrumento": "instrumento",
    "fecha": "fecha_pago", "fecha_pago": "fecha_pago", "fecha_de_pago": "fecha_pago",
    "secuencia": "secuencia_evento", "secuencia_evento": "secuencia_evento",
    "numero_de_dividendo": "dividendo", "numero_dividendo": "dividendo", "dividendo": "dividendo",
    "tipo_sociedad": "tipo_sociedad",
    "valor_historico": "valor_historico",
    "factor_actualizacion": "factor_actualizacion", "factor_de_actualizacion": "factor_actualizacion",
    "descripcion": "descripcion",
    "isfut": "isfut",
}
for _n in NUMEROS:
    ALIAS_COLUMNAS[f"factor_{_n}"] = f"factor_{_n}"
    ALIAS_COLUMNAS[f"monto_{_n}"] = f"monto_{_n}"

# El HDU usa "ACN" como código de mercado en el archivo de carga. Los demás códigos son
# equivalencias razonables; se aceptan también los nombres completos del mantenedor.
ALIAS_MERCADO = {
    "acn": "Acciones", "acciones": "Acciones", "accion": "Acciones",
    "cfi": "CFI",
    "fm": "Fondos mutuos", "fmu": "Fondos mutuos",
    "fondos_mutuos": "Fondos mutuos", "fondo_mutuo": "Fondos mutuos",
}

VALORES_SI = {"si", "s", "1", "true", "x", "on", "yes"}
MSG_MERCADO_GENERICO = "Seleccione un mercado válido."
MSG_FECHA_GENERICA = "La fecha de pago es obligatoria."


class ErrorArchivo(Exception):
    """El archivo completo es inválido (no se puede ni leer fila por fila)."""


def normalizar(texto):
    """'Factor 8' -> 'factor_8'; 'Número de dividendo' -> 'numero_de_dividendo'."""
    s = unicodedata.normalize("NFKD", texto or "").encode("ascii", "ignore").decode()
    return re.sub(r"[^a-z0-9]+", "_", s.lower()).strip("_")


def decodificar(contenido):
    for codificacion in ("utf-8-sig", "latin-1"):
        try:
            return contenido.decode(codificacion)
        except UnicodeDecodeError:
            continue
    return contenido.decode("latin-1", errors="replace")


def detectar_delimitador(texto):
    primera = texto.splitlines()[0] if texto.splitlines() else ""
    return max((";", ",", "\t"), key=primera.count)


def _faltantes(vistos, prefijo):
    return [f"{prefijo} {n}" for n in NUMEROS if f"{prefijo.lower()}_{n}" not in vistos]


def leer_archivo(contenido):
    """Devuelve (modo, filas) con modo 'factores' o 'montos' y filas = [(linea, {campo: texto})].

    Lanza ErrorArchivo si el archivo no sirve (vacío, binario, columnas faltantes, demasiado grande)."""
    if not contenido or not contenido.strip():
        raise ErrorArchivo("El archivo está vacío.")
    if b"\x00" in contenido:
        raise ErrorArchivo("El archivo no es un CSV de texto.")
    if len(contenido) > MAX_BYTES:
        raise ErrorArchivo(f"El archivo supera el tamaño máximo de {MAX_BYTES // 1024} KB.")

    texto = decodificar(contenido)
    lector = csv.reader(io.StringIO(texto), delimiter=detectar_delimitador(texto))
    try:
        cabecera = next(lector)
    except StopIteration:
        raise ErrorArchivo("El archivo está vacío.")

    vistos = {}                      # nombre interno -> posición de la columna
    for posicion, nombre in enumerate(cabecera):
        interno = ALIAS_COLUMNAS.get(normalizar(nombre))
        if interno is None:
            continue                 # columna desconocida: se ignora
        if interno in vistos:
            raise ErrorArchivo(f"La columna '{nombre.strip()}' está repetida.")
        vistos[interno] = posicion

    faltan = [c for c in OBLIGATORIAS if c not in vistos]
    if faltan:
        raise ErrorArchivo("Faltan columnas obligatorias: " + ", ".join(faltan) + ".")

    sin_factores = _faltantes(vistos, "Factor")
    sin_montos = _faltantes(vistos, "Monto")
    if not sin_factores and not sin_montos:
        raise ErrorArchivo("El archivo no puede traer factores y montos a la vez; use solo uno de los dos.")
    if sin_factores and sin_montos:
        # Informa lo que falta del tipo que más se acerca a estar completo.
        faltan_tipo = sin_factores if len(sin_factores) <= len(sin_montos) else sin_montos
        raise ErrorArchivo("Faltan columnas: " + ", ".join(faltan_tipo[:6])
                           + ("..." if len(faltan_tipo) > 6 else "")
                           + ". El archivo debe traer Factor 8 al Factor 37 (o Monto 8 al Monto 37).")
    modo = "factores" if not sin_factores else "montos"

    filas = []
    for fila in lector:
        if not any((c or "").strip() for c in fila):
            continue                 # línea en blanco
        if len(filas) >= MAX_FILAS:
            raise ErrorArchivo(f"El archivo supera el máximo de {MAX_FILAS} filas.")
        registro = {campo: (fila[i].strip() if i < len(fila) else "") for campo, i in vistos.items()}
        filas.append((lector.line_num, registro))
    if not filas:
        raise ErrorArchivo("El archivo no tiene filas de datos.")
    return modo, filas


def parsear_fecha(texto):
    """Acepta AAAA-MM-DD, DD-MM-AAAA y DD/MM/AAAA. Devuelve date o lanza ValueError."""
    for formato in ("%Y-%m-%d", "%d-%m-%Y", "%d/%m/%Y"):
        try:
            return datetime.strptime((texto or "").strip(), formato).date()
        except ValueError:
            continue
    raise ValueError("La fecha de pago debe tener formato DD-MM-AAAA o AAAA-MM-DD.")


def a_formulario(registro, modo):
    """Fila -> (form, errores_previos, mensajes_a_suprimir).

    'form' usa las mismas claves que el formulario web, de modo que views.procesar_formulario
    pueda validarlo igual. Los errores previos son específicos de la carga (mercado desconocido,
    fecha mal escrita, tipo de sociedad) y reemplazan a los mensajes genéricos equivalentes."""
    previos, suprimir = [], set()

    texto_mercado = registro.get("mercado", "")
    mercado = ALIAS_MERCADO.get(normalizar(texto_mercado))
    if mercado is None:
        previos.append(f"Mercado '{texto_mercado[:30]}' no reconocido (use ACN/Acciones, CFI o Fondos mutuos).")
        suprimir.add(MSG_MERCADO_GENERICO)
        mercado = ""

    try:
        fecha = parsear_fecha(registro.get("fecha_pago", "")).isoformat()
    except ValueError as e:
        previos.append(str(e))
        suprimir.add(MSG_FECHA_GENERICA)
        fecha = ""

    tipo_sociedad = registro.get("tipo_sociedad", "").strip().upper()
    if tipo_sociedad and tipo_sociedad not in ("A", "C"):
        previos.append("El tipo de sociedad debe ser A (abierta) o C (cerrada).")

    form = {
        "mercado": mercado,
        "instrumento": registro.get("instrumento", ""),
        "ejercicio": registro.get("ejercicio", ""),
        "secuencia_evento": registro.get("secuencia_evento", ""),
        "fecha_pago": fecha,
        "dividendo": registro.get("dividendo", ""),
        "valor_historico": registro.get("valor_historico", ""),
        "factor_actualizacion": registro.get("factor_actualizacion", ""),
        "descripcion": registro.get("descripcion", ""),
        "isfut": "on" if normalizar(registro.get("isfut", "")) in VALORES_SI else "",
        "modo": modo,
    }
    tipo = "factor" if modo == "factores" else "monto"
    for n in NUMEROS:
        form[f"{tipo}_{n}"] = registro.get(f"{tipo}_{n}", "")
    return form, previos, suprimir


def plantilla_csv(modo="factores"):
    """Archivo de ejemplo que se descarga desde el botón 'formato esperado' (separador ';')."""
    tipo = "Factor" if modo == "factores" else "Monto"
    cabecera = ["Ejercicio", "Mercado", "Instrumento", "Fecha", "Secuencia", "Numero de dividendo",
                "Tipo sociedad", "Valor Historico"] + [f"{tipo} {n}" for n in NUMEROS]
    if modo == "factores":
        ejemplo = {8: "0.52277431", 9: "0.17400052", 11: "0.30322517"}
    else:
        ejemplo = {8: "192770580", 9: "64161878", 11: "111812860"}
    fila = ["2025", "ACN", "EJEMPLO", "10-05-2025", "10050", "123456", "A", "0"] \
        + [ejemplo.get(n, "0") for n in NUMEROS]
    return "\ufeff" + ";".join(cabecera) + "\r\n" + ";".join(fila) + "\r\n"
