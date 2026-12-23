"""
Django base settings for RankPilot (config project).
Loads environment configuration via django-environ and applies environment-specific
overrides from settings_dev, settings_prod, or settings_test based on APP_ENV.
"""

import sys
from datetime import timedelta
from pathlib import Path

import environ

BASE_DIR = Path(__file__).resolve().parent.parent

env = environ.Env(
    APP_ENV=(str, "development"),
    DEBUG=(bool, False),
)

env_file = BASE_DIR / ".env"
if env_file.exists():
    environ.Env.read_env(str(env_file))

APP_ENV = env("APP_ENV")
if APP_ENV not in {"development", "test", "production"}:
    raise ValueError("APP_ENV must be development, test or production.")
if "pytest" in sys.modules or "test" in sys.argv:
    if APP_ENV != "production":
        APP_ENV = "test"

SECRET_KEY = env("SECRET_KEY", default="dev-insecure-change-me-rankpilot-minimum-32-chars")
DEBUG = env.bool("DEBUG", default=False)
ALLOWED_HOSTS = env.list("ALLOWED_HOSTS", default=["localhost", "127.0.0.1"])
ADMIN_URL = env("ADMIN_URL", default="rankpilot-ops-admin/")

CREDENTIAL_ENCRYPTION_KEY = env("CREDENTIAL_ENCRYPTION_KEY", default="")

# ==============================================================================
# Application definition
# ==============================================================================
DJANGO_APPS = [
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
]

THIRD_PARTY_APPS = [
    "rest_framework",
    "rest_framework_simplejwt",
    "rest_framework_simplejwt.token_blacklist",
    "corsheaders",
    "django_filters",
    "drf_spectacular",
]

LOCAL_APPS = [
    "core",
    "accounts",
    "projects",
    "integrations",
    "seo_audit",
    "research",
    "brain",
    "articles",
    "publishing",
    "autopilot",
    "tracking",
    "billing",
    "analytics",
    "notifications",
]

INSTALLED_APPS = DJANGO_APPS + THIRD_PARTY_APPS + LOCAL_APPS

MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "corsheaders.middleware.CorsMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "core.middleware.TenantRLSContextMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
]

ROOT_URLCONF = "config.urls"

TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [],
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

WSGI_APPLICATION = "config.wsgi.application"
ASGI_APPLICATION = "config.asgi.application"

# ==============================================================================
# MariaDB database. Django's MySQL-compatible backend is used for MariaDB.
# ==============================================================================
DATABASES = {
    "default": {
        "ENGINE": "django.db.backends.mysql",
        "NAME": env("MARIADB_DATABASE", default="rankpilot"),
        "USER": env("MARIADB_USER", default="rankpilot"),
        "PASSWORD": env("MARIADB_PASSWORD", default=""),
        "HOST": env("MARIADB_HOST", default="127.0.0.1"),
        "PORT": env("MARIADB_PORT", default="3306"),
        "CONN_MAX_AGE": env.int("CONN_MAX_AGE", default=60),
        "ATOMIC_REQUESTS": False,
        "OPTIONS": {
            "charset": "utf8mb4",
            "collation": "utf8mb4_unicode_ci",
            "init_command": "SET sql_mode='STRICT_TRANS_TABLES'",
        },
    }
}

# ==============================================================================
# Cache & Celery (Redis)
# ==============================================================================
REDIS_URL = env("REDIS_URL", default="redis://localhost:6379/0")

CACHES = {
    "default": {
        "BACKEND": "django_redis.cache.RedisCache",
        "LOCATION": REDIS_URL,
        "KEY_PREFIX": f"rankpilot:{APP_ENV}:v2",
        "OPTIONS": {
            "SERIALIZER": "django_redis.serializers.json.JSONSerializer",
            "CLIENT_CLASS": "django_redis.client.DefaultClient",
            "IGNORE_EXCEPTIONS": APP_ENV != "production",
        },
    }
}

CELERY_BROKER_URL = env("CELERY_BROKER_URL", default="redis://localhost:6379/1")
CELERY_RESULT_BACKEND = env("CELERY_RESULT_BACKEND", default="redis://localhost:6379/2")
CELERY_ACCEPT_CONTENT = ["json"]
CELERY_TASK_SERIALIZER = "json"
CELERY_RESULT_SERIALIZER = "json"
CELERY_TIMEZONE = "UTC"
CELERY_TASK_TRACK_STARTED = False
CELERY_TASK_IGNORE_RESULT = True
CELERY_RESULT_EXPIRES = 900
CELERY_RESULT_ACCEPT_CONTENT = ["json"]
CELERY_WORKER_ENABLE_REMOTE_CONTROL = False
CELERY_WORKER_HIJACK_ROOT_LOGGER = False
CELERY_WORKER_SEND_TASK_EVENTS = False
CELERY_RESULT_BACKEND_TRANSPORT_OPTIONS = {"global_keyprefix": f"rankpilot:{APP_ENV}:results:"}
CELERY_TASK_ACKS_LATE = True
CELERY_TASK_REJECT_ON_WORKER_LOST = True
CELERY_TASK_TIME_LIMIT = env.int("CELERY_TASK_TIME_LIMIT", default=600)
CELERY_TASK_SOFT_TIME_LIMIT = env.int("CELERY_TASK_SOFT_TIME_LIMIT", default=540)
CELERY_TASK_ALWAYS_EAGER = env.bool("CELERY_TASK_ALWAYS_EAGER", default=False)

# ==============================================================================
# Authentication & Password Hashing (Argon2)
# ==============================================================================
AUTH_USER_MODEL = "accounts.User"

PASSWORD_HASHERS = [
    "django.contrib.auth.hashers.Argon2PasswordHasher",
    "django.contrib.auth.hashers.PBKDF2PasswordHasher",
    "django.contrib.auth.hashers.PBKDF2SHA1PasswordHasher",
]

AUTH_PASSWORD_VALIDATORS = [
    {"NAME": "django.contrib.auth.password_validation.UserAttributeSimilarityValidator"},
    {"NAME": "django.contrib.auth.password_validation.MinimumLengthValidator", "OPTIONS": {"min_length": 12}},
    {"NAME": "django.contrib.auth.password_validation.CommonPasswordValidator"},
    {"NAME": "django.contrib.auth.password_validation.NumericPasswordValidator"},
]

SIMPLE_JWT = {
    "ACCESS_TOKEN_LIFETIME": timedelta(minutes=env.int("JWT_ACCESS_TOKEN_MINUTES", default=15)),
    "REFRESH_TOKEN_LIFETIME": timedelta(days=env.int("JWT_REFRESH_TOKEN_DAYS", default=7)),
    "ROTATE_REFRESH_TOKENS": True,
    "BLACKLIST_AFTER_ROTATION": True,
    "UPDATE_LAST_LOGIN": True,
    "ALGORITHM": "HS256",
    "SIGNING_KEY": SECRET_KEY,
    "AUTH_HEADER_TYPES": ("Bearer",),
    "USER_ID_FIELD": "id",
    "USER_ID_CLAIM": "user_id",
}

# ==============================================================================
# Django REST Framework & OpenAPI
# ==============================================================================
TRUSTED_PROXY_HOPS = max(0, env.int("TRUSTED_PROXY_HOPS", default=0))
IP_GEOLOCATION_ENABLED = env.bool("IP_GEOLOCATION_ENABLED", default=False)
REST_FRAMEWORK = {
    "NUM_PROXIES": TRUSTED_PROXY_HOPS,
    "DEFAULT_AUTHENTICATION_CLASSES": (
        "accounts.authentication.APIAuthentication",
        "accounts.authentication.BrowserAuthentication",
    ),
    "DEFAULT_PERMISSION_CLASSES": (
        "rest_framework.permissions.IsAuthenticated",
    ),
    "DEFAULT_SCHEMA_CLASS": "drf_spectacular.openapi.AutoSchema",
    "DEFAULT_PAGINATION_CLASS": "core.pagination.StandardResultsSetPagination",
    "PAGE_SIZE": 20,
    "DEFAULT_FILTER_BACKENDS": (
        "django_filters.rest_framework.DjangoFilterBackend",
        "rest_framework.filters.SearchFilter",
        "rest_framework.filters.OrderingFilter",
    ),
    "DEFAULT_THROTTLE_CLASSES": (
        "rest_framework.throttling.AnonRateThrottle",
        "rest_framework.throttling.UserRateThrottle",
        "rest_framework.throttling.ScopedRateThrottle",
    ),
    "DEFAULT_THROTTLE_RATES": {
        "anon": "60/hour",
        "user": "1000/hour",
        "auth_login": "10/minute",
        "auth_register": "5/hour",
        "account_security": "10/minute",
        "password_reset": "5/hour",
        "audit_enquiry": env("AUDIT_ENQUIRY_RATE_LIMIT", default="5/hour"),
        "telemetry": "360/hour",
        "public_audit": env("PUBLIC_AUDIT_RATE_LIMIT", default="5/hour"),
        "brain_ask": "30/hour",
    },
    "EXCEPTION_HANDLER": "core.exceptions.custom_exception_handler",
    "DEFAULT_RENDERER_CLASSES": (
        "rest_framework.renderers.JSONRenderer",
    ),
}

SPECTACULAR_SETTINGS = {
    "TITLE": "RankPilot Autonomous SEO Platform API",
    "DESCRIPTION": "Multi-tenant autonomous SEO backend API (v1).",
    "VERSION": "1.0.0",
    "SERVE_INCLUDE_SCHEMA": False,
    "COMPONENT_SPLIT_REQUEST": True,
    "ENUM_NAME_OVERRIDES": {
        "UserRoleEnum": "accounts.models.UserRole",
        "ProjectMembershipRoleEnum": "projects.models.ProjectMembershipRole",
        "ArticleStatusEnum": "articles.models.ArticleStatus",
        "CrawlStatusEnum": "seo_audit.models.CrawlStatus",
        "WorkflowStatusEnum": "autopilot.models.WorkflowStatus",
        "SubscriptionStatusEnum": "billing.models.SubscriptionStatus",
        "NotificationStatusEnum": "notifications.models.NotificationStatus",
        "EnquiryStatusEnum": "analytics.models.EnquiryStatus",
        "ResearchKindEnum": "research.models.ResearchKind",
        "BrainEntryKindEnum": "brain.models.BrainEntryKind",
        "PublishTargetKindEnum": "publishing.models.PublishTargetKind",
    },
}

# ==============================================================================
# Request Limits, CORS & Security Headers
# ==============================================================================
DATA_UPLOAD_MAX_MEMORY_SIZE = 5 * 1024 * 1024  # 5 MB
FILE_UPLOAD_MAX_MEMORY_SIZE = 5 * 1024 * 1024  # 5 MB
CORS_ALLOW_CREDENTIALS = False
SESSION_COOKIE_NAME = "rankpilot_session"
SESSION_COOKIE_HTTPONLY = True
SESSION_COOKIE_AGE = 8 * 60 * 60
SESSION_COOKIE_SAMESITE = "Lax"
CSRF_COOKIE_HTTPONLY = True
CSRF_COOKIE_NAME = "rankpilot_csrf"

# ==============================================================================
# Internationalization, Static & Media
# ==============================================================================
LANGUAGE_CODE = "en-us"
TIME_ZONE = "UTC"
USE_I18N = True
USE_TZ = True

STATIC_URL = "static/"
STATIC_ROOT = BASE_DIR / "staticfiles"
STATICFILES_DIRS = [BASE_DIR / "static"]

MEDIA_URL = "media/"
MEDIA_ROOT = BASE_DIR / "media"

DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

# ==============================================================================
# RankPilot External Integration & Operational Config
# ==============================================================================
PUBLIC_URL = env("PUBLIC_URL", default="http://localhost:8000")
APP_URL = env("APP_URL", default="http://localhost:3000")

DEFAULT_FROM_EMAIL = env("DEFAULT_FROM_EMAIL", default="noreply@rankpilot.local")
EMAIL_HOST = env("EMAIL_HOST", default="")
EMAIL_PORT = env.int("EMAIL_PORT", default=587)
EMAIL_HOST_USER = env("EMAIL_HOST_USER", default="")
EMAIL_HOST_PASSWORD = env("EMAIL_HOST_PASSWORD", default="")
EMAIL_USE_TLS = env.bool("EMAIL_USE_TLS", default=True)

SEMRUSH_API_KEY = env("SEMRUSH_API_KEY", default="")
UBERSUGGEST_ENABLED = env.bool("UBERSUGGEST_ENABLED", default=False)
UBERSUGGEST_API_KEY = env("UBERSUGGEST_API_KEY", default="")
DATAFORSEO_LOGIN = env("DATAFORSEO_LOGIN", default="")
DATAFORSEO_PASSWORD = env("DATAFORSEO_PASSWORD", default="")
DATAFORSEO_LOCATION_CODE = env.int("DATAFORSEO_LOCATION_CODE", default=2840)
SEARLO_API_KEY = env("SEARLO_API_KEY", default="")

LLM_PROVIDER_ORDER = env.list("LLM_PROVIDER", default=["claude", "openai", "gemini"])
ANTHROPIC_API_KEY = env("ANTHROPIC_API_KEY", default="")
CLAUDE_MODEL = env("CLAUDE_MODEL", default="claude-sonnet-5-5")
OPENAI_API_KEY = env("OPENAI_API_KEY", default="")
OPENAI_MODEL = env("OPENAI_MODEL", default="gpt-4o")
OPENAI_IMAGE_MODEL = env("OPENAI_IMAGE_MODEL", default="gpt-image-1")
BRAIN_MODEL = env("BRAIN_MODEL", default="claude-haiku-5-5")
VERTEX_PROJECT = env("VERTEX_PROJECT", default="")
GEMINI_API_KEY = env("GEMINI_API_KEY", default="")
GEMINI_MODEL = env("GEMINI_MODEL", default="gemini-2.5-flash")
IMAGEN_MODEL = env("IMAGEN_MODEL", default="imagen-3.0-generate-002")

GOOGLE_CLIENT_ID = env("GOOGLE_CLIENT_ID", default="")
GOOGLE_CLIENT_SECRET = env("GOOGLE_CLIENT_SECRET", default="")
GOOGLE_REDIRECT_URI = env(
    "GOOGLE_REDIRECT_URI",
    default=f"{PUBLIC_URL}/api/v1/tracking/search-console/callback/",
)

STRIPE_SECRET_KEY = env("STRIPE_SECRET_KEY", default="")
STRIPE_PUBLISHABLE_KEY = env("STRIPE_PUBLISHABLE_KEY", default="")
STRIPE_WEBHOOK_SECRET = env("STRIPE_WEBHOOK_SECRET", default="")
STRIPE_PRICE_ID_PRO = env("STRIPE_PRICE_ID_PRO", default="")
STRIPE_PRICE_ID_AGENCY = env("STRIPE_PRICE_ID_AGENCY", default="")

MAX_CRAWLS_PER_HOUR = env.int("MAX_CRAWLS_PER_HOUR", default=5)
ENQUIRY_CRAWL_MAX_PAGES = env.int("ENQUIRY_CRAWL_MAX_PAGES", default=5000)
ENQUIRY_CRAWL_MAX_SECONDS = env.int("ENQUIRY_CRAWL_MAX_SECONDS", default=7200)
ENQUIRY_CRAWL_DELAY = env.float("ENQUIRY_CRAWL_DELAY", default=0.5)
MAX_CRAWL_PAGES = env.int("MAX_CRAWL_PAGES", default=12)
OUTBOUND_HTTP_TIMEOUT_SECONDS = env.int("OUTBOUND_HTTP_TIMEOUT_SECONDS", default=15)
MAX_CRAWL_RESPONSE_BYTES = env.int("MAX_CRAWL_RESPONSE_BYTES", default=2 * 1024 * 1024)
SSRF_ALLOW_HTTP_IN_DEV = env.bool("SSRF_ALLOW_HTTP_IN_DEV", default=False)
DATA_RETENTION_DAYS = env.int("DATA_RETENTION_DAYS", default=365)

# ==============================================================================
# Logging (with automatic sensitive data redaction)
# ==============================================================================
LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "filters": {
        "redact_sensitive": {
            "()": "core.logging.SensitiveDataFilter",
        },
    },
    "formatters": {
        "structured": {
            "()": "core.logging.RedactingFormatter",
            "format": "[{asctime}] {levelname} {name} {message}",
            "style": "{",
        },
    },
    "handlers": {
        "console": {
            "class": "logging.StreamHandler",
            "filters": ["redact_sensitive"],
            "formatter": "structured",
        },
    },
    "loggers": {
        "django": {"handlers": ["console"], "level": "INFO", "propagate": False},
        "django.server": {"handlers": ["console"], "level": "INFO", "propagate": False},
        "httpx": {"level": "WARNING"},
        "httpcore": {"level": "WARNING"},
    },
    "root": {
        "handlers": ["console"],
        "level": env("LOG_LEVEL", default="INFO"),
    },
}

# ==============================================================================
# Environment-specific Overrides
# ==============================================================================
if APP_ENV == "production":
    from config.settings_prod import apply_prod_settings

    apply_prod_settings(globals(), env)
elif APP_ENV == "test":
    from config.settings_test import apply_test_settings

    apply_test_settings(globals(), env)
else:
    from config.settings_dev import apply_dev_settings

    apply_dev_settings(globals(), env)

# Offline responsive layout checks and PDF rendering
AUDIT_DEVICE_CHECKS = env.bool("AUDIT_DEVICE_CHECKS", default=True)
AUDIT_BROWSER_CHANNEL = env("AUDIT_BROWSER_CHANNEL", default="")
