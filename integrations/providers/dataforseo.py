"""DataForSEO keyword metrics adapter."""

from __future__ import annotations

from typing import Any

import httpx
from django.conf import settings

from core.exceptions import ProviderUnavailableError


class DataForSEOAdapter:
    BASE_URL = "https://api.dataforseo.com/v3/keywords_data/google_ads/keywords_for_keywords/live"

    def __init__(self, login: str | None = None, password: str | None = None, timeout: float = 15.0) -> None:
        self.login = login if login is not None else getattr(settings, "DATAFORSEO_LOGIN", "")
        self.password = password if password is not None else getattr(settings, "DATAFORSEO_PASSWORD", "")
        self.location_code = getattr(settings, "DATAFORSEO_LOCATION_CODE", 2840)
        self.timeout = timeout

    def fetch_keywords(self, *, seed_keyword: str, language: str = "en", limit: int = 20) -> list[dict[str, Any]]:
        if not self.login or not self.password:
            raise ProviderUnavailableError("DataForSEO credentials are not configured.")

        payload = [
            {
                "keywords": [seed_keyword],
                "location_code": self.location_code,
                "language_code": language,
                "limit": limit,
            }
        ]
        try:
            with httpx.Client(timeout=self.timeout) as client:
                resp = client.post(self.BASE_URL, auth=(self.login, self.password), json=payload)
                resp.raise_for_status()
                body = resp.json()
        except httpx.HTTPError as exc:
            raise ProviderUnavailableError(f"DataForSEO request failed: {exc}") from exc

        results: list[dict[str, Any]] = []
        for task in body.get("tasks") or []:
            for item in task.get("result") or []:
                kw = (item.get("keyword") or "").strip()
                if not kw:
                    continue
                results.append(
                    {
                        "keyword": kw,
                        "kind": "related",
                        "search_volume": item.get("search_volume"),
                        "cpc": item.get("cpc"),
                        "kd": item.get("competition_index"),
                        "provider": "dataforseo",
                    }
                )
        return results[:limit]
