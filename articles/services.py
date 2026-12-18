"""Article generation, hashing, HTML sanitization, versioning, quality checks, and refresh."""

from __future__ import annotations

import hashlib
import json
import re
from typing import Any

import bleach
import markdown as md_lib
from django.db import transaction
from django.db.models import Max, Q
from django.shortcuts import get_object_or_404
from django.utils.text import slugify

from articles.models import Article, ArticleStatus, ArticleVersion
from billing.models import CreditReason
from billing.services import adjust_credits
from brain.services import retrieve_relevant_entries, safe_record_brain_event
from core.security.ssrf import ssrf_safe_request
from integrations.providers.images import ImageGenerationAdapter
from integrations.providers.llm import LLMRouterAdapter
from research.services.deep_research import run_deep_research

ALLOWED_HTML_TAGS = list(bleach.sanitizer.ALLOWED_TAGS) + [
    "h1",
    "h2",
    "h3",
    "h4",
    "p",
    "pre",
    "code",
    "img",
    "table",
    "thead",
    "tbody",
    "tr",
    "th",
    "td",
    "hr",
    "br",
]
ALLOWED_HTML_ATTRS = {
    **bleach.sanitizer.ALLOWED_ATTRIBUTES,
    "a": ["href", "title", "rel"],
    "img": ["src", "alt", "title"],
}
OUTBOUND_LINK_RE = re.compile(r"\[([^\]]+)\]\((https?://[^)\s]+)\)")


def compute_article_content_hash(*, title: str, meta_description: str, body_markdown: str) -> str:
    """Compute canonical SHA-256 digest of title, meta description, and body."""
    canonical = json.dumps(
        {
            "title": title or "",
            "meta_description": meta_description or "",
            "body_markdown": body_markdown or "",
        },
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
    )
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def render_safe_html(body_markdown: str) -> str:
    raw_html = md_lib.markdown(body_markdown or "", extensions=["extra", "tables"])
    return bleach.clean(raw_html, tags=ALLOWED_HTML_TAGS, attributes=ALLOWED_HTML_ATTRS, strip=True)


def build_article_schema(article: Article) -> list[dict[str, Any]]:
    """Build BlogPosting and FAQPage JSON-LD schema markup at publish time."""
    schemas: list[dict[str, Any]] = [
        {
            "@context": "https://schema.org",
            "@type": "BlogPosting",
            "headline": article.title,
            "description": article.meta_description,
            "keywords": article.keyword,
        }
    ]
    if article.faq:
        faq_entities = []
        for item in article.faq:
            if isinstance(item, dict) and item.get("question") and item.get("answer"):
                faq_entities.append(
                    {
                        "@type": "Question",
                        "name": item["question"],
                        "acceptedAnswer": {"@type": "Answer", "text": item["answer"]},
                    }
                )
        if faq_entities:
            schemas.append(
                {
                    "@context": "https://schema.org",
                    "@type": "FAQPage",
                    "mainEntity": faq_entities,
                }
            )
    return schemas


def _next_version_number(article: Article) -> int:
    current = article.versions.aggregate(m=Max("version_number")).get("m") or 0
    return current + 1


def create_article_version(*, article: Article, created_by, note: str = "") -> ArticleVersion:
    return ArticleVersion.objects.create(
        article=article,
        version_number=_next_version_number(article),
        title=article.title,
        meta_description=article.meta_description,
        body_markdown=article.body_markdown,
        note=note[:255],
        created_by=created_by,
    )


def get_article_for_user(user, article_id) -> Article:
    qs = Article.objects.filter(
        Q(project__owner=user) | Q(project__memberships__user=user)
    ).distinct()
    return get_object_or_404(qs, id=article_id)


@transaction.atomic
def create_manual_article(
    *,
    user,
    project,
    keyword: str,
    title: str,
    meta_description: str = "",
    body_markdown: str = "",
    faq: list | None = None,
    key_takeaways: list | None = None,
    experience_notes: str = "",
) -> Article:
    article = Article.objects.create(
        user=user,
        project=project,
        keyword=keyword,
        title=title,
        slug=slugify(title)[:300],
        meta_description=meta_description,
        body_markdown=body_markdown,
        body_html=render_safe_html(body_markdown),
        faq=faq or [],
        key_takeaways=key_takeaways or [],
        experience_notes=experience_notes,
        status=ArticleStatus.PENDING_APPROVAL,
        approved_content_hash="",
    )
    create_article_version(article=article, created_by=user, note="Initial manual draft")
    return article


def generate_article_draft(
    *,
    user,
    project,
    keyword: str,
    country: str = "us",
    language: str = "en",
    generate_images: bool = False,
    metrics: dict[str, Any] | None = None,
    experience: str = "",
    research_record=None,
) -> Article:
    # Deduct 1 credit atomically before spending external API resources
    adjust_credits(
        user=user,
        delta=-1,
        reason=CreditReason.ARTICLE_DRAFT,
        reference_id=f"draft:{project.id}:{keyword[:40]}",
    )

    if research_record is None:
        research_record = run_deep_research(
            user=user,
            project=project,
            keyword=keyword,
            country=country,
            language=language,
        )

    brain_entries = retrieve_relevant_entries(user=user, project=project, query=keyword, limit=6)
    brain_context = "\n".join(
        f"- [{e.kind}] {e.title}: {e.content[:400]}" for e in brain_entries
    )
    past_rated = list(
        Article.objects.filter(project=project, rating__isnull=False)
        .order_by("-rating", "-created_at")[:3]
        .values("title", "keyword", "rating")
    )

    system_prompt = (
        "You are RankPilot's senior SEO writer. Return valid JSON ONLY with keys: "
        "title, meta_description, markdown_body, faq (list of {question, answer}), "
        "key_takeaways (list of strings), image_briefs (list of short scene prompts). "
        "Use the Project Brain memory and do not contradict it."
    )
    user_prompt = json.dumps(
        {
            "keyword": keyword,
            "country": country,
            "language": language,
            "metrics": metrics or {},
            "brand": {
                "name": project.name,
                "domain": project.domain_url,
                "niche": project.niche,
            },
            "first_hand_experience": experience,
            "research_summary": research_record.data,
            "project_brain_top_6": brain_context,
            "past_rated_articles": past_rated,
        }
    )

    llm_res = LLMRouterAdapter().complete(
        system_prompt=system_prompt,
        user_prompt=user_prompt,
        expect_json=True,
    )
    payload = llm_res.get("json") or {}
    title = (payload.get("title") or keyword.title())[:300]
    meta_desc = payload.get("meta_description") or ""
    body_md = payload.get("markdown_body") or llm_res.get("text", "")
    faq = payload.get("faq") or []
    takeaways = payload.get("key_takeaways") or []
    image_briefs = payload.get("image_briefs") or []

    generated_images: list[dict[str, str]] = []
    if generate_images and image_briefs:
        img_adapter = ImageGenerationAdapter()
        for brief in image_briefs[:2]:
            try:
                generated_images.append(
                    img_adapter.generate_and_save(brief=str(brief), project_id=str(project.id))
                )
            except Exception:
                continue

    with transaction.atomic():
        article = Article.objects.create(
            user=user,
            project=project,
            keyword=keyword,
            title=title,
            slug=slugify(title)[:300],
            meta_description=meta_desc,
            body_markdown=body_md,
            body_html=render_safe_html(body_md),
            faq=faq,
            key_takeaways=takeaways,
            image_briefs=image_briefs,
            generated_images=generated_images,
            experience_notes=experience,
            status=ArticleStatus.PENDING_APPROVAL,
            approved_content_hash="",
            writer_provider=llm_res["provider"],
            research_summary=research_record.data,
        )
        create_article_version(article=article, created_by=user, note="AI generated draft")

    safe_record_brain_event(
        user=user,
        project=project,
        kind="draft",
        title=f"Draft created: {article.title}",
        content=f"Keyword: {keyword}. Takeaways: {'; '.join(str(t) for t in takeaways[:4])}",
        source_ref=str(article.id),
    )
    return article


@transaction.atomic
def update_article_content(
    *,
    article: Article,
    actor,
    title: str | None = None,
    meta_description: str | None = None,
    body_markdown: str | None = None,
    faq: list | None = None,
    key_takeaways: list | None = None,
    experience_notes: str | None = None,
    note: str = "Updated article content",
) -> Article:
    """
    Update editable article fields, record version history, and invalidate any prior
    human approval whenever approved fields (title, meta_description, body_markdown) change.
    """
    content_changed = False
    if title is not None and title != article.title:
        article.title = title
        article.slug = slugify(title)[:300]
        content_changed = True
    if meta_description is not None and meta_description != article.meta_description:
        article.meta_description = meta_description
        content_changed = True
    if body_markdown is not None and body_markdown != article.body_markdown:
        article.body_markdown = body_markdown
        article.body_html = render_safe_html(body_markdown)
        content_changed = True
    if faq is not None:
        article.faq = faq
    if key_takeaways is not None:
        article.key_takeaways = key_takeaways
    if experience_notes is not None:
        article.experience_notes = experience_notes

    if content_changed:
        article.status = ArticleStatus.PENDING_APPROVAL
        article.approved_content_hash = ""
        article.approved_by = None
        article.approved_at = None

    article.save()
    create_article_version(article=article, created_by=actor, note=note)
    return article


@transaction.atomic
def restore_article_version(*, article: Article, version_id, actor) -> Article:
    article.refresh_from_db()
    version = get_object_or_404(ArticleVersion, id=version_id, article=article)
    restored = update_article_content(
        article=article,
        actor=actor,
        title=version.title,
        meta_description=version.meta_description,
        body_markdown=version.body_markdown,
        note=f"Restored from v{version.version_number}",
    )
    if restored.status != ArticleStatus.PENDING_APPROVAL or restored.approved_content_hash:
        restored.status = ArticleStatus.PENDING_APPROVAL
        restored.approved_content_hash = ""
        restored.approved_by = None
        restored.approved_at = None
        restored.save(
            update_fields=["status", "approved_content_hash", "approved_by", "approved_at", "updated_at"]
        )
    return restored


def run_article_quality_checks(*, article: Article, verify_links: bool = True) -> dict[str, Any]:
    """Verify outbound links (removing dead links), check SEO length signals, and score originality."""
    body = article.body_markdown or ""
    removed_links: list[dict[str, Any]] = []
    verified_links: list[str] = []

    if verify_links:
        def _replace_or_keep(match: re.Match) -> str:
            label, url = match.group(1), match.group(2)
            try:
                resp = ssrf_safe_request("GET", url, allow_http=True, allow_redirects=True, max_redirects=2, timeout=8)
                if resp.status_code >= 400:
                    removed_links.append({"url": url, "reason": f"HTTP {resp.status_code}"})
                    return label
                verified_links.append(url)
                return match.group(0)
            except Exception as exc:
                removed_links.append({"url": url, "reason": str(exc)[:120]})
                return label

        cleaned_body = OUTBOUND_LINK_RE.sub(_replace_or_keep, body)
        if cleaned_body != body:
            article.body_markdown = cleaned_body
            article.body_html = render_safe_html(cleaned_body)
            article.status = ArticleStatus.PENDING_APPROVAL
            article.approved_content_hash = ""

    # Simple 5-gram overlap originality check against stored research snippets
    body_words = re.findall(r"[a-z0-9]+", (article.body_markdown or "").lower())
    body_ngrams = {" ".join(body_words[i : i + 5]) for i in range(max(0, len(body_words) - 4))}
    rival_sources = (article.research_summary or {}).get("sources") or []
    rival_words: list[str] = []
    for src in rival_sources:
        rival_words.extend(re.findall(r"[a-z0-9]+", (src.get("snippet") or "").lower()))
    rival_ngrams = {" ".join(rival_words[i : i + 5]) for i in range(max(0, len(rival_words) - 4))}
    overlap_ratio = (len(body_ngrams & rival_ngrams) / len(body_ngrams)) if body_ngrams else 0.0
    originality_score = round((1.0 - overlap_ratio) * 100.0, 2)

    report = {
        "word_count": len(body_words),
        "title_length": len(article.title or ""),
        "meta_description_length": len(article.meta_description or ""),
        "verified_links_count": len(verified_links),
        "removed_dead_links": removed_links,
        "originality_score": originality_score,
        "has_experience_notes": bool((article.experience_notes or "").strip()),
    }
    article.quality_report = report
    article.save()
    return report


@transaction.atomic
def refresh_article(*, article: Article, user, new_questions: list[str] | None = None) -> Article:
    """Refresh an article with new questions and send it back through human approval."""
    questions = new_questions or (article.research_summary or {}).get("questions", [])[:5]
    llm_res = LLMRouterAdapter().complete(
        system_prompt=(
            "Refresh and expand this SEO article to address new reader questions. "
            "Return JSON with keys: title, meta_description, markdown_body, faq."
        ),
        user_prompt=json.dumps(
            {
                "current_title": article.title,
                "current_meta": article.meta_description,
                "current_markdown": article.body_markdown,
                "new_questions": questions,
            }
        ),
        expect_json=True,
    )
    payload = llm_res.get("json") or {}
    return update_article_content(
        article=article,
        actor=user,
        title=payload.get("title", article.title),
        meta_description=payload.get("meta_description", article.meta_description),
        body_markdown=payload.get("markdown_body", article.body_markdown),
        faq=payload.get("faq", article.faq),
        note="Refreshed article content (requires fresh approval)",
    )
