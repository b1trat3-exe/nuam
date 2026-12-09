"""Pruebas de borde y de límite de solicitudes (complementan las unitarias e integrales)."""
import pytest
from django.test import Client

from calificaciones.factores import calcular_factores, validar_factores
from calificaciones.models import Calificacion
from conftest import datos_calificacion, token


def nueva(cli, **extra):
    t = token(cli, "/calificaciones/nueva")
    return cli.post("/calificaciones/nueva", data=datos_calificacion(csrfmiddlewaretoken=t, **extra))


# ---------- Unitarias ----------
def test_validacion_suma_8_a_19_mayor_que_uno():
    errores = validar_factores({8: 0.6, 17: 0.3, 18: 0.2})        # 8..16 = 0.6 pero 8..19 = 1.1
    assert any("8 al 19" in e for e in errores)


def test_un_solo_monto_da_factor_uno():
    f = calcular_factores({8: 5})
    assert f[8] == 1.0 and f[9] == 0.0


def test_suma_exacta_uno_es_valida():
    assert validar_factores({8: 0.5, 9: 0.5}) == []


# ---------- Bordes del formulario ----------
@pytest.mark.django_db
@pytest.mark.parametrize("secuencia,acepta", [("9999", False), ("10000", False), ("10001", True)])
def test_borde_secuencia_de_evento(admin, secuencia, acepta):
    assert (nueva(admin, secuencia_evento=secuencia).status_code == 302) is acepta


@pytest.mark.django_db
@pytest.mark.parametrize("ejercicio,acepta", [("1989", False), ("1990", True), ("2100", True), ("2101", False)])
def test_borde_ejercicio(admin, ejercicio, acepta):
    assert (nueva(admin, ejercicio=ejercicio, fecha_pago=f"{ejercicio}-05-10").status_code == 302) is acepta


@pytest.mark.django_db
@pytest.mark.parametrize("largo,acepta", [(60, True), (61, False)])
def test_borde_largo_del_instrumento(admin, largo, acepta):
    assert (nueva(admin, instrumento="A" * largo).status_code == 302) is acepta


@pytest.mark.django_db
def test_borde_factores_que_suman_exactamente_uno(admin):
    assert nueva(admin, modo="factores", factor_8="0.5", factor_9="0.5").status_code == 302


@pytest.mark.django_db
def test_borde_factores_apenas_sobre_uno(admin):
    r = nueva(admin, modo="factores", factor_8="0.5", factor_9="0.500001")
    assert r.status_code == 200 and "superar 1" in r.content.decode()
    assert Calificacion.objects.count() == 0


@pytest.mark.django_db
def test_borde_un_factor_igual_a_uno_se_acepta_y_mayor_se_rechaza(admin):
    assert nueva(admin, modo="factores", factor_8="1").status_code == 302
    r = nueva(admin, modo="factores", secuencia_evento="10060", factor_8="1.1")
    assert r.status_code == 200 and "entre 0 y 1" in r.content.decode()


@pytest.mark.django_db
def test_borde_monto_negativo(admin):
    r = nueva(admin, monto_8="-5")
    assert r.status_code == 200 and "negativo" in r.content.decode()


@pytest.mark.django_db
def test_borde_todos_los_montos_en_cero(admin):
    r = nueva(admin, monto_8="0", monto_9="0", monto_11="0")
    assert r.status_code == 200 and "al menos un monto" in r.content.decode()


@pytest.mark.django_db
def test_borde_texto_donde_se_espera_un_numero(admin):
    r = nueva(admin, dividendo="abc")
    assert r.status_code == 200 and "debe ser un número" in r.content.decode()


# ---------- Límite de solicitudes (mitigación de denegación de servicio) ----------
@pytest.mark.django_db
def test_limite_de_solicitudes_responde_429(settings):
    settings.RATE_LIMIT_MAX = 5
    cli = Client()
    codigos = [cli.get("/login").status_code for _ in range(8)]
    assert codigos == [200] * 5 + [429] * 3
    assert cli.get("/login")["Retry-After"] == str(settings.RATE_LIMIT_VENTANA)


@pytest.mark.django_db
def test_el_limite_es_por_ip(settings):
    settings.RATE_LIMIT_MAX = 3
    atacante, otro = Client(REMOTE_ADDR="10.0.0.9"), Client(REMOTE_ADDR="10.0.0.10")
    assert [atacante.get("/login").status_code for _ in range(4)] == [200, 200, 200, 429]
    assert otro.get("/login").status_code == 200


# ---------- Fecha de pago (observación del profesor en la retroalimentación de la Evaluación 2) ----------
@pytest.mark.django_db
@pytest.mark.parametrize("fecha,mensaje", [
    ("1009-05-10", "entre 1990 y 2100"),       # año absurdo
    ("0099-05-10", "entre 1990 y 2100"),
    ("2001-05-18", "ejercicio 2025"),          # fecha válida, pero de otro ejercicio
])
def test_fecha_de_pago_invalida_se_rechaza(admin, fecha, mensaje):
    r = nueva(admin, fecha_pago=fecha)
    assert r.status_code == 200 and mensaje in r.content.decode()
    assert Calificacion.objects.count() == 0


@pytest.mark.django_db
@pytest.mark.parametrize("fecha", ["2025-01-01", "2025-12-31"])
def test_fecha_de_pago_en_los_extremos_del_ejercicio_se_acepta(admin, fecha):
    assert nueva(admin, fecha_pago=fecha).status_code == 302
