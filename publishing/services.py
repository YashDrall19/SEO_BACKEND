"""Approval state machine, SHA-256 content verification gate, and publishing adapters."""

from __future__ import annotations

import json
import secrets
from typing import Any

from django.core.exceptions import ValidationError as DjangoValidationError
from django.db import transaction
from django.db.models import Q
from django.shortcuts import get_object_or_404
from django.utils import timezone
from rest_framework import exceptions

from articles.models import Article, ArticleStatus
from articles.services import build_article_schema, compute_article_content_hash, render_safe_html
from brain.services import distill_approval_lesson, safe_record_brain_event
from core.exceptions import ConflictError
from core.security.audit import record_audit_event
from core.security.ssrf import SSRFProtectionError, validate_public_url
from core.validators import validate_github_path, validate_github_repo
from integrations.providers.github import GitHubAdapter
from integrations.providers.webhook import WebhookAdapter
from integrations.providers.wordpress import WordPressAdapter
from notifications.services import notify_article_approval_event, notify_publication_event
from publishing.models import (
    ApprovalAction,
    ApprovalEvent,
    PublicationLog,
    PublishTarget,
    PublishTargetKind,
)


def require_approval(article: Article) -> str:
    """
    Strictly enforce human approval integrity before publishing.
    Returns HTTP 409 Conflict if article is not approved or was edited after approval.
    """
    if article.status not in (ArticleStatus.APPROVED, ArticleStatus.PUBLISHED):
        raise ConflictError("Article must be human-approved before publishing.")

    if not article.approved_content_hash:
        raise ConflictError("Article has no recorded approval hash. Re-approval is required.")

    current_hash = compute_article_content_hash(
        title=article.title,
        meta_description=article.meta_description,
        body_markdown=article.body_markdown,
    )
    if current_hash != article.approved_content_hash:
        raise ConflictError(
            "Article content has changed since approval. Fresh human approval is required before publishing."
        )
    return current_hash


@transaction.atomic
def process_article_approval(
    *,
    article: Article,
    actor,
    action: str,
    note: str = "",
    request: Any = None,
) -> Article:
    current_hash = compute_article_content_hash(
        title=article.title,
        meta_description=article.meta_description,
        body_markdown=article.body_markdown,
    )

    if action == ApprovalAction.SUBMIT:
        article.status = ArticleStatus.SUBMITTED
        article.save(update_fields=["status", "updated_at"])
    elif action == ApprovalAction.APPROVE:
        article.status = ArticleStatus.APPROVED
        article.approved_content_hash = current_hash
        article.approved_by = actor
        article.approved_at = timezone.now()
        article.save(
            update_fields=["status", "approved_content_hash", "approved_by", "approved_at", "updated_at"]
        )
    elif action == ApprovalAction.REJECT:
        article.status = ArticleStatus.REJECTED
        article.approved_content_hash = ""
        article.approved_by = None
        article.approved_at = None
        article.save(
            update_fields=["status", "approved_content_hash", "approved_by", "approved_at", "updated_at"]
        )
    else:
        raise exceptions.ValidationError({"action": "Invalid approval action."})

    ApprovalEvent.objects.create(
        article=article,
        actor=actor,
        action=action,
        note=note,
        content_hash=current_hash,
    )

    record_audit_event(
        event_type=f"article.approval.{action}",
        actor=actor,
        project_id=article.project_id,
        resource_type="article",
        resource_id=article.id,
        request=request,
        metadata={"note": note, "content_hash": current_hash},
    )

    safe_record_brain_event(
        user=actor,
        project=article.project,
        kind="approval",
        title=f"Article {action}: {article.title}",
        content=note or f"Action '{action}' recorded on article.",
        source_ref=str(article.id),
    )
    if action in (ApprovalAction.APPROVE, ApprovalAction.REJECT) and note.strip():
        distill_approval_lesson(
            user=actor,
            project=article.project,
            action=action,
            note=note,
            article_title=article.title,
        )

    notify_article_approval_event(
        user=article.user,
        project_id=article.project_id,
        article_title=article.title,
        action=action,
    )
    return article


def create_publish_target(
    *,
    user,
    project,
    kind: str,
    name: str,
    config: dict[str, Any],
    secret: str = "",
    request: Any = None,
) -> tuple[PublishTarget, str | None]:
    """Create a publishing target with SSRF/path validation and Fernet-encrypted secret."""
    one_time_secret: str | None = None

    if kind == PublishTargetKind.WORDPRESS:
        site_url = (config.get("site_url") or "").strip()
        username = (config.get("username") or "").strip()
        if not site_url or not username or not secret:
            raise exceptions.ValidationError("WordPress target requires site_url, username, and app password.")
        try:
            validate_public_url(site_url, allow_http=False)
        except (SSRFProtectionError, DjangoValidationError) as exc:
            raise exceptions.ValidationError({"site_url": str(exc)})
        cleaned_config = {"site_url": site_url.rstrip("/"), "username": username}
        raw_secret = secret

    elif kind == PublishTargetKind.GITHUB:
        repo = validate_github_repo(config.get("repo", ""))
        branch = (config.get("branch") or "main").strip()
        base_path = config.get("base_path") or "content/posts"
        clean_base_path = validate_github_path(base_path)
        if not secret:
            raise exceptions.ValidationError({"secret": "GitHub access token is required."})
        cleaned_config = {"repo": repo, "branch": branch, "base_path": clean_base_path}
        raw_secret = secret

    elif kind == PublishTargetKind.WEBHOOK:
        webhook_url = (config.get("url") or "").strip()
        try:
            validate_public_url(webhook_url, allow_http=False)
        except (SSRFProtectionError, DjangoValidationError) as exc:
            raise exceptions.ValidationError({"url": str(exc)})
        cleaned_config = {"url": webhook_url}
        raw_secret = secret or secrets.token_urlsafe(32)
        one_time_secret = raw_secret

    else:
        raise exceptions.ValidationError({"kind": "Unsupported publish target kind."})

    target = PublishTarget(
        user=user,
        project=project,
        kind=kind,
        name=name.strip(),
        config=cleaned_config,
    )
    target.set_secret(raw_secret)
    target.save()

    record_audit_event(
        event_type="publishing.target_created",
        actor=user,
        project_id=project.id,
        resource_type="publish_target",
        resource_id=target.id,
        request=request,
        metadata={"kind": kind, "name": target.name},
    )
    return target, one_time_secret


def get_target_for_user(user, target_id) -> PublishTarget:
    qs = PublishTarget.objects.filter(
        Q(project__owner=user) | Q(project__memberships__user=user),
        is_active=True,
    ).distinct()
    return get_object_or_404(qs, id=target_id)


def publish_article_to_target(
    *,
    article: Article,
    target: PublishTarget,
    actor,
    wp_status: str = "draft",
    request: Any = None,
) -> PublicationLog:
    if target.project_id != article.project_id:
        raise exceptions.ValidationError("Publish target does not belong to the article's project.")

    content_hash = require_approval(article)
    schemas = build_article_schema(article)
    schema_script = (
        "\n".join(
            f'<script type="application/ld+json">{json.dumps(s)}</script>' for s in schemas
        )
        if schemas
        else ""
    )
    html_with_schema = f"{article.body_html or render_safe_html(article.body_markdown)}\n{schema_script}".strip()
    secret = target.get_secret()

    try:
        if target.kind == PublishTargetKind.WORDPRESS:
            res = WordPressAdapter().publish_post(
                site_url=target.config["site_url"],
                username=target.config["username"],
                app_password=secret,
                title=article.title,
                content_html=html_with_schema,
                slug=article.slug or "post",
                meta_description=article.meta_description,
                status=wp_status,
            )
            external_url = res.get("external_url", "")
            commit_sha = ""
            code = res.get("status_code")

        elif target.kind == PublishTargetKind.GITHUB:
            slug = article.slug or "post"
            base_path = target.config.get("base_path", "content/posts").strip("/")
            file_path = validate_github_path(f"{base_path}/{slug}.md")
            front_matter = (
                f"---\n"
                f'title: "{article.title.replace(chr(34), "")}"\n'
                f'description: "{article.meta_description.replace(chr(34), "")}"\n'
                f'slug: "{slug}"\n'
                f"---\n\n"
            )
            res = GitHubAdapter().commit_markdown(
                access_token=secret,
                repo=target.config["repo"],
                branch=target.config.get("branch", "main"),
                file_path=file_path,
                markdown_content=front_matter + (article.body_markdown or ""),
                commit_message=f"Publish article: {article.title[:80]}",
            )
            external_url = res.get("external_url", "")
            commit_sha = res.get("commit_sha", "")
            code = res.get("status_code")

        elif target.kind == PublishTargetKind.WEBHOOK:
            payload = {
                "article_id": str(article.id),
                "title": article.title,
                "slug": article.slug,
                "meta_description": article.meta_description,
                "markdown": article.body_markdown,
                "html": article.body_html or render_safe_html(article.body_markdown),
                "schema": schemas,
            }
            res = WebhookAdapter().send_article(
                url=target.config["url"],
                secret=secret,
                payload=payload,
            )
            external_url = target.config["url"]
            commit_sha = ""
            code = res.get("status_code")
        else:
            raise exceptions.ValidationError("Unsupported publishing destination.")

        article.status = ArticleStatus.PUBLISHED
        article.save(update_fields=["status", "updated_at"])

        log = PublicationLog.objects.create(
            article=article,
            target=target,
            actor=actor,
            destination_kind=target.kind,
            status="success",
            external_url=external_url,
            commit_sha=commit_sha,
            content_hash_snapshot=content_hash,
            response_code=code,
        )

        record_audit_event(
            event_type="article.published",
            actor=actor,
            project_id=article.project_id,
            resource_type="article",
            resource_id=article.id,
            request=request,
            metadata={"destination": target.kind, "target_id": str(target.id), "external_url": external_url},
        )
        safe_record_brain_event(
            user=actor,
            project=article.project,
            kind="publication",
            title=f"Published '{article.title}' to {target.kind}",
            content=f"Destination: {target.name}. URL: {external_url}",
            source_ref=str(log.id),
        )
        notify_publication_event(
            user=article.user,
            project_id=article.project_id,
            article_title=article.title,
            destination=target.kind,
            status_label="success",
        )
        return log

    except Exception as exc:
        PublicationLog.objects.create(
            article=article,
            target=target,
            actor=actor,
            destination_kind=target.kind,
            status="failed",
            content_hash_snapshot=content_hash,
            error_message=f"Publication failed ({type(exc).__name__}).",
        )
        raise
