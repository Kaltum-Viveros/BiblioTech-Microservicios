"""Configuración independiente del microservicio de Inventario."""

import os

from django.core.exceptions import ImproperlyConfigured


def lista_entorno(nombre: str, defecto: str) -> list[str]:
    return [valor.strip() for valor in os.getenv(nombre, defecto).split(",") if valor.strip()]


DEBUG = os.getenv("DJANGO_DEBUG", "0").lower() in {"1", "true", "yes"}
SECRET_KEY = os.getenv("INVENTARIO_DJANGO_SECRET_KEY", "")
if not SECRET_KEY:
    raise ImproperlyConfigured("Configura INVENTARIO_DJANGO_SECRET_KEY.")

ALLOWED_HOSTS = lista_entorno(
    "DJANGO_ALLOWED_HOSTS", "localhost,127.0.0.1,ms-inventario"
)
CORS_ALLOWED_ORIGINS = lista_entorno(
    "CORS_ALLOWED_ORIGINS", "http://localhost:4200"
)

INSTALLED_APPS = [
    "django.contrib.auth",  # Dependencia técnica de Django/DRF; no almacena usuarios BiblioTech.
    "django.contrib.contenttypes",
    "corsheaders",
    "rest_framework",
    "inventario",
]

MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "corsheaders.middleware.CorsMiddleware",
    "django.middleware.common.CommonMiddleware",
]

ROOT_URLCONF = "config.urls"
WSGI_APPLICATION = "config.wsgi.application"
ASGI_APPLICATION = "config.asgi.application"

DATABASES = {
    "default": {
        "ENGINE": "django.db.backends.mysql",
        "NAME": os.environ.get("INVENTARIO_DB_NAME", ""),
        "USER": os.environ.get("INVENTARIO_DB_USER", ""),
        "PASSWORD": os.environ.get("INVENTARIO_DB_PASSWORD", ""),
        "HOST": os.environ.get("INVENTARIO_DB_HOST", "db-inventario"),
        "PORT": os.environ.get("INVENTARIO_DB_PORT", "3306"),
    }
}

LANGUAGE_CODE = "en-us"
TIME_ZONE = os.environ.get("DJANGO_TIME_ZONE", "America/Mexico_City")
USE_I18N = True
USE_TZ = True
DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

# Identidad valida tokens de usuario y roles mediante REST interno.
IDENTIDAD_INTERNAL_BASE_URL = os.getenv(
    "IDENTIDAD_INTERNAL_BASE_URL", "http://ms-identidad:8000"
)
IDENTIDAD_INTERNAL_API_KEY = os.getenv("IDENTIDAD_INTERNAL_API_KEY", "")
IDENTIDAD_HTTP_TIMEOUT_SECONDS = float(
    os.getenv("IDENTIDAD_HTTP_TIMEOUT_SECONDS", "3")
)

# Catálogo resuelve libros y referencias bibliográficas mediante REST interno.
CATALOGO_INTERNAL_BASE_URL = os.getenv(
    "CATALOGO_INTERNAL_BASE_URL", "http://ms-catalogo:8000"
)
CATALOGO_INTERNAL_API_KEY = os.getenv("CATALOGO_INTERNAL_API_KEY", "")
CATALOGO_HTTP_TIMEOUT_SECONDS = float(
    os.getenv("CATALOGO_HTTP_TIMEOUT_SECONDS", "3")
)

# Circulación informa préstamos activos para calcular disponibilidad real.
CIRCULACION_INTERNAL_BASE_URL = os.getenv(
    "CIRCULACION_INTERNAL_BASE_URL", "http://ms-circulacion:8000"
)
CIRCULACION_INTERNAL_API_KEY = os.getenv("CIRCULACION_INTERNAL_API_KEY", "")
CIRCULACION_HTTP_TIMEOUT_SECONDS = float(
    os.getenv("CIRCULACION_HTTP_TIMEOUT_SECONDS", "3")
)

# Clave interna propia de Inventario para consumidores autorizados (Circulación y Catálogo).
INVENTARIO_INTERNAL_API_KEY = os.getenv("INVENTARIO_INTERNAL_API_KEY", "")

# Autenticación remota vía Identidad y permiso autenticado obligatorio por defecto.
REST_FRAMEWORK = {
    "DEFAULT_AUTHENTICATION_CLASSES": [
        "inventario.authentication.InventarioTokenAuthentication",
    ],
    "DEFAULT_PERMISSION_CLASSES": [
        "rest_framework.permissions.IsAuthenticated",
    ],
}
