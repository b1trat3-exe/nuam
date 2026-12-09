import re

import pytest
from django.test import Client


@pytest.fixture(autouse=True)
def bitacora_temporal(settings, tmp_path):
    """La bitácora JSON de las pruebas nunca toca los datos reales."""
    settings.LOG_DIR = str(tmp_path / "datos")


@pytest.fixture(autouse=True)
def sin_limite_de_solicitudes(settings):
    """Las pruebas hacen muchas solicitudes seguidas desde la misma IP: el límite se desactiva
    (y se reinicia el contador). La prueba del límite lo vuelve a activar a propósito."""
    from calificaciones import middleware
    middleware.reiniciar_limitador()
    settings.RATE_LIMIT_MAX = 0


def nuevo_cliente():
    return Client(enforce_csrf_checks=True)


def token(cliente, url="/login"):
    html = cliente.get(url).content.decode()
    return re.search(r'name="csrfmiddlewaretoken" value="([^"]+)"', html).group(1)


def iniciar_sesion(correo="admin@nuam.cl", clave="Admin1234"):
    c = nuevo_cliente()
    r = c.post("/login", data={"csrfmiddlewaretoken": token(c), "correo": correo, "clave": clave})
    return c, r


@pytest.fixture()
def admin(db):
    return iniciar_sesion()[0]


@pytest.fixture()
def corredor(db):
    return iniciar_sesion("corredor1@nuam.cl", "Corredor1234")[0]


def datos_calificacion(**extra):
    d = {"mercado": "Acciones", "instrumento": "CHILE", "ejercicio": "2025",
         "secuencia_evento": "10050", "fecha_pago": "2025-05-10", "dividendo": "0",
         "valor_historico": "0", "factor_actualizacion": "0", "descripcion": "Prueba",
         "modo": "montos"}
    montos = {8: "192770580", 9: "64161878", 11: "111812860"}
    for n in range(8, 38):
        d[f"monto_{n}"] = montos.get(n, "0")
        d[f"factor_{n}"] = "0"
    d.update(extra)
    return d
