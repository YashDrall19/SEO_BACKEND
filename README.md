# RankPilot Backend (Django / DRF / MariaDB / Celery)

Secure, multi-tenant backend for the **RankPilot** autonomous SEO SaaS platform, built strictly with standard Django project layout (`django-admin startproject config .`).

## Technology Stack

- **Runtime**: Python 3.12+ (tested on 3.14.6)
- **Framework**: Django 6.1, Django REST Framework 3.18
- **Database**: MariaDB via Django's MySQL-compatible backend and `mysqlclient`
- **Broker & Cache**: Redis + Celery
- **Auth & Security**: Argon2id password hashing, SimpleJWT (short-lived access + rotating blacklisted refresh), TOTP MFA for admins, Fernet/MultiFernet secret encryption, IP-pinned SSRF protection, immutable `AuditLog`
- **API Docs**: `drf-spectacular` (`/api/schema/`, `/api/docs/`, `/api/redoc/`)

## Directory Structure

All 14 Django apps sit directly alongside `manage.py`:

- `config/` — Django project settings (`settings.py`, `settings_dev.py`, `settings_prod.py`, `settings_test.py`), `celery.py`, `urls.py`, `asgi.py`, `wsgi.py`
- `core/` — Base UUID models, Fernet encryption, IP-pinned SSRF guard, immutable `AuditLog`, log redaction, pagination, shared validators, `/health/`
- `accounts/` — Custom email `User`, RBAC (`super_admin`, `admin`, `brand_owner`, `freelancer`, `project_member`), email/phone verification, password reset, MFA, session management, DPDP/GDPR export & deactivation
- `projects/` — Multi-project management, `ProjectMembership`, active project switching, strict tenant selectors
- `integrations/` — Centralized provider adapters (`semrush`, disabled `ubersuggest` stub, `dataforseo`, `serp`, `llm`, `images`, `wordpress`, `github`, `webhook`, `google_search_console`, `stripe_client`)
- `seo_audit/` — [Google enquiry audits](docs/enquiry-audits.md), separate SSRF-hardened project crawler, `robots.txt`/sitemap checks, findings, 5/hr user rate limit, rate-limited public audit
- `research/` — Keyword discovery fallback chain (`Semrush -> Ubersuggest [disabled] -> DataForSEO -> SERP`), strict no-fabrication opportunity scoring, deep research, competitor & GEO audits, briefs/ideas
- `brain/` — Per-project persistent memory (`Project Brain`), top-6 relevance retrieval, child LLM (`BRAIN_MODEL`) lesson distillation & Q&A, non-blocking writes
- `articles/` — Draft generation, version history & restore, quality checks (dead-link removal & originality), ratings, refresh flow
- `publishing/` — SHA-256 human approval gate (`HTTP 409` on unapproved or post-approval edits), WordPress, GitHub, and HMAC-signed Webhook adapters
- `autopilot/` — 5-phase workflow orchestrator (`Research`, `Create`, `Optimize`, `Publish`, `Track and Refresh`) with Celery progress tracking & concurrency caps
- `tracking/` — Google Search Console OAuth (encrypted tokens, single-use state), rank history, SSRF-safe backlink verification
- `billing/` — Subscriptions, atomic credit ledger (`select_for_update`), Stripe checkout & deduplicated webhooks
- `analytics/` — Project, user, and admin statistics
- `notifications/` — Async email & in-app notifications

## Local Setup (MariaDB + Redis)

1. Create and activate virtual environment, then install dependencies:
   ```bash
   python -m venv venv
   source venv/bin/activate
   pip install -r requirements/dev.txt
   ```
2. Copy `.env.example` to `.env` and set `MARIADB_*`, `REDIS_URL`, `CELERY_BROKER_URL`, `SECRET_KEY`, and a valid Fernet `CREDENTIAL_ENCRYPTION_KEY`:
   ```bash
   cp .env.example .env
   python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"
   ```
3. Ensure MariaDB and Redis are running, configure `MARIADB_*` in `.env`, then migrate and provision an admin:
   ```bash
   python manage.py migrate
   python manage.py create_rankpilot_admin --email admin@rankpilot.local --password 'Str0ng!AdminPassword'
   ```
4. Run the API and shared Celery worker in separate terminals. [Google audits](docs/enquiry-audits.md) run inside Django in development.
   ```bash
   python manage.py runserver
   celery -A config worker -l info
   ```
5. Run automated tests:
   ```bash
   pytest
   ```

## Documentation Index

- [Architecture Overview](docs/architecture.md)
- [Database Schema & Isolation](docs/database.md)
- [REST API & Environment Reference](docs/api.md)
- [Production Deployment Guide](docs/deployment.md)
