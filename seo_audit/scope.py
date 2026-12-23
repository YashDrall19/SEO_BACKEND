"""Decide which observations are representative for site-level SEO checks."""

import re
from urllib.parse import urljoin, urlsplit

REPORT_VERSION = 4


def main_page_url(url: str) -> str:
    """Collapse page variants before discovery. Keep canonical and asset URLs intact."""
    return url.partition("#")[0].partition("?")[0]


class QueryRedirect(Exception):
    """Stop the HTTP client before it follows a parameterized page redirect."""

    def __init__(self, destination: str):
        self.destination = main_page_url(destination)
        super().__init__(self.destination)


def check_page_redirect(url: str) -> None:
    if urlsplit(url).query:
        raise QueryRedirect(url)


def url_key(url):
    parsed = urlsplit(url)
    if (
        parsed.scheme not in ("http", "https")
        or not parsed.hostname
        or parsed.username is not None
    ):
        raise ValueError("Invalid canonical URL")
    port = parsed.port or (443 if parsed.scheme == "https" else 80)
    return (parsed.scheme, parsed.hostname, port, parsed.path or "/", parsed.query)


def exclusion(url, canonical, noindex):
    if noindex:
        return "Noindex"
    if canonical:
        try:
            if url_key(urljoin(url, canonical)) != url_key(url):
                return "Canonical points elsewhere"
        except ValueError:
            # An unusable declaration is not evidence of a different preferred page.
            pass
    return ""


def page_exclusion(page):
    # Older workers could save query variants, including self-canonical ones.
    if main_page_url(page.url) != page.url:
        return "URL variant"
    if not 200 <= page.http_status < 300:
        return ""
    return exclusion(page.url, page.canonical_url, page.noindex)


# Use task-specific routes for client-rendered tools, including historical snapshots.
TASK_PATH = re.compile(
    r"/(?:games?/[^/]+|(?:typing|speed|keyboard)-test|(?:tools|calculators)/[^/]+|"
    r"(?:chapter|lesson|drill|exercise)[-/]\d+|(?:lessons|drills|exercises)/[^/]+)(?:/|$)",
    re.I,
)


def interactive(url, schema_types, soup=None):
    if TASK_PATH.search(urlsplit(url).path):
        return True
    if {"VideoGame", "Game", "WebApplication", "Quiz"}.intersection(schema_types):
        return True
    return bool(
        soup is not None
        and soup.select_one(
            'main canvas, [role="application"], [data-game], [data-interactive], '
            'form input[type="range"], form input[type="number"]'
        )
    )
