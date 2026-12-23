"""Production environment security & infrastructure overrides."""

from urllib.parse import parse_qs, urlsplit

from cryptography.fernet import Fernet
from django.core.exceptions import ImproperlyConfigured

LOCAL = {"localhost", "127.0.0.1", "::1"}


def validate_redis(url: str, setting: str) -> None:
    parsed = urlsplit(url)
    if (
        parsed.scheme not in {"redis", "rediss"}
        or not parsed.hostname
        or not parsed.password
        or "replace-with" in parsed.password
    ):
        raise ImproperlyConfigured(f"{setting} requires authenticated Redis.")
    if parsed.scheme == "redis" and parsed.hostname not in LOCAL:
        raise ImproperlyConfigured(f"{setting} requires TLS for remote Redis.")
    options = parse_qs(parsed.query, keep_blank_values=True)
    if parsed.scheme == "rediss" and options.get("ssl_cert_reqs") != ["required"]:
        raise ImproperlyConfigured(f"{setting} requires ssl_cert_reqs=required.")
    if options.get("ssl_check_hostname", ["true"]) != ["true"]:
        raise ImproperlyConfigured(f"{setting} cannot disable hostname checks.")


def apply_prod_settings(ns: dict, env) -> None:
    ns["DEBUG"] = False
    ns["EMAIL_BACKEND"] = "django.core.mail.backends.smtp.EmailBackend"

    secret_key = ns.get("SECRET_KEY", "")
    if (
        len(secret_key) < 50
        or len(set(secret_key)) < 5
        or any(
            part in secret_key
            for part in ("replace-with", "django-insecure", "dev-insecure")
        )
    ):
        raise ImproperlyConfigured(
            "Production requires a random SECRET_KEY of at least 50 characters."
        )

    try:
        for key in ns["CREDENTIAL_ENCRYPTION_KEY"].split(","):
            Fernet(key.strip().encode())
    except (TypeError, ValueError) as exc:
        raise ImproperlyConfigured(
            "Configure valid CREDENTIAL_ENCRYPTION_KEY values."
        ) from exc

    db = ns["DATABASES"]["default"]
    if db["ENGINE"] != "django.db.backends.mysql":
        raise ImproperlyConfigured("Production database must use MariaDB.")
    if (
        db["USER"].lower() in {"", "root"}
        or not db["PASSWORD"]
        or "replace-with" in db["PASSWORD"]
    ):
        raise ImproperlyConfigured("Use a dedicated MariaDB account with a password.")
    ca = env("MARIADB_SSL_CA", default="")
    if db["HOST"] not in LOCAL and not ca:
        raise ImproperlyConfigured("Remote MariaDB requires MARIADB_SSL_CA.")
    if ca:
        db["OPTIONS"].update(ssl={"ca": ca}, ssl_mode="VERIFY_IDENTITY")

    for name in ("REDIS_URL", "CELERY_BROKER_URL", "CELERY_RESULT_BACKEND"):
        validate_redis(ns[name], name)
    if ns["CELERY_TASK_ALWAYS_EAGER"]:
        raise ImproperlyConfigured("Run production jobs in a separate worker.")
    if ns["EMAIL_HOST"] and not ns["EMAIL_USE_TLS"]:
        raise ImproperlyConfigured("Production SMTP requires TLS.")

    allowed_hosts = env.list("ALLOWED_HOSTS", default=[])
    if not allowed_hosts or any(
        not h or "*" in h or h.startswith(".") for h in allowed_hosts
    ):
        raise ImproperlyConfigured(
            "Production requires explicit ALLOWED_HOSTS without wildcards."
        )
    ns["ALLOWED_HOSTS"] = allowed_hosts

    cors_origins = env.list("CORS_ALLOWED_ORIGINS", default=[])
    if not cors_origins:
        raise ImproperlyConfigured("Production requires explicit CORS_ALLOWED_ORIGINS.")
    ns["CORS_ALLOWED_ORIGINS"] = cors_origins
    ns["CORS_ALLOW_ALL_ORIGINS"] = False
    ns["CSRF_TRUSTED_ORIGINS"] = env.list("CSRF_TRUSTED_ORIGINS", default=cors_origins)

    for origin in [
        *cors_origins,
        *ns["CSRF_TRUSTED_ORIGINS"],
        ns["APP_URL"],
        ns["PUBLIC_URL"],
    ]:
        url = urlsplit(origin)
        if (
            url.scheme != "https"
            or not url.hostname
            or "*" in origin
            or url.username is not None
            or url.path not in ("", "/")
            or url.query
            or url.fragment
        ):
            raise ImproperlyConfigured(
                "Use explicit HTTPS origins for the app, API, CORS and CSRF."
            )
    if ns["APP_URL"].rstrip("/") not in ns["CSRF_TRUSTED_ORIGINS"]:
        raise ImproperlyConfigured(
            "CSRF_TRUSTED_ORIGINS must include the frontend origin."
        )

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
