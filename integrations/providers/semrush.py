"""Semrush keyword research adapter."""

from __future__ import annotations

import csv
import io
from typing import Any

import httpx
from django.conf import settings

from core.exceptions import ProviderUnavailableError


class SemrushAdapter:
    BASE_URL = "https://api.semrush.com/"

    def __init__(self, api_key: str | None = None, timeout: float = 15.0) -> None:
        self.api_key = api_key if api_key is not None else getattr(settings, "SEMRUSH_API_KEY", "")
        self.timeout = timeout

    def _call_report(self, params: dict[str, Any]) -> list[dict[str, str]]:
        if not self.api_key:
            raise ProviderUnavailableError("SEMRUSH_API_KEY is not configured.")
        query = {"key": self.api_key, **params}
        try:
            with httpx.Client(timeout=self.timeout) as client:
                resp = client.get(self.BASE_URL, params=query)
                resp.raise_for_status()
        except httpx.HTTPError as exc:
            raise ProviderUnavailableError(f"Semrush request failed: {exc}") from exc

        text = resp.text.strip()
        if not text or text.startswith("ERROR"):
            raise ProviderUnavailableError(f"Semrush returned error: {text[:120]}")
        reader = csv.DictReader(io.StringIO(text), delimiter=";")
        return [dict(row) for row in reader]

    def fetch_keywords(self, *, seed_keyword: str, country: str = "us", limit: int = 20) -> list[dict[str, Any]]:
        database = country.lower()
        related = self._call_report(
            {
                "type": "phrase_related",
                "phrase": seed_keyword,
                "database": database,
                "display_limit": limit,
                "export_columns": "Ph,Nq,Cp,Kd",
            }
        )
        questions = self._call_report(
            {
                "type": "phrase_questions",
                "phrase": seed_keyword,
                "database": database,
                "display_limit": min(limit, 10),
                "export_columns": "Ph,Nq,Cp,Kd",
            }
        )

        results: list[dict[str, Any]] = []
        seen: set[str] = set()
        for row, kind in [(r, "related") for r in related] + [(q, "question") for q in questions]:
            kw = (row.get("Keyword") or row.get("Ph") or "").strip()
            if not kw or kw.lower() in seen:
                continue
            seen.add(kw.lower())
            results.append(
                {
                    "keyword": kw,
                    "kind": kind,
                    "search_volume": self._to_int(row.get("Search Volume") or row.get("Nq")),
                    "cpc": self._to_float(row.get("CPC") or row.get("Cp")),
                    "kd": self._to_float(row.get("Keyword Difficulty") or row.get("Kd")),
                    "provider": "semrush",
                }
            )
        return results

    @staticmethod
    def _to_int(val: Any) -> int | None:
        try:
            return int(float(val)) if val not in (None, "") else None
        except (TypeError, ValueError):
            return None

    @staticmethod
    def _to_float(val: Any) -> float | None:
        try:
            return float(val) if val not in (None, "") else None
        except (TypeError, ValueError):
            return None
