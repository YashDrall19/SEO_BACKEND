"""Production environment security & infrastructure overrides."""
from django.core.exceptions import ImproperlyConfigured


def apply_prod_settings(ns: dict, env) -> None:
    ns["DEBUG"] = False

    secret_key = ns.get("SECRET_KEY", "")
    if not secret_key or len(secret_key) < 32 or "replace-with" in secret_key or "django-insecure" in secret_key:
        raise ImproperlyConfigured("Production requires a strong SECRET_KEY (at least 32 characters).")

    enc_key = ns.get("CREDENTIAL_ENCRYPTION_KEY", "")
    if not enc_key or "replace-with" in enc_key:
        raise ImproperlyConfigured("Production requires CREDENTIAL_ENCRYPTION_KEY to be configured.")

    db_engine = ns["DATABASES"]["default"].get("ENGINE", "")
    if "postgresql" not in db_engine and "mysql" not in db_engine:
        raise ImproperlyConfigured("Production must use PostgreSQL or MariaDB/MySQL.")

    allowed_hosts = env.list("ALLOWED_HOSTS", default=[])
    if not allowed_hosts or "*" in allowed_hosts:
        raise ImproperlyConfigured("Production requires explicit ALLOWED_HOSTS without wildcards.")
    ns["ALLOWED_HOSTS"] = allowed_hosts

    cors_origins = env.list("CORS_ALLOWED_ORIGINS", default=[])
    if not cors_origins:
        raise ImproperlyConfigured("Production requires explicit CORS_ALLOWED_ORIGINS.")
    ns["CORS_ALLOWED_ORIGINS"] = cors_origins
    ns["CORS_ALLOW_ALL_ORIGINS"] = False
    ns["CSRF_TRUSTED_ORIGINS"] = env.list("CSRF_TRUSTED_ORIGINS", default=cors_origins)

    # Strict HTTPS & Security Headers
    ns["SECURE_PROXY_SSL_HEADER"] = ("HTTP_X_FORWARDED_PROTO", "https")
    ns["SECURE_SSL_REDIRECT"] = True
    ns["SESSION_COOKIE_SECURE"] = True
    ns["SESSION_COOKIE_HTTPONLY"] = True
    ns["SESSION_COOKIE_SAMESITE"] = "Lax"
    ns["CSRF_COOKIE_SECURE"] = True
    ns["CSRF_COOKIE_HTTPONLY"] = True
    ns["CSRF_COOKIE_SAMESITE"] = "Lax"
    ns["SECURE_HSTS_SECONDS"] = 31536000
    ns["SECURE_HSTS_INCLUDE_SUBDOMAINS"] = True
    ns["SECURE_HSTS_PRELOAD"] = True
    ns["SECURE_CONTENT_TYPE_NOSNIFF"] = True
    ns["SECURE_REFERRER_POLICY"] = "strict-origin-when-cross-origin"
    ns["X_FRAME_OPTIONS"] = "DENY"
    ns["SSRF_ALLOW_HTTP_IN_DEV"] = False
