import base64
import json
import os
from datetime import date, datetime, timedelta
from functools import wraps

from django.conf import settings
from django.contrib import messages
from django.core.exceptions import PermissionDenied
from django.db import IntegrityError, transaction
from django.db.models import Max
from django.http import Http404, HttpResponse, HttpResponseBadRequest, JsonResponse
from django.middleware.csrf import rotate_token
from django.shortcuts import redirect, render
from django.views.decorators.http import require_GET, require_http_methods, require_POST

from .carga import ErrorArchivo, MAX_BYTES, MAX_FILAS, a_formulario, leer_archivo, plantilla_csv
from .factores import ETIQUETAS, NUMEROS, calcular_factores, validar_factores
from .models import Calificacion, LogAuditoria, Usuario

MAX_INTENTOS = 5
MINUTOS_BLOQUEO = 10

MERCADOS = ["Acciones", "CFI", "Fondos mutuos"]
FECHA_MINIMA, FECHA_MAXIMA = date(1990, 1, 1), date(2100, 12, 31)   # mismo rango que el ejercicio
ORIGENES = ["manual", "archivo", "sistema"]


# ---------- Seguridad: CSRF, login, roles ----------
def fallo_csrf(request, reason=""):
    return HttpResponseBadRequest("Solicitud rechazada (token CSRF inválido).")


def login_requerido(f):
    @wraps(f)
    def envoltura(request, *args, **kwargs):
        if "usuario_id" not in request.session:
            return redirect("login")
        return f(request, *args, **kwargs)
    return envoltura


def solo_admin(f):
    @wraps(f)
    def envoltura(request, *args, **kwargs):
        if request.session.get("rol") != "administrador":
            raise PermissionDenied
        return f(request, *args, **kwargs)
    return envoltura


def registrar_log(request, accion, detalle):
    """Registra el evento en la tabla relacional y en la bitácora de documentos JSON (JSON Lines)."""
    detalle = (detalle or "")[:300]
    ip = request.META.get("REMOTE_ADDR")
    usuario_id = request.session.get("usuario_id")
    nombre = request.session.get("nombre")
    LogAuditoria.objects.create(usuario_id=usuario_id, usuario_nombre=nombre,
                                accion=accion, detalle=detalle, ip=ip)
    evento = {"fecha": datetime.now().isoformat(timespec="seconds"),
              "usuario_id": usuario_id, "usuario": nombre,
              "accion": accion, "detalle": detalle, "ip": ip}
    try:
        os.makedirs(settings.LOG_DIR, exist_ok=True)
        with open(os.path.join(settings.LOG_DIR, "auditoria.jsonl"), "a", encoding="utf-8") as f:
            f.write(json.dumps(evento, ensure_ascii=False) + "\n")
    except OSError:
        pass   # un fallo del archivo no debe botar la operación del usuario


def obtener_calificacion(request, id):
    c = Calificacion.objects.filter(pk=id).first()
    if c is None:
        raise Http404
    if request.session.get("rol") != "administrador" and c.usuario_id != request.session["usuario_id"]:
        raise PermissionDenied   # un corredor no puede tocar calificaciones de otro
    return c


# ---------- Login ----------
def inicio(request):
    return redirect("mantenedor" if "usuario_id" in request.session else "login")


@require_http_methods(["GET", "POST"])
def login(request):
    if request.method == "POST":
        correo = request.POST.get("correo", "").strip().lower()
        clave = request.POST.get("clave", "")
        usuario = Usuario.objects.filter(correo=correo).first()
        ahora = datetime.now()

        if usuario and usuario.bloqueado_hasta and usuario.bloqueado_hasta > ahora:
            registrar_log(request, "LOGIN_BLOQUEADO", f"Intento sobre cuenta bloqueada: {correo[:100]}")
            messages.error(request, "Demasiados intentos fallidos. Intente nuevamente en unos minutos.")
        elif usuario and usuario.check_password(clave):
            usuario.intentos_fallidos = 0
            usuario.bloqueado_hasta = None
            usuario.save()
            request.session.flush()
            rotate_token(request)
            request.session["usuario_id"] = usuario.id
            request.session["nombre"] = usuario.nombre
            request.session["rol"] = usuario.rol
            registrar_log(request, "LOGIN", f"Inicio de sesión de {usuario.correo}")
            return redirect("mantenedor")
        else:
            if usuario:
                usuario.intentos_fallidos = (usuario.intentos_fallidos or 0) + 1
                if usuario.intentos_fallidos >= MAX_INTENTOS:
                    usuario.bloqueado_hasta = ahora + timedelta(minutes=MINUTOS_BLOQUEO)
                    usuario.intentos_fallidos = 0
                    usuario.save()
                    registrar_log(request, "BLOQUEO_CUENTA", f"Cuenta bloqueada por intentos fallidos: {correo[:100]}")
                else:
                    usuario.save()
            registrar_log(request, "LOGIN_FALLIDO", f"Credenciales incorrectas para: {correo[:100]}")
            messages.error(request, "Correo o contraseña incorrectos")
    return render(request, "login.html")


@require_GET
def logout(request):
    request.session.flush()
    return redirect("login")


# ---------- Mantenedor (grilla + filtros) ----------
@login_requerido
def mantenedor(request):
    mercado = request.GET.get("mercado", "")
    origen = request.GET.get("origen", "")
    ejercicio = request.GET.get("ejercicio", "").strip()

    q = Calificacion.objects.all()
    if request.session["rol"] != "administrador":
        q = q.filter(usuario_id=request.session["usuario_id"])   # calificaciones locales de cada corredor
    if mercado in MERCADOS:
        q = q.filter(mercado=mercado)
    if origen in ORIGENES:
        q = q.filter(origen=origen)
    if ejercicio.isdigit():
        q = q.filter(ejercicio=int(ejercicio))
    filas = list(q.order_by("-fecha_pago", "-id")[:300])
    for c in filas:     # datos para el detalle de factores de cada fila (solo los que no son cero)
        valores = {n: getattr(c, f"factor_{n}") for n in NUMEROS}
        c.detalle_factores = [{"n": n, "etiqueta": ETIQUETAS[n], "valor": f"{v:.8f}"} for n, v in valores.items() if v]
        c.suma_8_19 = sum(valores[n] for n in range(8, 20))

    return render(request, "mantenedor.html", {
        "filas": filas,
        "columnas": [{"n": n, "etiqueta": ETIQUETAS[n]} for n in NUMEROS],
        "colspan": 11 + len(NUMEROS),
        "mercados": MERCADOS, "origenes": ORIGENES,
        "filtro": {"mercado": mercado, "origen": origen, "ejercicio": ejercicio},
    })


# ---------- Ingreso / modificación ----------
def a_numero(texto, nombre):
    texto = (texto or "").strip().replace(",", ".")
    if texto == "":
        return 0.0
    try:
        return float(texto)
    except ValueError:
        raise ValueError(f"'{nombre}' debe ser un número.")


def procesar_formulario(form):
    """Valida el formulario. Devuelve (datos, errores)."""
    errores = []
    datos = {}

    datos["mercado"] = form.get("mercado", "")
    if datos["mercado"] not in MERCADOS:
        errores.append("Seleccione un mercado válido.")
    datos["instrumento"] = form.get("instrumento", "").strip()
    if not datos["instrumento"]:
        errores.append("El instrumento es obligatorio.")
    elif len(datos["instrumento"]) > 60:
        errores.append("El instrumento no puede superar 60 caracteres.")
    datos["descripcion"] = form.get("descripcion", "").strip()[:200]

    try:
        datos["ejercicio"] = int(form.get("ejercicio", ""))
        if not 1990 <= datos["ejercicio"] <= 2100:
            errores.append("El ejercicio (año comercial) no es válido.")
    except ValueError:
        errores.append("El ejercicio (año comercial) debe ser un número.")
    try:
        datos["secuencia_evento"] = int(form.get("secuencia_evento", ""))
        if datos["secuencia_evento"] <= 10000:
            errores.append("La secuencia de evento debe ser superior a 10.000.")
    except ValueError:
        errores.append("La secuencia de evento debe ser un número.")
    try:
        datos["fecha_pago"] = date.fromisoformat(form.get("fecha_pago", ""))
    except ValueError:
        errores.append("La fecha de pago es obligatoria.")
    else:
        # Una fecha válida en el calendario no basta: debe ser razonable y pertenecer al ejercicio
        # (año comercial) informado; así no se aceptan años como 0099 o 1009 ni fechas de otro período.
        if not FECHA_MINIMA <= datos["fecha_pago"] <= FECHA_MAXIMA:
            errores.append("La fecha de pago debe estar entre 1990 y 2100.")
        elif "ejercicio" in datos and datos["fecha_pago"].year != datos["ejercicio"]:
            errores.append(f"La fecha de pago ({datos['fecha_pago'].year}) debe pertenecer al "
                           f"ejercicio {datos['ejercicio']}.")

    for campo, nombre in (("dividendo", "Dividendo"), ("valor_historico", "Valor histórico"),
                          ("factor_actualizacion", "Factor de actualización")):
        try:
            datos[campo] = a_numero(form.get(campo), nombre)
        except ValueError as e:
            errores.append(str(e))
    datos["isfut"] = form.get("isfut") == "on"

    # montos y factores
    modo = form.get("modo", "montos")
    montos, factores = {}, {}
    for n in NUMEROS:
        try:
            montos[n] = a_numero(form.get(f"monto_{n}"), f"Monto {n}")
            if montos[n] < 0:
                errores.append(f"El monto {n} no puede ser negativo.")
        except ValueError as e:
            errores.append(str(e))
        try:
            factores[n] = a_numero(form.get(f"factor_{n}"), f"Factor {n}")
        except ValueError as e:
            errores.append(str(e))

    if not errores:
        if modo == "montos":
            if sum(montos[n] for n in range(8, 20)) <= 0:
                errores.append("Ingrese al menos un monto entre las columnas 8 y 19.")
            else:
                factores = calcular_factores(montos)
        errores += validar_factores(factores)

    datos["montos"], datos["factores"] = montos, factores
    return datos, errores


def existe_duplicado(usuario_id, datos, excluir_id=None):
    q = Calificacion.objects.filter(usuario_id=usuario_id, mercado=datos["mercado"],
                                    instrumento=datos["instrumento"], ejercicio=datos["ejercicio"],
                                    secuencia_evento=datos["secuencia_evento"])
    if excluir_id:
        q = q.exclude(pk=excluir_id)
    return q.exists()


MSG_DUPLICADO = "Ya existe una calificación con el mismo mercado, instrumento, ejercicio y secuencia de evento."


def aplicar_datos(c, datos):
    for campo in ("mercado", "instrumento", "descripcion", "ejercicio", "secuencia_evento",
                  "fecha_pago", "dividendo", "valor_historico", "factor_actualizacion", "isfut"):
        setattr(c, campo, datos[campo])
    for n in NUMEROS:
        setattr(c, f"monto_{n}", datos["montos"][n])
        setattr(c, f"factor_{n}", datos["factores"][n])
    c.fecha_modificacion = datetime.now()


def valores_desde_calificacion(c):
    v = {"mercado": c.mercado, "instrumento": c.instrumento, "ejercicio": c.ejercicio,
         "secuencia_evento": c.secuencia_evento, "dividendo": c.dividendo,
         "fecha_pago": c.fecha_pago.isoformat(), "valor_historico": c.valor_historico,
         "descripcion": c.descripcion or "", "isfut": "on" if c.isfut else "",
         "factor_actualizacion": c.factor_actualizacion, "modo": "montos"}
    for n in NUMEROS:
        v[f"monto_{n}"] = getattr(c, f"monto_{n}")
        v[f"factor_{n}"] = getattr(c, f"factor_{n}")
    return v


def render_formulario(request, titulo, valores):
    v = dict(valores)
    for k in ("dividendo", "valor_historico", "factor_actualizacion"):
        v.setdefault(k, 0)
    v.setdefault("modo", "montos")
    items = [{"n": n, "etiqueta": ETIQUETAS[n],
              "monto": v.get(f"monto_{n}", 0), "factor": v.get(f"factor_{n}", 0)} for n in NUMEROS]
    return render(request, "formulario.html", {"titulo": titulo, "valores": v, "items": items,
                                               "numeros": NUMEROS, "mercados": MERCADOS})


@login_requerido
@require_http_methods(["GET", "POST"])
def nueva_calificacion(request):
    titulo = "Ingresar calificación"
    uid = request.session["usuario_id"]
    if request.method == "POST":
        datos, errores = procesar_formulario(request.POST)
        if not errores and existe_duplicado(uid, datos):
            errores.append(MSG_DUPLICADO)
        if not errores:
            c = Calificacion(usuario_id=uid, origen="manual")
            aplicar_datos(c, datos)
            try:
                with transaction.atomic():
                    c.save()
            except IntegrityError:
                messages.error(request, MSG_DUPLICADO)
                return render_formulario(request, titulo, request.POST.dict())
            registrar_log(request, "INGRESO", f"Calificación {c.id} ({c.instrumento}, {c.ejercicio}) ingresada")
            messages.success(request, "Calificación ingresada correctamente.")
            return redirect("mantenedor")
        for e in errores:
            messages.error(request, e)
        valores = request.POST.dict()
    else:
        sig = (Calificacion.objects.aggregate(m=Max("secuencia_evento"))["m"] or 10000) + 1
        valores = {"mercado": request.GET.get("mercado", "Acciones"), "ejercicio": date.today().year,
                   "secuencia_evento": sig, "dividendo": 0, "factor_actualizacion": 0,
                   "modo": "montos"}
    return render_formulario(request, titulo, valores)


@login_requerido
@require_http_methods(["GET", "POST"])
def editar_calificacion(request, id):
    titulo = "Modificar calificación"
    c = obtener_calificacion(request, id)
    if request.method == "POST":
        datos, errores = procesar_formulario(request.POST)
        if not errores and existe_duplicado(c.usuario_id, datos, excluir_id=c.id):
            errores.append(MSG_DUPLICADO)
        if not errores:
            aplicar_datos(c, datos)
            c.save()
            registrar_log(request, "MODIFICACION", f"Calificación {c.id} ({c.instrumento}, {c.ejercicio}) modificada")
            messages.success(request, "Calificación modificada correctamente.")
            return redirect("mantenedor")
        for e in errores:
            messages.error(request, e)
        valores = request.POST.dict()
    else:
        valores = valores_desde_calificacion(c)
    return render_formulario(request, titulo, valores)


@require_POST
@login_requerido
def eliminar_calificacion(request, id):
    c = obtener_calificacion(request, id)
    detalle = f"Calificación {c.id} ({c.instrumento}, {c.ejercicio}) eliminada"
    c.delete()
    registrar_log(request, "ELIMINACION", detalle)
    messages.success(request, "Calificación eliminada.")
    return redirect("mantenedor")


@require_POST
@login_requerido
def api_calcular(request):
    """Botón 'Calcular': convierte montos en factores usando la misma regla del servidor."""
    try:
        datos = json.loads(request.body or b"{}")
    except ValueError:
        datos = {}
    if not isinstance(datos, dict):
        datos = {}
    montos = {}
    for n in NUMEROS:
        try:
            montos[n] = a_numero(str(datos.get(str(n), "")), f"Monto {n}")
        except ValueError as e:
            return JsonResponse({"error": str(e)}, status=400)
    if sum(montos[n] for n in range(8, 20)) <= 0:
        return JsonResponse({"error": "Ingrese al menos un monto entre las columnas 8 y 19."}, status=400)
    factores = calcular_factores(montos)
    return JsonResponse({"factores": {str(n): v for n, v in factores.items()},
                         "errores": validar_factores(factores)})


# ---------- Carga masiva (CSV) ----------
def evaluar_carga(usuario_id, filas, modo):
    """Valida cada fila con las mismas reglas del ingreso manual y decide si es nueva o actualiza.

    La llave de actualización es la misma restricción única de la tabla: usuario + mercado +
    instrumento + ejercicio + secuencia de evento. Cada corredor solo toca sus propias filas."""
    resultado, vistas = [], {}
    for linea, registro in filas:
        form, previos, suprimir = a_formulario(registro, modo)
        datos, errores = procesar_formulario(form)
        errores = previos + [e for e in errores if e not in suprimir]
        accion, existente = None, None
        if not errores:
            clave = (datos["mercado"], datos["instrumento"].lower(), datos["ejercicio"], datos["secuencia_evento"])
            if clave in vistas:
                errores.append(f"Clave repetida en el archivo (misma que la línea {vistas[clave]}).")
            else:
                vistas[clave] = linea
                existente = Calificacion.objects.filter(
                    usuario_id=usuario_id, mercado=datos["mercado"], instrumento__iexact=datos["instrumento"],
                    ejercicio=datos["ejercicio"], secuencia_evento=datos["secuencia_evento"]).first()
                accion = "actualiza" if existente else "nueva"
        resultado.append({"linea": linea, "registro": registro, "errores": errores, "accion": accion,
                          "datos": None if errores else datos, "existente": existente})
    return resultado


def aplicar_carga(usuario_id, resultado):
    """Graba todo o nada. Devuelve (nuevas, actualizadas) o None si la base rechazó la operación."""
    nuevas = actualizadas = 0
    try:
        with transaction.atomic():
            for r in resultado:
                c = r["existente"] or Calificacion(usuario_id=usuario_id)
                aplicar_datos(c, r["datos"])
                c.origen = "archivo"
                c.save()
                if r["existente"]:
                    actualizadas += 1
                else:
                    nuevas += 1
    except IntegrityError:
        return None
    return nuevas, actualizadas


@login_requerido
@require_http_methods(["GET", "POST"])
def carga_masiva(request):
    contexto = {"max_filas": MAX_FILAS, "max_kb": MAX_BYTES // 1024}
    if request.method == "GET":
        return render(request, "carga.html", contexto)

    uid = request.session["usuario_id"]
    confirmando = request.POST.get("accion") == "confirmar"
    if confirmando:
        nombre = request.POST.get("nombre", "archivo.csv")
        try:
            contenido = base64.b64decode(request.POST.get("contenido", ""), validate=True)
        except ValueError:
            contenido = b""
    else:
        archivo = request.FILES.get("archivo")
        if archivo is None:
            messages.error(request, "Seleccione un archivo CSV.")
            return render(request, "carga.html", contexto)
        nombre = archivo.name
        if not nombre.lower().endswith(".csv"):
            messages.error(request, "El archivo debe tener extensión .csv.")
            return render(request, "carga.html", contexto)
        contenido = archivo.read(MAX_BYTES + 1)

    try:
        modo, filas = leer_archivo(contenido)
    except ErrorArchivo as e:
        messages.error(request, str(e))
        return render(request, "carga.html", contexto)

    resultado = evaluar_carga(uid, filas, modo)
    con_errores = [r for r in resultado if r["errores"]]

    if confirmando and not con_errores:
        cifras = aplicar_carga(uid, resultado)
        if cifras is None:
            messages.error(request, "No se pudo guardar la carga: hay claves duplicadas. No se grabó ningún dato.")
            return render(request, "carga.html", contexto)
        nuevas, actualizadas = cifras
        registrar_log(request, "CARGA_MASIVA",
                      f"Archivo {nombre[:80]} ({modo}): {nuevas} nuevas, {actualizadas} actualizadas")
        messages.success(request, f"Carga masiva completada: {nuevas} calificaciones nuevas y "
                                  f"{actualizadas} actualizadas.")
        return redirect("mantenedor")

    mostradas = sorted(resultado, key=lambda r: (not r["errores"], r["linea"]))[:200]
    contexto.update({
        "nombre": nombre[:80], "modo": modo,
        "filas": mostradas, "ocultas": len(resultado) - len(mostradas),
        "resumen": {"total": len(resultado), "con_errores": len(con_errores),
                    "nuevas": sum(1 for r in resultado if r["accion"] == "nueva"),
                    "actualizan": sum(1 for r in resultado if r["accion"] == "actualiza")},
        "puede_confirmar": not con_errores,
        "contenido_b64": base64.b64encode(contenido).decode("ascii"),
    })
    return render(request, "carga.html", contexto)


@require_GET
@login_requerido
def formato_carga(request):
    """Botón 'formato esperado': descarga un CSV de ejemplo con la cabecera correcta."""
    modo = "montos" if request.GET.get("tipo") == "montos" else "factores"
    resp = HttpResponse(plantilla_csv(modo), content_type="text/csv; charset=utf-8")
    resp["Content-Disposition"] = f'attachment; filename="formato_carga_{modo}.csv"'
    return resp


# ---------- Log de auditoría (solo administrador) ----------
@login_requerido
@solo_admin
def ver_log(request):
    registros = LogAuditoria.objects.order_by("-id")[:300]
    return render(request, "log.html", {"registros": registros})
