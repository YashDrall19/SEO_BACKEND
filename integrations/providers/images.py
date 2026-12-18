"""Image generation adapter (OpenAI primary, Google Imagen fallback)."""

from __future__ import annotations

import base64
import uuid
from pathlib import Path

import httpx
from django.conf import settings

from core.exceptions import ProviderUnavailableError

REALISM_SUFFIX = "candid photograph, natural lighting, authentic texture, no text, no watermarks, no logos"


class ImageGenerationAdapter:
    def __init__(self, timeout: float = 60.0) -> None:
        self.timeout = timeout

    def generate_and_save(self, *, brief: str, project_id: str) -> dict[str, str]:
        prompt = f"{brief.strip()}. {REALISM_SUFFIX}"
        raw_bytes, provider = self._generate_bytes(prompt)

        rel_dir = Path("generated_images") / str(project_id)
        out_dir = Path(settings.MEDIA_ROOT) / rel_dir
        out_dir.mkdir(parents=True, exist_ok=True)
        filename = f"{uuid.uuid4().hex}.png"
        file_path = out_dir / filename
        # Write raw bytes unmodified to preserve provenance metadata
        file_path.write_bytes(raw_bytes)

        return {
            "provider": provider,
            "relative_path": str(rel_dir / filename),
            "url": f"{settings.MEDIA_URL}{rel_dir / filename}",
        }

    def _generate_bytes(self, prompt: str) -> tuple[bytes, str]:
        openai_key = getattr(settings, "OPENAI_API_KEY", "")
        if openai_key:
            try:
                model = getattr(settings, "OPENAI_IMAGE_MODEL", "gpt-image-1")
                with httpx.Client(timeout=self.timeout) as client:
                    resp = client.post(
                        "https://api.openai.com/v1/images/generations",
                        headers={"Authorization": f"Bearer {openai_key}"},
                        json={"model": model, "prompt": prompt, "size": "1024x1024", "response_format": "b64_json"},
                    )
                    resp.raise_for_status()
                    b64 = resp.json()["data"][0]["b64_json"]
                    return base64.b64decode(b64), "openai"
            except Exception:
                pass

        gemini_key = getattr(settings, "GEMINI_API_KEY", "")
        if gemini_key:
            imagen_model = getattr(settings, "IMAGEN_MODEL", "imagen-3.0-generate-002")
            url = f"https://generativelanguage.googleapis.com/v1beta/models/{imagen_model}:predict"
            try:
                with httpx.Client(timeout=self.timeout) as client:
                    resp = client.post(
                        url,
                        params={"key": gemini_key},
                        json={"instances": [{"prompt": prompt}], "parameters": {"sampleCount": 1}},
                    )
                    resp.raise_for_status()
                    b64 = resp.json()["predictions"][0]["bytesBase64Encoded"]
                    return base64.b64decode(b64), "imagen"
            except Exception as exc:
                raise ProviderUnavailableError(f"Imagen fallback failed: {exc}") from exc

        raise ProviderUnavailableError("No image generation provider credentials configured.")
