"""GitHub Contents API adapter with strict repository & path validation."""

from __future__ import annotations

import base64
from typing import Any

import httpx

from core.exceptions import ProviderUnavailableError
from core.validators import validate_github_path, validate_github_repo


class GitHubAdapter:
    API_BASE = "https://api.github.com"

    def __init__(self, timeout: float = 20.0) -> None:
        self.timeout = timeout

    def commit_markdown(
        self,
        *,
        access_token: str,
        repo: str,
        branch: str,
        file_path: str,
        markdown_content: str,
        commit_message: str,
    ) -> dict[str, Any]:
        clean_repo = validate_github_repo(repo)
        clean_path = validate_github_path(file_path)
        url = f"{self.API_BASE}/repos/{clean_repo}/contents/{clean_path}"
        headers = {
            "Authorization": f"Bearer {access_token}",
            "Accept": "application/vnd.github+json",
            "X-GitHub-Api-Version": "2022-11-28",
        }

        try:
            with httpx.Client(timeout=self.timeout) as client:
                existing_sha = None
                get_resp = client.get(url, headers=headers, params={"ref": branch})
                if get_resp.status_code == 200:
                    existing_sha = get_resp.json().get("sha")

                body: dict[str, Any] = {
                    "message": commit_message,
                    "content": base64.b64encode(markdown_content.encode("utf-8")).decode("ascii"),
                    "branch": branch,
                }
                if existing_sha:
                    body["sha"] = existing_sha

                put_resp = client.put(url, headers=headers, json=body)
                put_resp.raise_for_status()
                data = put_resp.json()
        except httpx.HTTPError as exc:
            raise ProviderUnavailableError(f"GitHub publishing failed: {exc}") from exc

        content_meta = data.get("content") or {}
        commit_meta = data.get("commit") or {}
        return {
            "status_code": put_resp.status_code,
            "external_url": content_meta.get("html_url", ""),
            "commit_sha": commit_meta.get("sha", ""),
        }
