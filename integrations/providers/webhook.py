"""SSRF-protected, HMAC-SHA256 signed webhook publisher."""

from __future__ import annotations

import hashlib
import hmac
import json
import time
from typing import Any

from core.security.ssrf import ssrf_safe_request


def compute_webhook_signature(*, secret: str, timestamp: str, raw_body: bytes) -> str:
    signed_payload = f"{timestamp}.".encode("utf-8") + raw_body
    return hmac.new(secret.encode("utf-8"), signed_payload, hashlib.sha256).hexdigest()


class WebhookAdapter:
    def send_article(self, *, url: str, secret: str, payload: dict[str, Any]) -> dict[str, Any]:
        raw_body = json.dumps(payload, separators=(",", ":"), sort_keys=True).encode("utf-8")
        timestamp = str(int(time.time()))
        signature = compute_webhook_signature(secret=secret, timestamp=timestamp, raw_body=raw_body)

        resp = ssrf_safe_request(
            "POST",
            url,
            allow_http=False,
            allow_redirects=False,
            headers={
                "Content-Type": "application/json",
                "X-RankPilot-Timestamp": timestamp,
                "X-RankPilot-Signature": signature,
            },
            content=raw_body,
        )
        return {"status_code": resp.status_code, "ok": 200 <= resp.status_code < 300}
