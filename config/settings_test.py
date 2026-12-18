"""Test environment settings overrides."""
from cryptography.fernet import Fernet


def apply_test_settings(ns: dict, env) -> None:
    ns["DEBUG"] = False
    ns["ALLOWED_HOSTS"] = ["testserver", "localhost", "127.0.0.1"]
    ns["CELERY_TASK_ALWAYS_EAGER"] = True
    ns["CELERY_TASK_EAGER_PROPAGATES"] = True
    ns["EMAIL_BACKEND"] = "django.core.mail.backends.locmem.EmailBackend"
    ns["PASSWORD_HASHERS"] = [
        "django.contrib.auth.hashers.MD5PasswordHasher",
        "django.contrib.auth.hashers.Argon2PasswordHasher",
    ]
    if not ns.get("CREDENTIAL_ENCRYPTION_KEY") or "replace-with" in ns.get("CREDENTIAL_ENCRYPTION_KEY", ""):
        ns["CREDENTIAL_ENCRYPTION_KEY"] = Fernet.generate_key().decode()
    if not ns.get("SECRET_KEY") or len(ns.get("SECRET_KEY", "")) < 32:
        ns["SECRET_KEY"] = "test-only-rankpilot-secret-key-minimum-32-chars-long"
    # Use local memory cache during isolated unit tests if Redis isn't running
    if env.bool("USE_LOCMEM_CACHE_IN_TESTS", default=True):
        ns["CACHES"] = {
            "default": {
                "BACKEND": "django.core.cache.backends.locmem.LocMemCache",
                "LOCATION": "rankpilot-test-cache",
            }
        }
