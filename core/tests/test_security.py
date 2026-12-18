import socket
import pytest
from cryptography.fernet import Fernet
from django.core.exceptions import PermissionDenied
from django.test import override_settings

from core.models import AuditLog
from core.security.encryption import decrypt_secret, encrypt_secret, rotate_secret
from core.security.ssrf import SSRFProtectionError, ssrf_safe_request, validate_public_url
from core.validators import validate_github_path, validate_phone_number


def test_fernet_encryption_and_rotation():
    k1 = Fernet.generate_key().decode()
    k2 = Fernet.generate_key().decode()

    with override_settings(CREDENTIAL_ENCRYPTION_KEY=k1):
        ct = encrypt_secret("wp-app-pass-xyz")
        assert ct != "wp-app-pass-xyz"
        assert decrypt_secret(ct) == "wp-app-pass-xyz"

    with override_settings(CREDENTIAL_ENCRYPTION_KEY=f"{k2},{k1}"):
        assert decrypt_secret(ct) == "wp-app-pass-xyz"
        rotated = rotate_secret(ct)

    with override_settings(CREDENTIAL_ENCRYPTION_KEY=k2):
        assert decrypt_secret(rotated) == "wp-app-pass-xyz"


@pytest.mark.parametrize(
    "bad_url",
    [
        "http://example.com",
        "https://user:pass@example.com/wp-json",
        "https://localhost/admin",
        "https://127.0.0.1/wp-json",
        "https://169.254.169.254/latest/meta-data/",
        "https://10.0.0.5/internal",
        "https://192.168.1.10/api",
        "ftp://example.com/file",
        "https://metadata.google.internal/computeMetadata/v1/",
    ],
)
def test_ssrf_blocks_unsafe_urls(bad_url):
    with pytest.raises(SSRFProtectionError):
        validate_public_url(bad_url, allow_http=False)


def test_ssrf_blocks_dns_resolving_to_private_ip(monkeypatch):
    def fake_getaddrinfo(host, port, type=0):
        return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("10.20.30.40", port))]

    monkeypatch.setattr(socket, "getaddrinfo", fake_getaddrinfo)
    with pytest.raises(SSRFProtectionError):
        validate_public_url("https://rebind.attacker.example/hook", allow_http=False)


def test_ssrf_pins_resolved_ip_and_blocks_redirects(monkeypatch):
    def fake_getaddrinfo(host, port, type=0):
        return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.216.34", port))]

    monkeypatch.setattr(socket, "getaddrinfo", fake_getaddrinfo)
    captured = {}

    class FakeResp:
        status_code = 200
        headers = {"content-type": "application/json"}

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def iter_bytes(self):
            yield b'{"ok":true}'

    class FakeClient:
        def __init__(self, **kwargs):
            captured["client_kwargs"] = kwargs

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def stream(self, method, url, **kwargs):
            captured["pinned_url"] = url
            captured["headers"] = kwargs.get("headers")
            captured["extensions"] = kwargs.get("extensions")
            return FakeResp()

    res = ssrf_safe_request("GET", "https://example.com/path", client_factory=FakeClient)
    assert res.status_code == 200
    assert captured["pinned_url"] == "https://93.184.216.34:443/path"
    assert captured["headers"]["Host"] == "example.com"
    assert captured["extensions"]["sni_hostname"] == "example.com"
    assert captured["client_kwargs"]["follow_redirects"] is False


def test_github_path_traversal_and_phone_validation():
    with pytest.raises(Exception):
        validate_github_path("../../etc/passwd")
    with pytest.raises(Exception):
        validate_github_path("/leading/slash.md")
    assert validate_github_path("content/posts/hello-world.md") == "content/posts/hello-world.md"

    with pytest.raises(Exception):
        validate_phone_number("12345")
    assert validate_phone_number("+91 98765-43210") == "+919876543210"


@pytest.mark.django_db
def test_audit_log_is_immutable(user_factory):
    user = user_factory(email="audit@example.com")
    log = AuditLog.objects.create(actor=user, actor_email=user.email, event_type="test.event")
    log.event_type = "tampered"
    with pytest.raises(PermissionDenied):
        log.save()
    with pytest.raises(PermissionDenied):
        log.delete()
