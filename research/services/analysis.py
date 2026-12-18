"""Competitor analysis, GEO AI-search audit, content briefs, and topic ideas."""

from __future__ import annotations


from integrations.providers.llm import LLMRouterAdapter
from integrations.providers.serp import SearloSERPAdapter
from research.models import OpportunityLabel, ResearchKind, ResearchRecord
from research.services.keywords import _make_cache_key


def analyze_competitors(*, user, project, keyword: str, country: str = "us", language: str = "en") -> ResearchRecord:
    serp = SearloSERPAdapter().search(query=keyword, country=country, language=language)
    organic = serp.get("organic") or []
    competitors = [
        {
            "position": idx + 1,
            "title": item.get("title", ""),
            "url": item.get("link") or item.get("url", ""),
            "snippet": item.get("snippet", ""),
        }
        for idx, item in enumerate(organic[:10])
    ]
    return ResearchRecord.objects.create(
        user=user,
        project=project,
        kind=ResearchKind.COMPETITOR,
        seed_keyword=keyword,
        country=country,
        language=language,
        provider_used="searlo_serp",
        cache_key=_make_cache_key(ResearchKind.COMPETITOR, keyword, country, language),
        opportunity_label=OpportunityLabel.STANDARD,
        data={"competitors": competitors, "people_also_ask": serp.get("people_also_ask", [])},
    )


def run_geo_audit(*, user, project, topic: str, brand_name: str = "") -> ResearchRecord:
    """AI-search (GEO) visibility audit checking citation readiness and entity clarity."""
    brand = brand_name or project.name
    llm_res = LLMRouterAdapter().complete(
        system_prompt=(
            "You are an AI-Search (GEO) strategist. Return valid JSON with keys: "
            "visibility_score (0-100), citation_gaps (list), recommended_entities (list), action_items (list)."
        ),
        user_prompt=f"Evaluate GEO / AI-answer citation readiness for brand '{brand}' ({project.domain_url}) on topic '{topic}'.",
        expect_json=True,
    )
    return ResearchRecord.objects.create(
        user=user,
        project=project,
        kind=ResearchKind.GEO_AUDIT,
        seed_keyword=topic,
        provider_used=llm_res["provider"],
        cache_key=_make_cache_key(ResearchKind.GEO_AUDIT, topic, project.target_country, project.target_language),
        opportunity_label=OpportunityLabel.STANDARD,
        data=llm_res.get("json") or {"raw": llm_res["text"]},
    )


def generate_content_brief(*, user, project, keyword: str) -> ResearchRecord:
    llm_res = LLMRouterAdapter().complete(
        system_prompt=(
            "You are an SEO editorial director. Return JSON with keys: "
            "target_keyword, search_intent, recommended_headings (list), target_word_count, key_entities (list), internal_link_angles (list)."
        ),
        user_prompt=f"Build an editorial SEO content brief for '{keyword}' in niche '{project.niche}'.",
        expect_json=True,
    )
    return ResearchRecord.objects.create(
        user=user,
        project=project,
        kind=ResearchKind.BRIEF,
        seed_keyword=keyword,
        provider_used=llm_res["provider"],
        cache_key=_make_cache_key(ResearchKind.BRIEF, keyword, project.target_country, project.target_language),
        opportunity_label=OpportunityLabel.STANDARD,
        data=llm_res.get("json") or {"raw": llm_res["text"]},
    )


def generate_topic_ideas(*, user, project, seed: str) -> ResearchRecord:
    llm_res = LLMRouterAdapter().complete(
        system_prompt="Return JSON with key 'ideas': list of {title, keyword, search_intent, angle}.",
        user_prompt=f"Generate 8 high-intent SEO topic ideas around '{seed}' for niche '{project.niche}'.",
        expect_json=True,
    )
    return ResearchRecord.objects.create(
        user=user,
        project=project,
        kind=ResearchKind.IDEAS,
        seed_keyword=seed,
        provider_used=llm_res["provider"],
        cache_key=_make_cache_key(ResearchKind.IDEAS, seed, project.target_country, project.target_language),
        opportunity_label=OpportunityLabel.STANDARD,
        data=llm_res.get("json") or {"raw": llm_res["text"]},
    )
