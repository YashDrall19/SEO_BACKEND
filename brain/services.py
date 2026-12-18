"""Project Brain storage, relevance retrieval, lesson distillation, and Q&A services."""

from __future__ import annotations

import logging
import re
from typing import Any

from django.db.models import Q
from django.shortcuts import get_object_or_404

from brain.models import BrainEntry, BrainEntryKind
from core.exceptions import ProviderUnavailableError
from integrations.providers.llm import LLMRouterAdapter

logger = logging.getLogger(__name__)

TOKEN_RE = re.compile(r"[a-z0-9]+")


def _tokenize(text: str) -> set[str]:
    return {tok for tok in TOKEN_RE.findall((text or "").lower()) if len(tok) > 2}


def safe_record_brain_event(
    *,
    user,
    project,
    kind: str,
    title: str,
    content: str,
    tags: list[str] | None = None,
    source_ref: str = "",
    metadata: dict[str, Any] | None = None,
) -> BrainEntry | None:
    """
    Record an entry to Project Brain.
    Failures are logged and swallowed so workflow execution is never blocked by memory storage.
    """
    try:
        return BrainEntry.objects.create(
            user=user,
            project=project,
            kind=kind,
            title=title[:255],
            content=content,
            tags=tags or [],
            source_ref=str(source_ref)[:128],
            metadata=metadata or {},
        )
    except Exception as exc:
        logger.warning("Project Brain write swallowed error: %s", exc)
        return None


def retrieve_relevant_entries(*, user, project, query: str, limit: int = 6) -> list[BrainEntry]:
    """
    Retrieve the top N relevant entries strictly scoped to the customer's project.
    Scores word overlap with small boosts for 'learning' and owner 'note' entries.
    """
    qs = BrainEntry.objects.filter(
        Q(project__owner=user) | Q(project__memberships__user=user),
        project=project,
    ).distinct()

    query_tokens = _tokenize(query)
    scored: list[tuple[float, BrainEntry]] = []

    for entry in qs.order_by("-created_at")[:200]:
        haystack = f"{entry.title} {entry.content} {' '.join(entry.tags or [])}"
        entry_tokens = _tokenize(haystack)
        overlap = len(query_tokens & entry_tokens) if query_tokens else 0
        score = float(overlap)
        if entry.kind == BrainEntryKind.LEARNING:
            score += 2.0
        elif entry.kind == BrainEntryKind.NOTE:
            score += 1.5
        scored.append((score, entry))

    scored.sort(key=lambda pair: (pair[0], pair[1].created_at.timestamp()), reverse=True)
    return [entry for _, entry in scored[:limit]]


def distill_approval_lesson(*, user, project, action: str, note: str, article_title: str) -> BrainEntry | None:
    """Use the child LLM (BRAIN_MODEL) to compress approval/rejection notes into a reusable lesson."""
    if not note or not note.strip():
        return None
    try:
        res = LLMRouterAdapter().complete_brain_task(
            system_prompt=(
                "Distill the editorial feedback into one concise, reusable SEO/writing rule "
                "(max 2 sentences)."
            ),
            user_prompt=f"Article: {article_title}\nAction: {action}\nFeedback note: {note}",
        )
        lesson_text = res["text"]
    except Exception:
        # Fallback deterministic distillation if child LLM is unavailable
        lesson_text = f"Editorial rule ({action}): {note.strip()}"

    return safe_record_brain_event(
        user=user,
        project=project,
        kind=BrainEntryKind.LEARNING,
        title=f"Editorial lesson from {action} on '{article_title[:80]}'",
        content=lesson_text,
        tags=[action, "editorial-lesson"],
    )


def answer_brain_question(*, user, project, question: str) -> dict[str, Any]:
    entries = retrieve_relevant_entries(user=user, project=project, query=question, limit=6)
    if not entries:
        return {
            "answer": "No stored Project Brain entries match this project yet.",
            "cited_entry_ids": [],
            "entries_used": [],
        }

    context_blocks = [
        f"[ID:{e.id}] ({e.kind}) {e.title}: {e.content[:600]}" for e in entries
    ]
    context_text = "\n\n".join(context_blocks)

    try:
        llm_res = LLMRouterAdapter().complete_brain_task(
            system_prompt=(
                "Answer ONLY using the provided Project Brain memory entries. "
                "Cite supporting entry IDs in square brackets like [ID:<uuid>]. "
                "If the memory does not contain the answer, say so clearly."
            ),
            user_prompt=f"Question: {question}\n\nStored Memory:\n{context_text}",
        )
        answer_text = llm_res["text"]
    except ProviderUnavailableError:
        answer_text = (
            "Child LLM is unavailable. Matching stored memory entries: "
            + "; ".join(f"[ID:{e.id}] {e.title}" for e in entries)
        )

    return {
        "answer": answer_text,
        "cited_entry_ids": [str(e.id) for e in entries],
        "entries_used": [
            {"id": str(e.id), "kind": e.kind, "title": e.title} for e in entries
        ],
    }


def list_brain_entries(*, user, project, query: str = "", kind: str = ""):
    qs = BrainEntry.objects.filter(
        Q(project__owner=user) | Q(project__memberships__user=user),
        project=project,
    ).distinct()
    if kind:
        qs = qs.filter(kind=kind)
    if query:
        qs = qs.filter(Q(title__icontains=query) | Q(content__icontains=query))
    return qs


def delete_brain_entry(*, user, entry_id) -> None:
    qs = BrainEntry.objects.filter(
        Q(project__owner=user) | Q(project__memberships__user=user)
    ).distinct()
    entry = get_object_or_404(qs, id=entry_id)
    entry.delete()
