import os
import sys
from pathlib import Path
from urllib.parse import unquote, urlparse

from django.core.exceptions import ImproperlyConfigured

BASE_DIR = Path(__file__).resolve().parent.parent

DEBUG = os.environ.get("DEBUG") == "1"

# La clave firma las cookies de sesión (que llevan el rol): sin una clave secreta propia
# cualquiera podría fabricarse una sesión de administrador. Solo se permite una clave de
# desarrollo con DEBUG=1 o al ejecutar las pruebas; en el servidor es obligatoria.
SECRET_KEY = os.environ.get("SECRET_KEY")
if not SECRET_KEY:
    if DEBUG or "pytest" in sys.modules:
        SECRET_KEY = "clave-solo-para-desarrollo-y-pruebas"
    else:
        raise ImproperlyConfigured(
            "Defina la variable de entorno SECRET_KEY (una cadena larga y aleatoria). "
            "Para desarrollo local puede usar DEBUG=1.")
ALLOWED_HOSTS = [h.strip() for h in os.environ.get("ALLOWED_HOSTS", "localhost,127.0.0.1").split(",") if h.strip()]

INSTALLED_APPS = [
    "django.contrib.messages",
    "calificaciones",
]

MIDDLEWARE = [
    "calificaciones.middleware.LimiteSolicitudes",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "calificaciones.middleware.CabecerasSeguridad",
]

ROOT_URLCONF = "config.urls"
WSGI_APPLICATION = "config.wsgi.application"

TEMPLATES = [{
    "BACKEND": "django.template.backends.django.DjangoTemplates",
    "DIRS": [BASE_DIR / "templates"],
    "APP_DIRS": False,
    "OPTIONS": {"context_processors": [
        "django.template.context_processors.request",
        "django.contrib.messages.context_processors.messages",
    ]},
}]


# ---------- Base de datos (misma variable DATABASE_URL que la versión Flask) ----------
def configurar_bd(url):
    if url.startswith("sqlite"):
        ruta = url.split("///", 1)[1] if "///" in url else "nuam.db"
        if ruta != ":memory:" and not os.path.isabs(ruta):
            ruta = str(BASE_DIR / ruta)
        return {"ENGINE": "django.db.backends.sqlite3", "NAME": ruta}
    p = urlparse(url)   # mysql://..., mysql+pymysql://..., mariadb://...
    return {
        "ENGINE": "django.db.backends.mysql",
        "NAME": p.path.lstrip("/"),
        "USER": unquote(p.username or ""),
        "PASSWORD": unquote(p.password or ""),
        "HOST": p.hostname or "localhost",
        "PORT": str(p.port or 3306),
        "OPTIONS": {"charset": "utf8mb4"},
    }


DATABASES = {"default": configurar_bd(os.environ.get("DATABASE_URL", "sqlite:///nuam.db"))}
DEFAULT_AUTO_FIELD = "django.db.models.AutoField"

# ---------- Sesión y CSRF (equivalente a la cookie firmada de Flask) ----------
SESSION_ENGINE = "django.contrib.sessions.backends.signed_cookies"
SESSION_COOKIE_HTTPONLY = True
SESSION_COOKIE_SAMESITE = "Lax"
SESSION_COOKIE_SECURE = os.environ.get("COOKIE_SECURE") == "1"      # activar al usar HTTPS
CSRF_COOKIE_SECURE = SESSION_COOKIE_SECURE
CSRF_COOKIE_SAMESITE = "Lax"
CSRF_FAILURE_VIEW = "calificaciones.views.fallo_csrf"               # responde 400, como antes
SESSION_COOKIE_AGE = 30 * 60                                        # expira por inactividad (30 min)
SESSION_SAVE_EVERY_REQUEST = True

# ---------- Regional ----------
# en-us para que los decimales se muestren con punto (0.52277431), igual que antes.
LANGUAGE_CODE = "en-us"
TIME_ZONE = "America/Santiago"
USE_TZ = False          # fechas "naive" con hora local, como datetime.now() en Flask
USE_I18N = False
USE_THOUSAND_SEPARATOR = False

LOG_DIR = os.environ.get("LOG_DIR", str(BASE_DIR / "datos"))

# ---------- Límite de solicitudes por IP (mitigación de denegación de servicio) ----------
RATE_LIMIT_MAX = int(os.environ.get("RATE_LIMIT_MAX", "300"))       # 0 = desactivado
RATE_LIMIT_VENTANA = int(os.environ.get("RATE_LIMIT_VENTANA", "60"))  # segundos
