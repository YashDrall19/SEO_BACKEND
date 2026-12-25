"""Google Search Console OAuth & Search Analytics adapter."""

from __future__ import annotations

from typing import Any
from urllib.parse import urlencode

import httpx
from django.conf import settings

from core.exceptions import ProviderUnavailableError


class GoogleSearchConsoleAdapter:
    READ_ONLY = "https://www.googleapis.com/auth/webmasters.readonly"
    AUTH_URL = "https://accounts.google.com/o/oauth2/v2/auth"
    TOKEN_URL = "https://oauth2.googleapis.com/token"
    GSC_API_BASE = "https://www.googleapis.com/webmasters/v3"

    def build_authorization_url(self, *, state: str) -> str:
        client_id = getattr(settings, "GOOGLE_CLIENT_ID", "")
        redirect_uri = getattr(settings, "GOOGLE_REDIRECT_URI", "")
        if not client_id or not redirect_uri or not settings.GOOGLE_CLIENT_SECRET:
            raise ProviderUnavailableError("Google OAuth client credentials are not configured.")
        params = urlencode(
            {
                "client_id": client_id,
                "redirect_uri": redirect_uri,
                "response_type": "code",
                "scope": self.READ_ONLY,
                "access_type": "offline",
                "prompt": "consent",
                "state": state,
            }
        )
        return f"{self.AUTH_URL}?{params}"

    def exchange_code(self, *, code: str) -> dict[str, Any]:
        client_id = getattr(settings, "GOOGLE_CLIENT_ID", "")
        client_secret = getattr(settings, "GOOGLE_CLIENT_SECRET", "")
        redirect_uri = getattr(settings, "GOOGLE_REDIRECT_URI", "")
        if not client_id or not client_secret:
            raise ProviderUnavailableError("Google OAuth client credentials are not configured.")
        with httpx.Client(timeout=15.0, trust_env=False, follow_redirects=False) as client:
            resp = client.post(
                self.TOKEN_URL,
                data={
                    "code": code,
                    "client_id": client_id,
                    "client_secret": client_secret,
                    "redirect_uri": redirect_uri,
                    "grant_type": "authorization_code",
                },
            )
            resp.raise_for_status()
            return resp.json()

    def refresh_access_token(self, *, refresh_token: str) -> dict[str, Any]:
        client_id = getattr(settings, "GOOGLE_CLIENT_ID", "")
        client_secret = getattr(settings, "GOOGLE_CLIENT_SECRET", "")
        if not client_id or not client_secret:
            raise ProviderUnavailableError("Google OAuth client credentials are not configured.")
        with httpx.Client(timeout=15.0, trust_env=False, follow_redirects=False) as client:
            resp = client.post(
                self.TOKEN_URL,
                data={
                    "refresh_token": refresh_token,
                    "client_id": client_id,
                    "client_secret": client_secret,
                    "grant_type": "refresh_token",
                },
            )
            resp.raise_for_status()
            return resp.json()

    def query_search_analytics(
        self,
        *,
        access_token: str,
        site_url: str,
        start_date: str,
        end_date: str,
        dimensions: list[str] | None = None,
        row_limit: int = 100,
    ) -> list[dict[str, Any]]:
        from urllib.parse import quote

        encoded_site = quote(site_url, safe="")
        url = f"{self.GSC_API_BASE}/sites/{encoded_site}/searchAnalytics/query"
        with httpx.Client(timeout=20.0) as client:
            resp = client.post(
                url,
                headers={"Authorization": f"Bearer {access_token}"},
                json={
                    "startDate": start_date,
                    "endDate": end_date,
                    "dimensions": dimensions or ["query", "page"],
                    "rowLimit": row_limit,
                },
            )
            resp.raise_for_status()
            return resp.json().get("rows", [])
