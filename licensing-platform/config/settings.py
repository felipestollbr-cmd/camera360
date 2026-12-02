"""
Django settings for the Camera360 licensing platform.
"""
import os
from pathlib import Path

from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent.parent
load_dotenv(BASE_DIR / ".env")

SECRET_KEY = os.environ.get("SECRET_KEY", "django-insecure-dev-key-change-in-production")
DEBUG = os.environ.get("DEBUG", "true").lower() == "true"
ALLOWED_HOSTS = [h.strip() for h in os.environ.get("ALLOWED_HOSTS", "localhost,127.0.0.1,testserver").split(",") if h.strip()]
ON_VERCEL = bool(os.environ.get("VERCEL"))
if ON_VERCEL:
    # domínio *.vercel.app de cada deploy + o domínio próprio configurado na Vercel
    ALLOWED_HOSTS += [".vercel.app"] + [h for h in (os.environ.get("VERCEL_URL", ""),
                                                    os.environ.get("VERCEL_PROJECT_PRODUCTION_URL", "")) if h]

INSTALLED_APPS = [
    'django.contrib.admin',
    'django.contrib.auth',
    'django.contrib.contenttypes',
    'django.contrib.sessions',
    'django.contrib.messages',
    'django.contrib.staticfiles',
    'rest_framework',
    'accounts',
    'licensing',
    'storefront',
]

MIDDLEWARE = [
    'django.middleware.security.SecurityMiddleware',
    'whitenoise.middleware.WhiteNoiseMiddleware',
    'django.contrib.sessions.middleware.SessionMiddleware',
    'django.middleware.common.CommonMiddleware',
    'django.middleware.csrf.CsrfViewMiddleware',
    'django.contrib.auth.middleware.AuthenticationMiddleware',
    'django.contrib.messages.middleware.MessageMiddleware',
    'django.middleware.clickjacking.XFrameOptionsMiddleware',
]

ROOT_URLCONF = 'config.urls'

TEMPLATES = [
    {
        'BACKEND': 'django.template.backends.django.DjangoTemplates',
        'DIRS': [BASE_DIR / 'templates'],
        'APP_DIRS': True,
        'OPTIONS': {
            'context_processors': [
                'django.template.context_processors.request',
                'django.contrib.auth.context_processors.auth',
                'django.contrib.messages.context_processors.messages',
                'licensing.context_processors.branding',
                'storefront.context_processors.site_info',
            ],
        },
    },
]

WSGI_APPLICATION = 'config.wsgi.application'

AUTH_USER_MODEL = 'accounts.User'

# Banco: DATABASE_URL (ou POSTGRES_URL, como a Vercel/Neon entregam) ou as
# variáveis DATABASE_* separadas (Docker). Sem nada disso, SQLite local.
_database_url = os.environ.get("DATABASE_URL") or os.environ.get("POSTGRES_URL")
if _database_url:
    from urllib.parse import parse_qs, unquote, urlparse
    _db = urlparse(_database_url)
    DATABASES = {
        'default': {
            'ENGINE': 'django.db.backends.postgresql',
            'NAME': _db.path.lstrip("/"),
            'USER': unquote(_db.username or ""),
            'PASSWORD': unquote(_db.password or ""),
            'HOST': _db.hostname,
            'PORT': str(_db.port or 5432),
            'OPTIONS': {'sslmode': parse_qs(_db.query).get("sslmode", ["require"])[0]},
            'CONN_MAX_AGE': 0,     # serverless: não reaproveitar conexão entre execuções
        }
    }
elif os.environ.get("DATABASE_NAME"):
    DATABASES = {
        'default': {
            'ENGINE': 'django.db.backends.postgresql',
            'NAME': os.environ["DATABASE_NAME"],
            'USER': os.environ.get("DATABASE_USER", "postgres"),
            'PASSWORD': os.environ.get("DATABASE_PASSWORD", ""),
            'HOST': os.environ.get("DATABASE_HOST", "localhost"),
            'PORT': os.environ.get("DATABASE_PORT", "5432"),
        }
    }
else:
    DATABASES = {
        'default': {
            'ENGINE': 'django.db.backends.sqlite3',
            'NAME': BASE_DIR / 'db.sqlite3',
        }
    }

AUTH_PASSWORD_VALIDATORS = [
    {'NAME': 'django.contrib.auth.password_validation.UserAttributeSimilarityValidator'},
    {'NAME': 'django.contrib.auth.password_validation.MinimumLengthValidator'},
    {'NAME': 'django.contrib.auth.password_validation.CommonPasswordValidator'},
    {'NAME': 'django.contrib.auth.password_validation.NumericPasswordValidator'},
]

LANGUAGE_CODE = 'pt-br'
TIME_ZONE = 'America/Sao_Paulo'
USE_I18N = True
USE_TZ = True

STATIC_URL = 'static/'
STATIC_ROOT = BASE_DIR / 'staticfiles'
# O WhiteNoise serve os estáticos direto das pastas do projeto (sem precisar
# rodar collectstatic no build - a Vercel não tem esse passo).
STORAGES = {
    "default": {"BACKEND": "django.core.files.storage.FileSystemStorage"},
    "staticfiles": {"BACKEND": "whitenoise.storage.CompressedStaticFilesStorage"},
}
WHITENOISE_USE_FINDERS = True

MEDIA_URL = 'media/'
MEDIA_ROOT = BASE_DIR / 'media'
if ON_VERCEL:
    # disco da Vercel é só leitura: uploads (logos) vão pro /tmp e se perdem
    # entre execuções - pra guardar de verdade, usar um armazenamento externo
    MEDIA_ROOT = Path("/tmp/media")

DEFAULT_AUTO_FIELD = 'django.db.models.BigAutoField'

LOGIN_URL = 'accounts:login'
LOGIN_REDIRECT_URL = 'licensing:dashboard'
LOGOUT_REDIRECT_URL = 'site:home'

REST_FRAMEWORK = {
    'DEFAULT_AUTHENTICATION_CLASSES': [],
    'DEFAULT_PERMISSION_CLASSES': ['rest_framework.permissions.AllowAny'],
}

STRIPE_SECRET_KEY = os.environ.get("STRIPE_SECRET_KEY", "")
STRIPE_PUBLISHABLE_KEY = os.environ.get("STRIPE_PUBLISHABLE_KEY", "")
STRIPE_WEBHOOK_SECRET = os.environ.get("STRIPE_WEBHOOK_SECRET", "")

# URL pública da plataforma - usada pra montar os links de sucesso/cancelamento
# do Stripe Checkout (precisa ser acessível de fora, não localhost em produção).
SITE_BASE_URL = os.environ.get("SITE_BASE_URL", "http://localhost:8000")

# --- site FestaBooth (venda direta) ---------------------------------------------
# Mercado Pago: Access Token e "assinatura secreta" do webhook (painel de
# desenvolvedores). Sem o token, o site mostra os preços mas não cobra.
MERCADOPAGO_ACCESS_TOKEN = os.environ.get("MERCADOPAGO_ACCESS_TOKEN", "")
MERCADOPAGO_WEBHOOK_SECRET = os.environ.get("MERCADOPAGO_WEBHOOK_SECRET", "")
# Só desenvolvimento: botão "simular pagamento" (exige DEBUG ligado e nenhum token).
STORE_ALLOW_FAKE_PAYMENT = os.environ.get("STORE_ALLOW_FAKE_PAYMENT", "false").lower() == "true"

# Endereços dos instaladores (armazenamento externo, ex.: S3). Vazio = "em breve".
DOWNLOAD_URLS = {
    "giro360": os.environ.get("DOWNLOAD_URL_GIRO360", ""),
    "fotocabine": os.environ.get("DOWNLOAD_URL_FOTOCABINE", ""),
    "pixelbloco": os.environ.get("DOWNLOAD_URL_PIXELBLOCO", ""),
}
CONTACT_EMAIL = os.environ.get("CONTACT_EMAIL", "")
CONTACT_WHATSAPP = os.environ.get("CONTACT_WHATSAPP", "")   # só números, com DDI e DDD

# E-mail: sem servidor SMTP configurado, as mensagens aparecem no console.
EMAIL_HOST = os.environ.get("EMAIL_HOST", "")
if EMAIL_HOST:
    EMAIL_BACKEND = "django.core.mail.backends.smtp.EmailBackend"
    EMAIL_PORT = int(os.environ.get("EMAIL_PORT", "587"))
    EMAIL_HOST_USER = os.environ.get("EMAIL_HOST_USER", "")
    EMAIL_HOST_PASSWORD = os.environ.get("EMAIL_HOST_PASSWORD", "")
    EMAIL_USE_TLS = os.environ.get("EMAIL_USE_TLS", "true").lower() == "true"
else:
    EMAIL_BACKEND = "django.core.mail.backends.console.EmailBackend"
DEFAULT_FROM_EMAIL = os.environ.get("DEFAULT_FROM_EMAIL", "FestaBooth <nao-responda@festabooth.local>")

# --- produção (HTTPS atrás do proxy da Vercel) ------------------------------------
CSRF_TRUSTED_ORIGINS = [o for o in [SITE_BASE_URL.rstrip("/")] if o.startswith("https://")]
if not DEBUG:
    SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")
    SESSION_COOKIE_SECURE = True
    CSRF_COOKIE_SECURE = True
    SECURE_CONTENT_TYPE_NOSNIFF = True
    if SECRET_KEY.startswith("django-insecure"):
        raise RuntimeError("Defina SECRET_KEY no ambiente antes de rodar com DEBUG=false")

