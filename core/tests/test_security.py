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


def test_log_redaction():
    from core.logging import SensitiveDataFilter

    raw = (
        'GET /?token=private1&mode=ok\n{"password": "private2 words", "otp_code":"private3"}\n'
        "Authorization: Bearer private4\nredis://user:private5@localhost\n"
        "Cookie: rankpilot_session=private6; rankpilot_csrf=private7"
    )
    clean = SensitiveDataFilter.redact(raw)
    assert "private" not in clean
    assert "mode=ok" in clean


def test_public_telemetry_omits_secrets():
    from analytics.serializers import TelemetryVisitSerializer

    data = dict(visitor_id="visitor", session_key="visit", referrer="https://example.org/path?token=secret")
    visit = TelemetryVisitSerializer(data={**data, "path": "/pricing?token=secret"})
    assert visit.is_valid()
    assert visit.validated_data["referrer"] == "https://example.org"
    assert visit.validated_data["path"] == "/pricing"
    assert not TelemetryVisitSerializer(data={**data, "path": "/admin/users"}).is_valid()


@pytest.mark.django_db
def test_background_crawl_requires_owner_and_project(user_factory, project_factory):
    from seo_audit.models import SiteCrawl
    from seo_audit.tasks import run_site_crawl_task

    owner = user_factory()
    other = user_factory(email="other@example.com")
    project = project_factory(owner)
    crawl = SiteCrawl.objects.create(project=project, user=owner, root_url=project.domain_url)
    assert run_site_crawl_task.run(str(crawl.pk), str(other.pk), str(project.pk)) == "unauthorized_user"
    assert run_site_crawl_task.run(str(crawl.pk), str(owner.pk), None) == "unauthorized_user"


def test_redis_transport_settings():
    from django.core.exceptions import ImproperlyConfigured
    from config.settings_prod import validate_redis

    for value in (
        "redis://localhost:6379/0",
        "redis://:test@cache.internal:6379/0",
        "rediss://:test@cache.internal:6379/0?ssl_cert_reqs=none",
        "rediss://:test@cache.internal:6379/0?ssl_cert_reqs=required&ssl_check_hostname=false",
    ):
        with pytest.raises(ImproperlyConfigured):
            validate_redis(value, "REDIS_URL")
    validate_redis("rediss://:test@cache.internal:6379/0?ssl_cert_reqs=required", "REDIS_URL")
