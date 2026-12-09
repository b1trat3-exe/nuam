import time
from collections import defaultdict, deque
from threading import Lock

from django.conf import settings
from django.http import HttpResponse

_ventanas = defaultdict(deque)      # IP -> instantes de sus últimas solicitudes
_candado = Lock()


def reiniciar_limitador():
    with _candado:
        _ventanas.clear()


class LimiteSolicitudes:
    """Mitigación básica de denegación de servicio: máximo RATE_LIMIT_MAX solicitudes por IP
    cada RATE_LIMIT_VENTANA segundos (HTTP 429 al excederlo). El conteo es por proceso; en
    producción se complementa con el Security Group de AWS. RATE_LIMIT_MAX=0 lo desactiva."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        maximo = getattr(settings, "RATE_LIMIT_MAX", 0)
        if maximo > 0:
            ventana = getattr(settings, "RATE_LIMIT_VENTANA", 60)
            ip = request.META.get("REMOTE_ADDR", "?")
            ahora = time.monotonic()
            with _candado:
                cola = _ventanas[ip]
                while cola and ahora - cola[0] > ventana:
                    cola.popleft()
                excedido = len(cola) >= maximo
                if not excedido:
                    cola.append(ahora)
                if len(_ventanas) > 5000:       # evita que el diccionario crezca sin límite
                    for k in [k for k, q in _ventanas.items() if not q or ahora - q[-1] > ventana]:
                        del _ventanas[k]
            if excedido:
                resp = HttpResponse("Demasiadas solicitudes. Intente nuevamente en unos segundos.",
                                    status=429, content_type="text/plain; charset=utf-8")
                resp["Retry-After"] = str(ventana)
                return resp
        return self.get_response(request)


class CabecerasSeguridad:
    """Mismas cabeceras de seguridad que after_request en la versión Flask."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        resp = self.get_response(request)
        resp["X-Content-Type-Options"] = "nosniff"
        resp["X-Frame-Options"] = "DENY"
        resp["Referrer-Policy"] = "same-origin"
        resp["Content-Security-Policy"] = (
            "default-src 'self'; style-src 'self' 'unsafe-inline'; "
            "script-src 'self' 'unsafe-inline'; frame-ancestors 'none'")
        return resp
