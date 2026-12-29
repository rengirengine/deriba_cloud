"""The settings of the server. docs/RUNNING.md describes the environment variables."""

import os
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent

# The defaults for local development require this explicit setting.
IS_LOCAL = os.environ.get("DERIBA_LOCAL") == "1" or "PYTEST_VERSION" in os.environ


def required(name: str, local: str) -> str:
    value = os.environ.get(name)
    if value:
        return value
    if IS_LOCAL:
        return local
    raise RuntimeError(f"the environment variable {name} is missing")


SECRET_KEY = required("DERIBA_SECRET_KEY", "local")
# Encrypts the API keys and webhooks of the companies. The first key encrypts, and all of them decrypt,
# so keys can be replaced.
ENCRYPTION_KEYS = required("DERIBA_ENCRYPTION_KEYS", "b25seS1mb3ItdGhlLXdvcmstb24tb25lLWNvbXB1dGU=").split(",")
DEBUG = IS_LOCAL
PUBLIC_URL = required("DERIBA_PUBLIC_URL", "http://localhost:8000").rstrip("/")
HOST = PUBLIC_URL.split("://", 1)[1].split(":")[0]
# Macs keep the address of their link permanently, so earlier addresses must stay valid.
OTHER_HOSTS = [host for host in os.environ.get("DERIBA_OTHER_HOSTS", "").replace(" ", "").split(",") if host]
ALLOWED_HOSTS = [HOST, *OTHER_HOSTS] + (["localhost", "127.0.0.1", "testserver"] if IS_LOCAL else [])
CSRF_TRUSTED_ORIGINS = [PUBLIC_URL, "http://localhost:3000"] if IS_LOCAL else [PUBLIC_URL]

INSTALLED_APPS = [
    "unfold",
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    "allauth",
    "allauth.account",
    "allauth.socialaccount",
    "allauth.socialaccount.providers.google",
    "allauth.socialaccount.providers.microsoft",
    "procrastinate.contrib.django",
    "fleet",
]

MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "whitenoise.middleware.WhiteNoiseMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
    "allauth.account.middleware.AccountMiddleware",
    "fleet.middleware.StaffMiddleware",
]

ROOT_URLCONF = "deriba.urls"
ASGI_APPLICATION = "deriba.asgi.application"
TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [BASE_DIR / "templates"],
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.request",
                "django.contrib.auth.context_processors.auth",
                "django.contrib.messages.context_processors.messages",
            ],
        },
    },
]

# `manage.py migrate` uses the role that owns the tables (DERIBA_DATABASE_ROLE=deriba_owner). All other
# commands use deriba_app (roles.sql).
DATABASES = {
    "default": {
        "ENGINE": "django.db.backends.postgresql",
        "HOST": required("DERIBA_DATABASE_HOST", "127.0.0.1"),
        "PORT": os.environ.get("DERIBA_DATABASE_PORT", "55432" if IS_LOCAL else "5432"),
        "NAME": os.environ.get("DERIBA_DATABASE_NAME", "deriba"),
        "USER": os.environ.get("DERIBA_DATABASE_ROLE", "deriba_app"),
        "PASSWORD": required("DERIBA_DATABASE_PASSWORD", "local"),
        # The threads of a process share a few connections. With one connection per thread, 500 Macs
        # exhausted the limit of the database (manage.py load).
        "OPTIONS": ({} if IS_LOCAL else {"sslmode": "require"})
        | {"pool": {"min_size": 1, "max_size": int(os.environ.get("DERIBA_DATABASE_CONNECTIONS", "6")), "timeout": 20}},
        "CONN_HEALTH_CHECKS": True,
    }
}
DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"
PROCRASTINATE_AUTODISCOVER_MODULE_NAME = "jobs"
# An answer of Claude or ChatGPT can take a minute, and messages must not wait for it.
PROCRASTINATE_WORKER_DEFAULTS = {"concurrency": 4}

AUTHENTICATION_BACKENDS = ["allauth.account.auth_backends.AuthenticationBackend"]
AUTH_USER_MODEL = "fleet.User"

# The number of proxies in front of the server that append the address of the client.
TRUSTED_PROXIES = int(os.environ.get("DERIBA_TRUSTED_PROXIES", "0" if IS_LOCAL else "1"))
ALLAUTH_TRUSTED_PROXY_COUNT = TRUSTED_PROXIES

# Deriba does not use passwords. People sign in with a code by e-mail or with their Google or Microsoft
# account (deriba/accounts.py).
LOGIN_URL = "/accounts/login/code/"
ACCOUNT_USER_MODEL_USERNAME_FIELD = None
ACCOUNT_LOGIN_METHODS = {"email"}
ACCOUNT_SIGNUP_FIELDS = ["email*"]
ACCOUNT_LOGIN_BY_CODE_ENABLED = True
# E-mails can take some minutes. The pages and e-mails mention this time, so change them together.
ACCOUNT_LOGIN_BY_CODE_TIMEOUT = ACCOUNT_EMAIL_VERIFICATION_BY_CODE_TIMEOUT = 10 * 60
ACCOUNT_LOGIN_BY_CODE_SUPPORTS_RESEND = ACCOUNT_EMAIL_VERIFICATION_SUPPORTS_RESEND = True
ACCOUNT_EMAIL_VERIFICATION = "mandatory"
ACCOUNT_EMAIL_VERIFICATION_BY_CODE_ENABLED = True
ACCOUNT_LOGOUT_ON_GET = False
# Important changes require a recent code (fleet/api.py), which a stolen session cannot obtain.
ACCOUNT_REAUTHENTICATION_REQUIRED = True
ACCOUNT_REAUTHENTICATION_METHODS = ["code"]
ACCOUNT_REAUTHENTICATION_TIMEOUT = 10 * 60
ACCOUNT_DEFAULT_HTTP_PROTOCOL = PUBLIC_URL.split("://")[0]
ACCOUNT_EMAIL_SUBJECT_PREFIX = ""
SOCIALACCOUNT_ADAPTER = "deriba.accounts.OtherAccounts"
SOCIALACCOUNT_EMAIL_AUTHENTICATION = False
SOCIALACCOUNT_LOGIN_ON_GET = True
SOCIALACCOUNT_PROVIDERS = {
    name: {
        "APPS": [
            {
                "client_id": os.environ[f"DERIBA_{name.upper()}_CLIENT_ID"],
                "secret": os.environ[f"DERIBA_{name.upper()}_SECRET"],
            }
        ]
    }
    for name in ("google", "microsoft")
    if os.environ.get(f"DERIBA_{name.upper()}_CLIENT_ID")
}
LOGIN_REDIRECT_URL = "/app/"
ACCOUNT_LOGOUT_REDIRECT_URL = "/"

EMAIL_BACKEND = (
    "django.core.mail.backends.console.EmailBackend" if IS_LOCAL else "django.core.mail.backends.smtp.EmailBackend"
)
EMAIL_HOST = os.environ.get("DERIBA_EMAIL_HOST", "")
EMAIL_PORT = int(os.environ.get("DERIBA_EMAIL_PORT", "587"))
EMAIL_HOST_USER = os.environ.get("DERIBA_EMAIL_USER", "")
EMAIL_HOST_PASSWORD = os.environ.get("DERIBA_EMAIL_PASSWORD", "")
EMAIL_USE_TLS = True
EMAIL_TIMEOUT = 10
DEFAULT_FROM_EMAIL = required("DERIBA_EMAIL_FROM", "Deriba <deriba@localhost>")

# The internal service that sends requests to Claude and ChatGPT (../assistant).
ASSISTANT_URL = required("DERIBA_ASSISTANT_URL", "http://127.0.0.1:8001").rstrip("/")
ASSISTANT_SECRET = required("DERIBA_ASSISTANT_SECRET", "local")

# Without billing, companies cannot pay, and the number of Macs is unlimited (fleet/plans.py).
IS_BILLING_ON = os.environ.get("DERIBA_BILLING") == "on"


def for_billing(name: str) -> str:
    return required(name, "") if IS_BILLING_ON else ""


# Paddle processes the payments (docs/RUNNING.md). Its token is public.
PADDLE_TOKEN = for_billing("DERIBA_PADDLE_TOKEN")
PADDLE_API_KEY = for_billing("DERIBA_PADDLE_API_KEY")
PADDLE_WEBHOOK_SECRET = for_billing("DERIBA_PADDLE_WEBHOOK_SECRET")
PADDLE_PRICES = {name: for_billing(f"DERIBA_PADDLE_PRICE_{name.upper()}") for name in ("personal", "seat")}
# Signs personal licenses. The apps contain the public key.
LICENSE_PRIVATE_KEY = for_billing("DERIBA_LICENSE_PRIVATE_KEY")

LANGUAGE_CODE = "en-us"
TIME_ZONE = "UTC"
USE_TZ = True

STATIC_URL = "/static/"
STATIC_ROOT = BASE_DIR / "static_build"
# fleet/views.py serves the pages. Only their scripts and styles are static files.
WEB_DIRECTORY = BASE_DIR.parent / "web" / "out"
STATICFILES_DIRS = [("web/_next", WEB_DIRECTORY / "_next")] if WEB_DIRECTORY.exists() else []
# The names of these files contain a hash of their content.
WHITENOISE_IMMUTABLE_FILE_TEST = r"^/static/web/_next/static/"
DOWNLOADS_DIRECTORY = BASE_DIR.parent / "downloads"
STORAGES = {
    "default": {"BACKEND": "django.core.files.storage.FileSystemStorage"},
    "staticfiles": {"BACKEND": "whitenoise.storage.CompressedStaticFilesStorage"},
}

if not IS_LOCAL:
    SESSION_COOKIE_SECURE = True
    CSRF_COOKIE_SECURE = True
    SECURE_SSL_REDIRECT = True
    SECURE_REDIRECT_EXEMPT = ["^health$"]
    SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")
    SECURE_HSTS_SECONDS = 30 * 24 * 3600
SESSION_COOKIE_AGE = 30 * 24 * 3600
DATA_UPLOAD_MAX_MEMORY_SIZE = 2 * 1024 * 1024

UNFOLD = {"SITE_TITLE": "Deriba", "SITE_HEADER": "Deriba", "SITE_URL": "/app/"}
# The webhooks of Slack and Teams are secrets, and httpx logs all addresses at the level INFO.
LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "filters": {
        "without_arguments": {"()": "fleet.quiet_log.WithoutArguments"},
        "without_codes": {"()": "fleet.quiet_log.WithoutCodes"},
    },
    "handlers": {"console": {"class": "logging.StreamHandler", "filters": ["without_arguments", "without_codes"]}},
    "loggers": {name: {"level": "WARNING"} for name in ("httpx", "httpcore", "procrastinate")},
    "root": {"handlers": ["console"], "level": "INFO" if not IS_LOCAL else "WARNING"},
}
