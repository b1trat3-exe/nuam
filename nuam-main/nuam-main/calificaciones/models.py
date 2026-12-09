from datetime import datetime

from django.contrib.auth.hashers import check_password as verificar_hash
from django.contrib.auth.hashers import make_password
from django.db import models

from .factores import NUMEROS


class Usuario(models.Model):
    nombre = models.CharField(max_length=100)
    correo = models.CharField(max_length=120, unique=True)
    password_hash = models.CharField(max_length=255)
    rol = models.CharField(max_length=20, default="corredor")        # corredor / administrador
    intentos_fallidos = models.IntegerField(default=0)
    bloqueado_hasta = models.DateTimeField(null=True, blank=True)

    class Meta:
        db_table = "usuarios"

    def set_password(self, clave):
        self.password_hash = make_password(clave)

    def check_password(self, clave):
        return verificar_hash(clave, self.password_hash)


class Calificacion(models.Model):
    mercado = models.CharField(max_length=30)                        # Acciones, CFI, Fondos mutuos
    instrumento = models.CharField(max_length=60)
    ejercicio = models.IntegerField()                                # año comercial
    secuencia_evento = models.IntegerField()
    dividendo = models.FloatField(default=0)
    fecha_pago = models.DateField()
    valor_historico = models.FloatField(default=0)
    descripcion = models.CharField(max_length=200, null=True, blank=True)
    isfut = models.BooleanField(default=False)
    factor_actualizacion = models.FloatField(default=0)
    origen = models.CharField(max_length=20, default="manual")       # manual / archivo / sistema
    fecha_modificacion = models.DateTimeField(default=datetime.now)
    usuario = models.ForeignKey(Usuario, on_delete=models.PROTECT, related_name="calificaciones")

    # Montos y factores 8 al 37: monto_8..monto_37 y factor_8..factor_37
    for _n in NUMEROS:
        locals()[f"monto_{_n}"] = models.FloatField(default=0)
        locals()[f"factor_{_n}"] = models.FloatField(default=0)
    del _n

    class Meta:
        db_table = "calificaciones"
        constraints = [
            models.UniqueConstraint(
                fields=["usuario", "mercado", "instrumento", "ejercicio", "secuencia_evento"],
                name="uq_calificacion"),
        ]
        indexes = [models.Index(fields=["ejercicio", "mercado", "origen"], name="ix_calif_filtros")]

    def factores_formateados(self):
        """Factores 8..37 como texto para la grilla (8 decimales, o '0' si es cero)."""
        return [f"{v:.8f}" if v else "0" for v in (getattr(self, f"factor_{n}") for n in NUMEROS)]


class LogAuditoria(models.Model):
    fecha = models.DateTimeField(default=datetime.now)
    usuario = models.ForeignKey(Usuario, on_delete=models.SET_NULL, null=True, blank=True)
    usuario_nombre = models.CharField(max_length=100, null=True, blank=True)
    accion = models.CharField(max_length=30)       # INGRESO / MODIFICACION / ELIMINACION / LOGIN ...
    detalle = models.CharField(max_length=300, null=True, blank=True)
    ip = models.CharField(max_length=45, null=True, blank=True)

    class Meta:
        db_table = "log_auditoria"
