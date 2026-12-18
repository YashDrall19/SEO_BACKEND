"""Shared input validators."""

import re
from django.core.exceptions import ValidationError

GITHUB_PATH_SEGMENT_RE = re.compile(r"^[A-Za-z0-9._-]+$")
GITHUB_REPO_RE = re.compile(r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$")


def validate_phone_number(value: str) -> str:
    """Validate phone number contains 8 to 15 digits (optional leading +)."""
    if not value:
        return ""
    cleaned = re.sub(r"[\s\-()]+", "", value.strip())
    digits = cleaned[1:] if cleaned.startswith("+") else cleaned
    if not digits.isdigit() or not (8 <= len(digits) <= 15):
        raise ValidationError("Phone number must contain between 8 and 15 digits.")
    return cleaned


def validate_github_path(path: str) -> str:
    """Validate repository file path against path traversal and invalid characters."""
    if not path or not isinstance(path, str):
        raise ValidationError("GitHub file path cannot be empty.")
    if "\x00" in path or "\\" in path:
        raise ValidationError("Invalid characters in GitHub path.")
    normalized = path.strip()
    if normalized.startswith("/"):
        raise ValidationError("GitHub path must be relative, without a leading '/'.")
    segments = normalized.split("/")
    for seg in segments:
        if seg in ("", ".", "..") or not GITHUB_PATH_SEGMENT_RE.match(seg):
            raise ValidationError(f"Unsafe or invalid GitHub path segment: '{seg}'.")
    return normalized


def validate_github_repo(repo: str) -> str:
    """Validate owner/repository format."""
    if not repo or not GITHUB_REPO_RE.match(repo.strip()) or ".." in repo:
        raise ValidationError("GitHub repository must be in 'owner/repo' format.")
    return repo.strip()
