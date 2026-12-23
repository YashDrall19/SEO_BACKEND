"""Development environment settings overrides."""


def apply_dev_settings(ns: dict, env) -> None:
    # Keep throttling active on a single local development server without Redis.
    if not env.bool("DEV_USE_REDIS_CACHE", default=False):
        ns["CACHES"] = {"default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache"}}
    ns["DEBUG"] = env.bool("DEBUG", default=True)
    ns["ALLOWED_HOSTS"] = env.list("ALLOWED_HOSTS", default=["localhost", "127.0.0.1"])
    ns["CORS_ALLOWED_ORIGINS"] = env.list(
        "CORS_ALLOWED_ORIGINS",
        default=["http://localhost:3000", "http://127.0.0.1:3000"],
    )
    ns["CSRF_TRUSTED_ORIGINS"] = env.list(
        "CSRF_TRUSTED_ORIGINS",
        default=["http://localhost:3000", "http://127.0.0.1:3000"],
    )
    ns["SESSION_COOKIE_SECURE"] = False
    ns["CSRF_COOKIE_SECURE"] = False
    ns["SECURE_SSL_REDIRECT"] = False
    ns["EMAIL_BACKEND"] = env(
        "EMAIL_BACKEND", default="django.core.mail.backends.console.EmailBackend"
    )
