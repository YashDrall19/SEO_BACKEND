"""Configurable LLM writer & child Brain LLM adapter with provider fallback."""

from __future__ import annotations

import json
import logging
from typing import Any

import httpx
from django.conf import settings

from core.exceptions import ProviderUnavailableError

logger = logging.getLogger(__name__)


class LLMRouterAdapter:
    def __init__(self, timeout: float = 60.0) -> None:
        self.timeout = timeout

    def complete(
        self,
        *,
        system_prompt: str,
        user_prompt: str,
        provider_order: list[str] | None = None,
        model_override: str | None = None,
        expect_json: bool = False,
    ) -> dict[str, Any]:
        order = provider_order or list(getattr(settings, "LLM_PROVIDER_ORDER", ["claude", "openai", "gemini"]))
        errors: list[str] = []

        for provider in order:
            provider = provider.strip().lower()
            try:
                if provider == "claude":
                    text = self._call_claude(system_prompt, user_prompt, model_override)
                elif provider == "openai":
                    text = self._call_openai(system_prompt, user_prompt, model_override)
                elif provider == "gemini":
                    text = self._call_gemini(system_prompt, user_prompt, model_override)
                else:
                    continue

                parsed = self._parse_json(text) if expect_json else None
                return {"provider": provider, "text": text, "json": parsed}
            except Exception as exc:
                logger.warning("LLM provider '%s' failed: %s", provider, exc)
                errors.append(f"{provider}: {exc}")

        raise ProviderUnavailableError(f"All configured LLM providers failed ({'; '.join(errors)}).")

    def complete_brain_task(self, *, system_prompt: str, user_prompt: str) -> dict[str, Any]:
        """Run lightweight Project Brain compression or Q&A using BRAIN_MODEL."""
        brain_model = getattr(settings, "BRAIN_MODEL", "claude-haiku-5-5")
        return self.complete(
            system_prompt=system_prompt,
            user_prompt=user_prompt,
            provider_order=["claude", "openai", "gemini"],
            model_override=brain_model,
            expect_json=False,
        )

    def _call_claude(self, system_prompt: str, user_prompt: str, model_override: str | None) -> str:
        api_key = getattr(settings, "ANTHROPIC_API_KEY", "")
        if not api_key:
            raise ProviderUnavailableError("ANTHROPIC_API_KEY not configured.")
        model = model_override or getattr(settings, "CLAUDE_MODEL", "claude-sonnet-5-5")
        with httpx.Client(timeout=self.timeout) as client:
            resp = client.post(
                "https://api.anthropic.com/v1/messages",
                headers={
                    "x-api-key": api_key,
                    "anthropic-version": "2023-06-01",
                    "content-type": "application/json",
                },
                json={
                    "model": model,
                    "max_tokens": 4096,
                    "system": system_prompt,
                    "messages": [{"role": "user", "content": user_prompt}],
                },
            )
            resp.raise_for_status()
            data = resp.json()
        blocks = data.get("content") or []
        return "\n".join(b.get("text", "") for b in blocks if b.get("type") == "text").strip()

    def _call_openai(self, system_prompt: str, user_prompt: str, model_override: str | None) -> str:
        api_key = getattr(settings, "OPENAI_API_KEY", "")
        if not api_key:
            raise ProviderUnavailableError("OPENAI_API_KEY not configured.")
        model = model_override if (model_override and "gpt" in model_override) else getattr(settings, "OPENAI_MODEL", "gpt-4o")
        with httpx.Client(timeout=self.timeout) as client:
            resp = client.post(
                "https://api.openai.com/v1/chat/completions",
                headers={"Authorization": f"Bearer {api_key}"},
                json={
                    "model": model,
                    "messages": [
                        {"role": "system", "content": system_prompt},
                        {"role": "user", "content": user_prompt},
                    ],
                },
            )
            resp.raise_for_status()
            data = resp.json()
        return data["choices"][0]["message"]["content"].strip()

    def _call_gemini(self, system_prompt: str, user_prompt: str, model_override: str | None) -> str:
        api_key = getattr(settings, "GEMINI_API_KEY", "")
        if not api_key:
            raise ProviderUnavailableError("GEMINI_API_KEY not configured.")
        model = model_override if (model_override and "gemini" in model_override) else getattr(settings, "GEMINI_MODEL", "gemini-2.5-flash")
        url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
        with httpx.Client(timeout=self.timeout) as client:
            resp = client.post(
                url,
                params={"key": api_key},
                json={
                    "systemInstruction": {"parts": [{"text": system_prompt}]},
                    "contents": [{"parts": [{"text": user_prompt}]}],
                },
            )
            resp.raise_for_status()
            data = resp.json()
        candidates = data.get("candidates") or []
        parts = candidates[0]["content"]["parts"] if candidates else []
        return "\n".join(p.get("text", "") for p in parts).strip()

    @staticmethod
    def _parse_json(text: str) -> dict[str, Any]:
        cleaned = text.strip()
        if cleaned.startswith("```"):
            lines = cleaned.splitlines()
            if lines and lines[0].startswith("```"):
                lines = lines[1:]
            if lines and lines[-1].strip() == "```":
                lines = lines[:-1]
            cleaned = "\n".join(lines).strip()
        return json.loads(cleaned)
