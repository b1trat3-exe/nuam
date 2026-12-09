from django.apps import AppConfig
from django.db.models.signals import post_migrate


def crear_usuarios_iniciales(sender, **kwargs):
    """Equivalente a inicializar_bd() de Flask: crea los usuarios por defecto tras migrar."""
    from .models import Usuario

    for nombre, correo, clave, rol in (
        ("Administrador", "admin@nuam.cl", "Admin1234", "administrador"),
        ("Corredor Uno", "corredor1@nuam.cl", "Corredor1234", "corredor"),
    ):
        if not Usuario.objects.filter(correo=correo).exists():
            u = Usuario(nombre=nombre, correo=correo, rol=rol)
            u.set_password(clave)
            u.save()


class CalificacionesConfig(AppConfig):
    name = "calificaciones"
    default_auto_field = "django.db.models.AutoField"

    def ready(self):
        post_migrate.connect(crear_usuarios_iniciales, sender=self)
