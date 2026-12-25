"""Read-only Google APIs. The target is a parameter, never an HTTP destination."""

import json
from datetime import datetime, timedelta
from urllib.parse import quote, urlsplit
from zoneinfo import ZoneInfo

import httpx
from django.conf import settings
from django.core.exceptions import ImproperlyConfigured, ValidationError
from django.db.models import F

from accounts.models import ADMIN_ROLES
from core.exceptions import ProviderUnavailableError
from core.security.encryption import EncryptionError
from seo_audit.diagnostics import record
from seo_audit.pagespeed_evidence import evidence
from tracking import services
from tracking.models import GoogleConnection

SITES = "https://www.googleapis.com/webmasters/v3/sites"
INSPECT = "https://searchconsole.googleapis.com/v1/urlInspection/index:inspect"
PAGESPEED = "https://www.googleapis.com/pagespeedonline/v5/runPagespeed"
GRANTED = {"siteOwner", "siteFullUser", "siteRestrictedUser"}
CATEGORIES = ("performance", "seo", "accessibility", "best-practices")


class GoogleError(Exception):
    """Only fixed descriptions may reach the private diagnostic record."""

    def __init__(self, message, code="request_failed", *, retry_after=None):
        self.code = code
        self.retry_after = retry_after
        super().__init__(message)


class _Unauthorized(GoogleError):
    """An expired bearer token may be renewed once."""


def _retry_delay(response):
    # Don't retry early if Google requires a long wait or specifies an absolute date.
    delay = response.headers.get("Retry-After")
    if delay is None:
        return 10 if response.status_code == 429 else 3
    if delay.isdecimal() and len(delay) <= 2 and int(delay) <= 30:
        return max(1, int(delay))
    return None


def _request(client, endpoint, headers, *, body=None, params=None, timeout=25):
    try:
        with client.stream(
            "POST" if body is not None else "GET",
            endpoint,
            headers=headers,
            params=params,
            json=body,
            timeout=timeout,
        ) as response:
            if response.status_code == 429:
                raise GoogleError(
                    "Google quota reached. Retry later or check the project quota.",
                    retry_after=_retry_delay(response),
                )
            if response.status_code == 401 and endpoint != PAGESPEED:
                raise _Unauthorized("Reconnect Search Console and run the audit again.")
            if response.status_code in (401, 403):
                raise GoogleError(
                    "Google denied access. Check API enablement and permissions."
                )
            if response.status_code == 400:
                raise GoogleError(
                    "Google rejected the request. Check the URL and API settings."
                )
            if not response.is_success:
                raise GoogleError(
                    f"Google returned HTTP {response.status_code}. Retry later.",
                    retry_after=_retry_delay(response)
                    if response.status_code in (408, 500, 502, 503, 504)
                    else None,
                )
            content = bytearray()
            for chunk in response.iter_bytes():
                if len(content) + len(chunk) > 24 * 1024 * 1024:
                    raise GoogleError("Google returned an oversized response.")
                content.extend(chunk)
        payload = json.loads(content)
        if not isinstance(payload, dict) or "error" in payload:
            raise GoogleError("Google did not return a usable response.")
        return payload
    except httpx.TimeoutException as exc:
        raise GoogleError(
            "Google request timed out.", "timeout", retry_after=3
        ) from exc
    except (httpx.HTTPError, ValueError) as exc:
        raise GoogleError(
            "The Google request failed. Retry later.",
            retry_after=3 if isinstance(exc, httpx.TransportError) else None,
        ) from exc


class _SearchSession:
    def __init__(self, client, connection):
        self.client = client
        self.connection = connection
        self.token = self._token()
        self.retried = False

    def _token(self, **kwargs):
        try:
            return services.connection_access_token(self.connection, **kwargs)
        except (
            ProviderUnavailableError,
            ImproperlyConfigured,
            EncryptionError,
            httpx.HTTPError,
            ValueError,
            KeyError,
            ValidationError,
        ):
            raise GoogleError(
                "Could not authorize Search Console. Reconnect the project and run again."
            ) from None

    def request(self, endpoint, **kwargs):
        while True:
            try:
                return _request(
                    self.client,
                    endpoint,
                    {"Authorization": f"Bearer {self.token}"},
                    **kwargs,
                )
            except _Unauthorized:
                if self.retried:
                    raise
                self.retried = True
                self.token = self._token(rejected_token=self.token)


def _covers(url, site):
    if not isinstance(site, str) or not site:
        return False
    try:
        target = urlsplit(url)
        if site.startswith("sc-domain:"):
            domain = site.removeprefix("sc-domain:").lower()
            return bool(
                domain
                and target.hostname
                and (
                    target.hostname == domain or target.hostname.endswith("." + domain)
                )
            )
        prefix = urlsplit(site)
        return (
            prefix.scheme in ("http", "https")
            and prefix.scheme == target.scheme
            and prefix.netloc.lower() == target.netloc.lower()
            and target.path.startswith(prefix.path or "/")
        )
    except ValueError:
        return False


def _connections(url):
    candidates = (
        GoogleConnection.objects.filter(
            enquiry_audits=True,
            user__is_active=True,
            user__is_staff=True,
            user__is_email_verified=True,
            user__deleted_at__isnull=True,
            user__role__in=ADMIN_ROLES,
            project__is_active=True,
            project__owner_id=F("user_id"),
        )
        .select_related("project")
        .order_by("-updated_at", "pk")
    )
    matches = []
    for conn in candidates:
        project_url = conn.project.domain_url
        bound = conn.site_property or project_url
        if not _covers(url, bound) or not _covers(url, project_url):
            continue
        matches.append(conn)
    return sorted(matches, key=lambda c: len(c.project.domain_url), reverse=True)


def matching_property(url, entries):
    """Prefer the most specific granted URL prefix, then the closest domain."""
    matches = []
    for entry in entries:
        if not isinstance(entry, dict) or entry.get("permissionLevel") not in GRANTED:
            continue
        site = entry.get("siteUrl")
        if _covers(url, site):
            matches.append((not site.startswith("sc-domain:"), len(site), site))
    return max(matches)[2] if matches else None


def search_console(client, url, details):
    error = GoogleError("No authorized admin connection for this URL.", "no_connection")
    for conn in _connections(url):
        try:
            session = _SearchSession(client, conn)
            sites = session.request(SITES)
            entries = sites.get("siteEntry") or []
            # By default the stored URL is the project's URL, an input to discovery.
            # Respect a separately pinned Search Console property exactly.
            if conn.site_property and conn.site_property != conn.project.domain_url:
                entries = [
                    e
                    for e in entries
                    if isinstance(e, dict) and e.get("siteUrl") == conn.site_property
                ]
            site = matching_property(url, entries)
        except GoogleError as exc:
            error = exc
            continue
        if site:
            return _collect_search_data(session, url, site, details)
        error = GoogleError(
            "The connected Google account has no access to a matching Search Console property.",
            "property_denied",
        )
    raise error


def _collect_search_data(session, url, site, details):
    end = datetime.now(ZoneInfo("America/Los_Angeles")).date() - timedelta(days=3)
    dates = {
        "startDate": (end - timedelta(days=27)).isoformat(),
        "endDate": end.isoformat(),
    }
    result = {}
    try:
        inspection = session.request(
            INSPECT,
            body={
                "siteUrl": site,
                "inspectionUrl": url,
                "languageCode": "en-US",
            },
        )
        if (
            not isinstance(
                inspection.get("inspectionResult", {}).get("indexStatusResult"), dict
            )
            or not inspection["inspectionResult"]["indexStatusResult"]
        ):
            raise GoogleError("Google returned no index status for this URL.")
        result["inspection"] = inspection["inspectionResult"]
    except Exception as exc:  # noqa: BLE001 - independent Google subrequests
        record(
            details,
            "search_console",
            "inspection_failed",
            str(exc)
            if isinstance(exc, GoogleError)
            else "Invalid inspection response.",
            part="inspection",
        )

    endpoint = f"{SITES}/{quote(site, safe='')}/searchAnalytics/query"
    for name, dimensions in (
        ("totals", []),
        ("devices", ["device"]),
        ("queries", ["query"]),
        ("pages", ["page"]),
    ):
        body = {**dates, "type": "web", "dimensions": dimensions, "rowLimit": 10}
        if name == "pages":
            body["dimensionFilterGroups"] = [
                {
                    "filters": [
                        {
                            "dimension": "page",
                            "operator": "excludingRegex",
                            "expression": "[?#]",
                        }
                    ]
                }
            ]
        try:
            rows = session.request(endpoint, body=body).get("rows", [])
            if not isinstance(rows, list) or any(
                not isinstance(row, dict)
                or not isinstance(row.get("keys", []), list)
                or not all(isinstance(key, str) for key in row.get("keys", []))
                or any(
                    field in row and not isinstance(row[field], (int, float))
                    for field in ("clicks", "impressions", "ctr", "position")
                )
                for row in rows
            ):
                raise GoogleError("Invalid analytics response.")
            result[name] = rows
        except Exception as exc:  # noqa: BLE001 - independent Google subrequests
            record(
                details,
                "search_console",
                "analytics_failed",
                str(exc)
                if isinstance(exc, GoogleError)
                else "Invalid analytics response.",
                part=name,
            )
    return {"property": site, **dates, **result} if result else {}


def pagespeed(client, url, strategy, *, timeout=180):
    key = settings.GOOGLE_PAGESPEED_API_KEY
    payload = _request(
        client,
        PAGESPEED,
        {"X-Goog-Api-Key": key} if key else {},
        timeout=httpx.Timeout(timeout, connect=15),
        params={
            "url": url,
            "strategy": strategy,
            "category": list(CATEGORIES),
            "locale": "en",
        },
    )
    lighthouse = payload.get("lighthouseResult") or {}
    if (lighthouse.get("runtimeError") or {}).get("code") not in (None, "", "NO_ERROR"):
        raise GoogleError(
            "Lighthouse could not load or measure the submitted page.", "runtime_error"
        )
    categories = lighthouse.get("categories") or {}
    if not any(
        isinstance(categories.get(k, {}).get("score"), (int, float)) for k in CATEGORIES
    ):
        raise GoogleError("PageSpeed returned no Lighthouse scores.")
    # Store measurements and diagnostics, omitting screenshots, traces and HTML dumps.
    keys = (
        "id",
        "title",
        "description",
        "score",
        "scoreDisplayMode",
        "numericValue",
        "numericUnit",
        "displayValue",
        "explanation",
        "warnings",
        "errorMessage",
    )
    compact = {
        k: lighthouse[k]
        for k in (
            "requestedUrl",
            "finalUrl",
            "fetchTime",
            "lighthouseVersion",
            "runWarnings",
            "warnings",
            "categories",
        )
        if k in lighthouse
    }
    performance = {
        ref["id"]
        for ref in (categories.get("performance") or {}).get("auditRefs", [])
        if ref.get("id") and ref.get("group") != "hidden"
    }
    compact["audits"] = {}
    for name, audit in lighthouse.get("audits", {}).items():
        if not isinstance(audit, dict):
            continue
        item = {k: audit[k] for k in keys if k in audit}
        if (
            name in performance
            or name.endswith("-insight")
            or name == "resource-summary"
        ):
            item.update(evidence(audit))
        compact["audits"][name] = item
    return {
        **{
            k: payload[k]
            for k in (
                "id",
                "analysisUTCTimestamp",
                "warnings",
                "loadingExperience",
                "originLoadingExperience",
            )
            if k in payload
        },
        "lighthouseResult": compact,
    }
