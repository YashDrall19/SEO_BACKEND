"""Keyword discovery with provider fallback chain, seed resolution, and caching."""

from __future__ import annotations

import hashlib
import json
from datetime import timedelta
from typing import Any

from django.utils import timezone
from rest_framework import exceptions

from core.exceptions import ProviderDisabledError, ProviderUnavailableError
from integrations.providers.dataforseo import DataForSEOAdapter
from integrations.providers.semrush import SemrushAdapter
from integrations.providers.serp import SearloSERPAdapter
from integrations.providers.ubersuggest import UbersuggestAdapter
from research.models import OpportunityLabel, ResearchKind, ResearchRecord
from research.services.scoring import enrich_keyword_candidates
from seo_audit.models import CrawledPage


def resolve_seed_keyword(*, project, explicit_topic: str = "") -> str:
    """Use explicit topic/title, else first crawled page title, else project niche."""
    if explicit_topic and explicit_topic.strip():
        return explicit_topic.strip()
    first_page = (
        CrawledPage.objects.filter(crawl__project=project)
        .exclude(title="")
        .order_by("created_at")
        .first()
    )
    if first_page and first_page.title:
        return first_page.title.strip()
    if project.niche and project.niche.strip():
        return project.niche.strip()
    raise exceptions.ValidationError(
        {"topic": "Provide a keyword/topic, run a website crawl first, or set a project niche."}
    )


def _make_cache_key(kind: str, seed: str, country: str, language: str) -> str:
    raw = f"{kind}:{seed.lower()}:{country.lower()}:{language.lower()}"
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def discover_keywords(
    *,
    user,
    project,
    topic: str = "",
    country: str | None = None,
    language: str | None = None,
    use_cache: bool = True,
) -> ResearchRecord:
    seed = resolve_seed_keyword(project=project, explicit_topic=topic)
    target_country = (country or project.target_country or "us").lower()
    target_language = (language or project.target_language or "en").lower()
    cache_key = _make_cache_key(ResearchKind.KEYWORDS, seed, target_country, target_language)

    if use_cache:
        cached = (
            ResearchRecord.objects.filter(
                project=project,
                kind=ResearchKind.KEYWORDS,
                cache_key=cache_key,
                expires_at__gt=timezone.now(),
            )
            .order_by("-created_at")
            .first()
        )
        if cached:
            return cached

    candidates: list[dict[str, Any]] = []
    provider_used = ""
    fallback_errors: list[str] = []

    # 1. Semrush
    try:
        candidates = SemrushAdapter().fetch_keywords(seed_keyword=seed, country=target_country)
        if candidates:
            provider_used = "semrush"
    except ProviderUnavailableError as exc:
        fallback_errors.append(f"Semrush: {exc.default_code}")

    # 2. Ubersuggest (disabled stub until API specs/key are provided)
    if not candidates:
        try:
            candidates = UbersuggestAdapter().fetch_keywords(seed_keyword=seed, country=target_country)
            if candidates:
                provider_used = "ubersuggest"
        except ProviderDisabledError as exc:
            fallback_errors.append(f"Ubersuggest: {exc.default_code}")

    # 3. DataForSEO
    if not candidates:
        try:
            candidates = DataForSEOAdapter().fetch_keywords(seed_keyword=seed, language=target_language)
            if candidates:
                provider_used = "dataforseo"
        except ProviderUnavailableError as exc:
            fallback_errors.append(f"DataForSEO: {exc.default_code}")

    # 4. Unscored SERP candidates
    if not candidates:
        try:
            serp_data = SearloSERPAdapter().search(query=seed, country=target_country, language=target_language)
            serp_terms: list[str] = [seed]
            for q in serp_data.get("people_also_ask") or []:
                text = q.get("question") if isinstance(q, dict) else str(q)
                if text:
                    serp_terms.append(text)
            for rel in serp_data.get("related_searches") or []:
                text = rel.get("query") if isinstance(rel, dict) else str(rel)
                if text:
                    serp_terms.append(text)
            seen = set()
            for term in serp_terms:
                clean = term.strip()
                if clean and clean.lower() not in seen:
                    seen.add(clean.lower())
                    candidates.append(
                        {
                            "keyword": clean,
                            "kind": "serp_candidate",
                            "search_volume": None,
                            "kd": None,
                            "cpc": None,
                            "provider": "serp",
                        }
                    )
            provider_used = "serp_candidates"
        except ProviderUnavailableError as exc:
            fallback_errors.append(f"SERP: {exc.default_code}")

    if not candidates:
        raise ProviderUnavailableError(
            f"All keyword providers failed or are unconfigured ({'; '.join(fallback_errors)})."
        )

    enriched = enrich_keyword_candidates(candidates)
    top = enriched[0]

    record = ResearchRecord.objects.create(
        user=user,
        project=project,
        kind=ResearchKind.KEYWORDS,
        seed_keyword=seed,
        country=target_country,
        language=target_language,
        provider_used=provider_used,
        cache_key=cache_key,
        opportunity_score=top.get("opportunity_score"),
        opportunity_label=top.get("opportunity_label", OpportunityLabel.NEEDS_METRICS),
        data={"candidates": enriched, "fallback_notes": fallback_errors},
        expires_at=timezone.now() + timedelta(hours=24),
    )

    from brain.services import safe_record_brain_event

    safe_record_brain_event(
        user=user,
        project=project,
        kind="keywords",
        title=f"Keyword discovery for '{seed}' via {provider_used}",
        content=json.dumps({"seed": seed, "top_keywords": [c["keyword"] for c in enriched[:6]]}),
        source_ref=str(record.id),
    )
    return record
