"""Multi-search deep research aggregator (10-12 queries, 4 at a time, min 5 hits)."""

from __future__ import annotations

import json
from collections import Counter
from concurrent.futures import ThreadPoolExecutor, as_completed
from typing import Any
from urllib.parse import urlsplit


from core.exceptions import ProviderUnavailableError
from integrations.providers.serp import SearloSERPAdapter
from research.models import OpportunityLabel, ResearchKind, ResearchRecord
from research.services.keywords import _make_cache_key

QUERY_TEMPLATES = (
    "{kw}",
    "{kw} questions",
    "{kw} related searches",
    "{kw} guide",
    "how to {kw}",
    "{kw} versus",
    "{kw} mistakes",
    "{kw} examples",
    "{kw} checklist",
    "{kw} cost",
    "{kw} tips",
)


def run_deep_research(
    *,
    user,
    project,
    keyword: str,
    country: str = "us",
    language: str = "en",
    serp_adapter: SearloSERPAdapter | None = None,
) -> ResearchRecord:
    adapter = serp_adapter or SearloSERPAdapter()
    queries = [tpl.format(kw=keyword.strip()) for tpl in QUERY_TEMPLATES]

    successful_results: list[dict[str, Any]] = []
    errors: list[str] = []

    with ThreadPoolExecutor(max_workers=4) as pool:
        futures = {
            pool.submit(adapter.search, query=q, country=country, language=language): q for q in queries
        }
        for future in as_completed(futures):
            try:
                res = future.result()
                if res and (
                    res.get("organic") or res.get("people_also_ask") or res.get("related_searches")
                ):
                    successful_results.append(res)
            except Exception as exc:
                errors.append(str(exc))

    if len(successful_results) < 5:
        raise ProviderUnavailableError(
            f"Deep research requires at least 5 successful search responses (got {len(successful_results)})."
        )

    domain_counts: Counter[str] = Counter()
    questions: list[str] = []
    related_topics: list[str] = []
    titles: list[str] = []
    sources: list[dict[str, str]] = []

    for res in successful_results:
        for org in res.get("organic") or []:
            link = org.get("link") or org.get("url") or ""
            title = org.get("title") or ""
            snippet = org.get("snippet") or ""
            if link:
                host = urlsplit(link).netloc.lower()
                if host:
                    domain_counts[host] += 1
                sources.append({"title": title, "url": link, "snippet": snippet})
            if title and title not in titles:
                titles.append(title)

        for paa in res.get("people_also_ask") or []:
            q_text = paa.get("question") if isinstance(paa, dict) else str(paa)
            if q_text and q_text not in questions:
                questions.append(q_text)

        for rel in res.get("related_searches") or []:
            r_text = rel.get("query") if isinstance(rel, dict) else str(rel)
            if r_text and r_text not in related_topics:
                related_topics.append(r_text)

    summary_pack = {
        "queries_run": len(queries),
        "queries_succeeded": len(successful_results),
        "recurring_rival_domains": [
            {"domain": dom, "count": cnt} for dom, cnt in domain_counts.most_common(15)
        ],
        "questions": questions[:25],
        "related_topics": related_topics[:25],
        "rival_titles": titles[:25],
        "sources": sources[:30],
    }

    record = ResearchRecord.objects.create(
        user=user,
        project=project,
        kind=ResearchKind.DEEP_RESEARCH,
        seed_keyword=keyword.strip(),
        country=country.lower(),
        language=language.lower(),
        provider_used="searlo_serp",
        cache_key=_make_cache_key(ResearchKind.DEEP_RESEARCH, keyword, country, language),
        opportunity_label=OpportunityLabel.STANDARD,
        data=summary_pack,
    )

    from brain.services import safe_record_brain_event

    safe_record_brain_event(
        user=user,
        project=project,
        kind="research",
        title=f"Deep research pack for '{keyword}'",
        content=json.dumps(
            {
                "questions": questions[:10],
                "rival_domains": [d["domain"] for d in summary_pack["recurring_rival_domains"][:5]],
                "related_topics": related_topics[:10],
            }
        ),
        source_ref=str(record.id),
    )
    return record
