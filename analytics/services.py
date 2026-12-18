"""Tenant-scoped SEO analytics, admin dashboard insights, telemetry, and CMS helpers."""

from __future__ import annotations

from datetime import timedelta
from typing import Any

import httpx
from django.db.models import Avg, Count, F, Max, Q, Sum
from django.db.models.functions import TruncDate
from django.utils import timezone

from accounts.models import User
from analytics.models import Enquiry, EnquiryStatus, PageViewEvent, Testimonial, VisitorSession
from articles.models import Article, ArticleStatus
from billing.models import PricingPlan
from brain.models import BrainEntry
from core.security.ssrf import is_forbidden_ip
from projects.models import Project
from publishing.models import PublicationLog
from research.models import ResearchRecord
from seo_audit.models import SiteCrawl
from tracking.models import Backlink, RankCheck

DEFAULT_TESTIMONIALS = (
    {
        "quote": (
            "The first audit alone explained problems we had been guessing at for years. Six months in, "
            "our organic pipeline is the largest it has ever been — and we finally understand where the numbers come from."
        ),
        "name": "Jordan M.",
        "role": "Marketing Lead",
        "industry": "B2B SaaS",
        "rating": 5,
        "display_order": 1,
    },
    {
        "quote": (
            "Our site was slow and we had accepted it as normal. After the optimization work, mobile load time "
            "was cut in half and bounce rate dropped noticeably within the first quarter."
        ),
        "name": "Sarah K.",
        "role": "E-commerce Director",
        "industry": "Retail",
        "rating": 5,
        "display_order": 2,
    },
    {
        "quote": (
            "They treated our blog as an asset instead of an archive. The refresh program brought old articles "
            "back to page one and doubled the leads our content produces."
        ),
        "name": "Miguel R.",
        "role": "Founder",
        "industry": "Professional Services",
        "rating": 5,
        "display_order": 3,
    },
    {
        "quote": (
            "What stands out is the reporting. Every month we see exactly what was done, what moved, "
            "and what is next. It never feels like a black box."
        ),
        "name": "Anna L.",
        "role": "Head of Digital",
        "industry": "Healthcare",
        "rating": 5,
        "display_order": 4,
    },
)


def ensure_default_testimonials_seeded() -> None:
    if not Testimonial.objects.exists():
        for item in DEFAULT_TESTIMONIALS:
            Testimonial.objects.create(**item)


def extract_client_ip(request: Any) -> str | None:
    if request is None:
        return None
    for header in ("HTTP_CF_CONNECTING_IP", "HTTP_X_FORWARDED_FOR", "HTTP_X_REAL_IP", "REMOTE_ADDR"):
        raw = request.META.get(header)
        if raw:
            return raw.split(",")[0].strip()
    return None


def parse_user_agent(ua: str) -> tuple[str, str, str]:
    ua_l = (ua or "").lower()
    if "ipad" in ua_l or "tablet" in ua_l:
        device = "tablet"
    elif "mobile" in ua_l or "iphone" in ua_l or ("android" in ua_l and "mobile" in ua_l):
        device = "mobile"
    else:
        device = "desktop"

    if "edg/" in ua_l:
        browser = "Edge"
    elif "chrome/" in ua_l and "chromium" not in ua_l:
        browser = "Chrome"
    elif "firefox/" in ua_l:
        browser = "Firefox"
    elif "safari/" in ua_l:
        browser = "Safari"
    else:
        browser = "Other"

    if "mac os x" in ua_l or "macintosh" in ua_l:
        os_name = "macOS"
    elif "windows" in ua_l:
        os_name = "Windows"
    elif "iphone" in ua_l or "ipad" in ua_l:
        os_name = "iOS"
    elif "android" in ua_l:
        os_name = "Android"
    elif "linux" in ua_l:
        os_name = "Linux"
    else:
        os_name = "Other"

    return device, browser, os_name


def resolve_ip_location(request: Any, ip_address: str | None, *, country_hint: str = "", city_hint: str = "") -> dict[str, str]:
    country = (
        request.META.get("HTTP_CF_IPCOUNTRY")
        or request.META.get("HTTP_X_VERCEL_IP_COUNTRY")
        or country_hint
        or ""
    ).strip()
    region = (request.META.get("HTTP_X_VERCEL_IP_COUNTRY_REGION") or "").strip()
    city = (request.META.get("HTTP_X_VERCEL_IP_CITY") or city_hint or "").strip()
    isp = ""

    if ip_address and is_forbidden_ip(ip_address):
        if not country:
            country = "Local Network"
        if not city:
            city = "Localhost"
        return {"country": country, "region": region, "city": city, "isp": isp}

    if ip_address and not country:
        try:
            with httpx.Client(timeout=1.5) as client:
                resp = client.get(f"https://ipapi.co/{ip_address}/json/")
                if resp.status_code == 200:
                    data = resp.json()
                    country = str(data.get("country_name") or data.get("country") or "")[:100]
                    region = str(data.get("region") or "")[:100]
                    city = str(data.get("city") or "")[:100]
                    isp = str(data.get("org") or "")[:150]
        except Exception:
            pass

    return {"country": country or "Unknown", "region": region, "city": city, "isp": isp}


def record_visitor_visit(*, request: Any, data: dict[str, Any]) -> VisitorSession:
    ip_address = extract_client_ip(request)
    ua = (request.META.get("HTTP_USER_AGENT") or "")[:512]
    device, browser, os_name = parse_user_agent(ua)
    user = request.user if getattr(request.user, "is_authenticated", False) else None
    path = (data.get("path") or "/")[:500]
    session_key = data["session_key"]

    session = VisitorSession.objects.filter(session_key=session_key).first()
    if session is None:
        geo = resolve_ip_location(
            request,
            ip_address,
            country_hint=data.get("country", ""),
            city_hint=data.get("city", ""),
        )
        session = VisitorSession.objects.create(
            visitor_id=data["visitor_id"],
            session_key=session_key,
            user=user,
            ip_address=ip_address,
            country=geo["country"],
            region=geo["region"],
            city=geo["city"],
            timezone_name=data.get("timezone_name", "")[:80],
            isp=geo["isp"],
            device_type=device,
            browser=browser,
            os_name=os_name,
            user_agent=ua,
            referrer=(data.get("referrer") or "")[:500],
            landing_page=path,
            current_page=path,
            page_views_count=1,
        )
    else:
        updates: dict[str, Any] = {
            "current_page": path,
            "page_views_count": F("page_views_count") + 1,
        }
        if user and session.user_id is None:
            updates["user"] = user
        VisitorSession.objects.filter(id=session.id).update(**updates)
        session.refresh_from_db()

    PageViewEvent.objects.create(
        session=session,
        path=path,
        title=(data.get("title") or "")[:255],
    )
    return session


def record_visitor_heartbeat(*, session_key: str, path: str, elapsed_seconds: int) -> VisitorSession | None:
    session = VisitorSession.objects.filter(session_key=session_key).first()
    if not session:
        return None

    VisitorSession.objects.filter(id=session.id).update(
        total_time_spent_seconds=F("total_time_spent_seconds") + elapsed_seconds,
        current_page=path[:500] if path else session.current_page,
        last_seen_at=timezone.now(),
    )
    latest_pv = PageViewEvent.objects.filter(session=session).order_by("-created_at").first()
    if latest_pv:
        PageViewEvent.objects.filter(id=latest_pv.id).update(
            duration_seconds=F("duration_seconds") + elapsed_seconds
        )
    session.refresh_from_db()
    return session


def get_project_analytics(*, project: Project) -> dict:
    article_counts = Article.objects.filter(project=project).aggregate(
        total=Count("id"),
        pending_approval=Count("id", filter=Q(status=ArticleStatus.PENDING_APPROVAL)),
        approved=Count("id", filter=Q(status=ArticleStatus.APPROVED)),
        published=Count("id", filter=Q(status=ArticleStatus.PUBLISHED)),
        avg_rating=Avg("rating"),
    )
    latest_crawl = SiteCrawl.objects.filter(project=project).order_by("-created_at").first()
    rank_agg = RankCheck.objects.filter(project=project).aggregate(
        total_checks=Count("id"),
        avg_position=Avg("position"),
        total_clicks=Sum("clicks"),
        total_impressions=Sum("impressions"),
    )
    backlink_agg = Backlink.objects.filter(project=project).aggregate(
        total=Count("id"),
        verified=Count("id", filter=Q(is_verified=True)),
    )
    return {
        "project_id": str(project.id),
        "articles": article_counts,
        "latest_seo_score": latest_crawl.seo_score if latest_crawl else None,
        "research_count": ResearchRecord.objects.filter(project=project).count(),
        "brain_entries_count": BrainEntry.objects.filter(project=project).count(),
        "publications_count": PublicationLog.objects.filter(article__project=project, status="success").count(),
        "rankings": rank_agg,
        "backlinks": backlink_agg,
    }


def get_user_analytics(*, user: User) -> dict:
    projects_qs = Project.objects.filter(Q(owner=user) | Q(memberships__user=user), is_active=True).distinct()
    return {
        "user_id": str(user.id),
        "credits": user.credits,
        "projects_count": projects_qs.count(),
        "articles_count": Article.objects.filter(project__in=projects_qs).count(),
        "published_count": Article.objects.filter(project__in=projects_qs, status=ArticleStatus.PUBLISHED).count(),
    }


def get_admin_platform_stats() -> dict:
    return {
        "total_users": User.objects.count(),
        "verified_users": User.objects.filter(is_email_verified=True).count(),
        "total_projects": Project.objects.count(),
        "total_articles": Article.objects.count(),
        "published_articles": Article.objects.filter(status=ArticleStatus.PUBLISHED).count(),
        "total_crawls": SiteCrawl.objects.count(),
        "total_publications": PublicationLog.objects.filter(status="success").count(),
    }


def get_admin_dashboard_insights(*, days: int = 14) -> dict[str, Any]:
    since = timezone.now() - timedelta(days=days)
    sessions_qs = VisitorSession.objects.all()
    recent_sessions_qs = sessions_qs.filter(created_at__gte=since)

    total_visitors = sessions_qs.values("visitor_id").distinct().count()
    total_sessions = sessions_qs.count()
    total_page_views = PageViewEvent.objects.count()
    avg_time_spent = sessions_qs.aggregate(avg=Avg("total_time_spent_seconds"))["avg"] or 0
    total_time_spent = sessions_qs.aggregate(total=Sum("total_time_spent_seconds"))["total"] or 0

    daily_sessions = (
        recent_sessions_qs.annotate(day=TruncDate("created_at"))
        .values("day")
        .annotate(
            visitors=Count("visitor_id", distinct=True),
            sessions=Count("id"),
            page_views=Sum("page_views_count"),
            avg_time_spent=Avg("total_time_spent_seconds"),
        )
        .order_by("day")
    )
    traffic_series = [
        {
            "date": str(row["day"]),
            "visitors": row["visitors"] or 0,
            "sessions": row["sessions"] or 0,
            "page_views": row["page_views"] or 0,
            "avg_time_spent": round(float(row["avg_time_spent"] or 0), 1),
        }
        for row in daily_sessions
    ]

    top_pages = list(
        PageViewEvent.objects.values("path")
        .annotate(views=Count("id"), avg_duration=Avg("duration_seconds"))
        .order_by("-views")[:10]
    )
    for item in top_pages:
        item["avg_duration"] = round(float(item["avg_duration"] or 0), 1)

    country_breakdown = list(
        sessions_qs.values("country")
        .annotate(visitors=Count("visitor_id", distinct=True), sessions=Count("id"))
        .order_by("-sessions")[:10]
    )
    device_breakdown = list(
        sessions_qs.values("device_type")
        .annotate(count=Count("id"))
        .order_by("-count")
    )

    per_user_time = list(
        sessions_qs.values("visitor_id", "user__email")
        .annotate(
            sessions_count=Count("id"),
            total_page_views=Sum("page_views_count"),
            total_time_spent_seconds=Sum("total_time_spent_seconds"),
            last_seen_at=Max("last_seen_at"),
            last_ip=Max("ip_address"),
            last_country=Max("country"),
            last_city=Max("city"),
        )
        .order_by("-total_time_spent_seconds")[:25]
    )
    user_engagement = [
        {
            "visitor_id": row["visitor_id"],
            "user_email": row["user__email"],
            "sessions_count": row["sessions_count"],
            "total_page_views": row["total_page_views"] or 0,
            "total_time_spent_seconds": row["total_time_spent_seconds"] or 0,
            "last_ip": row["last_ip"],
            "last_location": ", ".join(p for p in (row["last_city"], row["last_country"]) if p) or "Unknown",
            "last_seen_at": row["last_seen_at"].isoformat() if row["last_seen_at"] else None,
        }
        for row in per_user_time
    ]

    recent_sessions = list(
        sessions_qs.select_related("user")
        .order_by("-last_seen_at")[:30]
        .values(
            "id",
            "visitor_id",
            "user__email",
            "ip_address",
            "country",
            "region",
            "city",
            "timezone_name",
            "device_type",
            "browser",
            "os_name",
            "landing_page",
            "current_page",
            "page_views_count",
            "total_time_spent_seconds",
            "last_seen_at",
            "created_at",
        )
    )
    for row in recent_sessions:
        row["id"] = str(row["id"])
        row["user_email"] = row.pop("user__email")
        if row["last_seen_at"]:
            row["last_seen_at"] = row["last_seen_at"].isoformat()
        if row["created_at"]:
            row["created_at"] = row["created_at"].isoformat()

    return {
        "kpis": {
            "unique_visitors": total_visitors,
            "total_sessions": total_sessions,
            "total_page_views": total_page_views,
            "avg_time_spent_seconds": round(float(avg_time_spent), 1),
            "total_time_spent_seconds": total_time_spent,
            "total_enquiries": Enquiry.objects.count(),
            "new_enquiries": Enquiry.objects.filter(status=EnquiryStatus.NEW).count(),
            "active_testimonials": Testimonial.objects.filter(is_active=True).count(),
            "active_plans": PricingPlan.objects.filter(is_active=True).count(),
            **get_admin_platform_stats(),
        },
        "traffic_series": traffic_series,
        "top_pages": top_pages,
        "country_breakdown": country_breakdown,
        "device_breakdown": device_breakdown,
        "user_engagement": user_engagement,
        "recent_sessions": recent_sessions,
    }
