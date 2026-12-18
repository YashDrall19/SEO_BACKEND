"""SSRF-protected WordPress REST API adapter (HTTPS public hosts only, redirects refused)."""

from __future__ import annotations

import base64
import json as json_lib
from typing import Any

from core.security.ssrf import ssrf_safe_request


class WordPressAdapter:
    def _auth_header(self, username: str, app_password: str) -> dict[str, str]:
        token = base64.b64encode(f"{username}:{app_password}".encode("utf-8")).decode("ascii")
        return {
            "Authorization": f"Basic {token}",
            "Content-Type": "application/json",
            "Accept": "application/json",
        }

    def test_connection(self, *, site_url: str, username: str, app_password: str) -> dict[str, Any]:
        endpoint = f"{site_url.rstrip('/')}/wp-json/wp/v2/users/me"
        resp = ssrf_safe_request(
            "GET",
            endpoint,
            allow_http=False,
            allow_redirects=False,
            headers=self._auth_header(username, app_password),
        )
        return {"status_code": resp.status_code, "ok": 200 <= resp.status_code < 300}

    def publish_post(
        self,
        *,
        site_url: str,
        username: str,
        app_password: str,
        title: str,
        content_html: str,
        slug: str,
        meta_description: str,
        status: str = "draft",
    ) -> dict[str, Any]:
        endpoint = f"{site_url.rstrip('/')}/wp-json/wp/v2/posts"
        payload = {
            "title": title,
            "content": content_html,
            "slug": slug,
            "excerpt": meta_description,
            "status": status,
        }
        resp = ssrf_safe_request(
            "POST",
            endpoint,
            allow_http=False,
            allow_redirects=False,
            headers=self._auth_header(username, app_password),
            content=json_lib.dumps(payload).encode("utf-8"),
        )
        data = resp.json() if resp.content else {}
        return {
            "status_code": resp.status_code,
            "external_id": str(data.get("id", "")),
            "external_url": data.get("link", ""),
        }
