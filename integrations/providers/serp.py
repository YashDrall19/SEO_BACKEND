"""Searlo SERP research adapter."""

from __future__ import annotations

from typing import Any

import httpx
from django.conf import settings

from core.exceptions import ProviderUnavailableError


class SearloSERPAdapter:
    BASE_URL = "https://api.searlo.tech/api/v1/search"

    def __init__(self, api_key: str | None = None, timeout: float = 15.0) -> None:
        self.api_key = api_key if api_key is not None else getattr(settings, "SEARLO_API_KEY", "")
        self.timeout = timeout

    def search(self, *, query: str, country: str = "us", language: str = "en") -> dict[str, Any]:
        if not self.api_key:
            raise ProviderUnavailableError("SEARLO_API_KEY is not configured.")
        try:
            with httpx.Client(timeout=self.timeout) as client:
                resp = client.get(
                    self.BASE_URL,
                    headers={"X-API-Key": self.api_key},
                    params={"q": query, "gl": country.lower(), "hl": language.lower()},
                )
                resp.raise_for_status()
                data = resp.json()
        except httpx.HTTPError as exc:
            raise ProviderUnavailableError(f"SERP provider request failed: {exc}") from exc

        return {
            "query": query,
            "organic": data.get("organic", []),
            "people_also_ask": data.get("peopleAlsoAsk", []),
            "related_searches": data.get("relatedSearches", []),
        }
