import pytest

from core.exceptions import ProviderUnavailableError
from research.models import OpportunityLabel
from research.services import discover_keywords, run_deep_research, score_keyword_opportunity


def test_opportunity_scoring_never_invents_missing_metrics():
    score, label = score_keyword_opportunity(search_volume=None, kd=20, cpc=1.5)
    assert score is None
    assert label == OpportunityLabel.NEEDS_METRICS

    low_score, low_label = score_keyword_opportunity(search_volume=500, kd=20, cpc=0.4)
    assert low_score is not None and 0 <= low_score <= 100
    assert low_label == OpportunityLabel.LOW_COMP_HIGH_OPP


@pytest.mark.django_db
def test_keyword_fallback_chain_skips_disabled_ubersuggest_to_serp(user_factory, project_factory, monkeypatch):
    user = user_factory(email="kw@example.com")
    project = project_factory(user, niche="ai seo")

    # Semrush & DataForSEO unavailable -> Ubersuggest disabled -> Searlo SERP fallback
    monkeypatch.setattr(
        "integrations.providers.semrush.SemrushAdapter.fetch_keywords",
        lambda self, **kw: (_ for _ in ()).throw(ProviderUnavailableError("no semrush key")),
    )
    monkeypatch.setattr(
        "integrations.providers.dataforseo.DataForSEOAdapter.fetch_keywords",
        lambda self, **kw: (_ for _ in ()).throw(ProviderUnavailableError("no dfs creds")),
    )
    monkeypatch.setattr(
        "integrations.providers.serp.SearloSERPAdapter.search",
        lambda self, **kw: {
            "query": kw["query"],
            "organic": [],
            "people_also_ask": [{"question": "How does ai seo work?"}],
            "related_searches": [{"query": "ai seo tools"}],
        },
    )

    rec = discover_keywords(user=user, project=project, topic="")
    assert rec.seed_keyword == "ai seo"
    assert rec.provider_used == "serp_candidates"
    assert rec.opportunity_score is None
    assert rec.opportunity_label == OpportunityLabel.NEEDS_METRICS


@pytest.mark.django_db
def test_deep_research_refuses_under_five_results(user_factory, project_factory, monkeypatch):
    user = user_factory(email="deep@example.com")
    project = project_factory(user)

    call_count = {"n": 0}

    def sparse_search(self, **kw):
        call_count["n"] += 1
        if call_count["n"] <= 3:
            return {"organic": [{"title": "Rival", "link": "https://rival.com/a", "snippet": "text"}]}
        return {"organic": [], "people_also_ask": [], "related_searches": []}

    monkeypatch.setattr("integrations.providers.serp.SearloSERPAdapter.search", sparse_search)

    with pytest.raises(ProviderUnavailableError):
        run_deep_research(user=user, project=project, keyword="b2b seo")
