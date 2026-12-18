"""Authenticated application-level encryption using Fernet/MultiFernet."""

from cryptography.fernet import Fernet, InvalidToken, MultiFernet
from django.conf import settings
from django.core.exceptions import ImproperlyConfigured


class EncryptionError(Exception):
    """Raised when encryption or decryption fails."""


def _get_multi_fernet() -> MultiFernet:
    raw = getattr(settings, "CREDENTIAL_ENCRYPTION_KEY", "") or ""
    keys = [k.strip() for k in raw.split(",") if k.strip()]
    if not keys:
        raise ImproperlyConfigured("CREDENTIAL_ENCRYPTION_KEY is not configured.")
    fernets = []
    for key in keys:
        try:
            fernets.append(Fernet(key.encode("utf-8")))
        except Exception as exc:
            raise ImproperlyConfigured("Invalid Fernet key in CREDENTIAL_ENCRYPTION_KEY.") from exc
    return MultiFernet(fernets)


def encrypt_secret(plaintext: str) -> str:
    """Encrypt a plaintext secret into a Fernet token string."""
    if plaintext is None:
        return ""
    if not isinstance(plaintext, str):
        raise TypeError("Secret must be a string.")
    if plaintext == "":
        return ""
    mf = _get_multi_fernet()
    return mf.encrypt(plaintext.encode("utf-8")).decode("utf-8")


def decrypt_secret(ciphertext: str) -> str:
    """Decrypt a Fernet token string back into plaintext."""
    if not ciphertext:
        return ""
    mf = _get_multi_fernet()
    try:
        return mf.decrypt(ciphertext.encode("utf-8")).decode("utf-8")
    except InvalidToken as exc:
        raise EncryptionError("Unable to decrypt stored credential.") from exc


def rotate_secret(ciphertext: str) -> str:
    """Re-encrypt an existing token using the primary (first) key in CREDENTIAL_ENCRYPTION_KEY."""
    if not ciphertext:
        return ""
    mf = _get_multi_fernet()
    try:
        return mf.rotate(ciphertext.encode("utf-8")).decode("utf-8")
    except InvalidToken as exc:
        raise EncryptionError("Unable to rotate stored credential.") from exc


def mask_secret(value: str, visible_tail: int = 4) -> str:
    """Mask sensitive values before display."""
    if not value:
        return ""
    if len(value) <= visible_tail:
        return "*" * len(value)
    return f"{'*' * 8}{value[-visible_tail:]}"
