# Database Schema & Multi-Tenant Design

All primary entities use UUID primary keys (`TimeStampedUUIDModel`) to prevent enumeration and store `created_at`/`updated_at` timestamps.

## Core Entities by App

- **accounts**: `User`, `UserProfile`, `EmailVerificationToken`, `PhoneVerificationCode`, `PasswordResetToken`, `UserSession`
- **projects**: `Project`, `ProjectMembership` (`UniqueConstraint(project, user)`)
- **seo_audit**: `SiteCrawl`, `CrawledPage`, [`EnquiryAuditReport` and `GoogleAuditRun`](enquiry-audits.md) with one report per request and a snapshot per processing attempt
- **research**: `ResearchRecord` (cached keyword, SERP, competitor, GEO audit, brief, ideas, and deep research packs)
- **brain**: `BrainEntry` (kinds: `crawl`, `keywords`, `research`, `draft`, `approval`, `publication`, `learning`, `note`; includes `embedding_vector` JSON placeholder)
- **articles**: `Article`, `ArticleVersion` (`UniqueConstraint(article, version_number)`)
- **publishing**: `PublishTarget` (`secret_encrypted`), `ApprovalEvent`, `PublicationLog`
- **autopilot**: `WorkflowExecution`, `TaskExecution`
- **tracking**: `GoogleConnection` (`access_token_encrypted`, `refresh_token_encrypted`), `GoogleOAuthState` (single-use `state_token_hash`), `RankCheck`, `Backlink`
- **billing**: `Subscription`, `CreditTransaction` (atomic ledger), `StripeEvent` (`stripe_event_id` unique deduplication)
- **integrations**: `IntegrationCredential` (`secret_encrypted`)
- **notifications**: `Notification`
- **core**: `AuditLog` (immutable append-only log)

## Feature Implementation Status

| Feature Area | Status | Notes |
| :--- | :--- | :--- |
| Custom User, JWT, RBAC, MFA, Lockout | Implemented | Tested in `accounts/tests/test_auth_and_rbac.py` |
| Multi-project Tenancy & Sharing | Implemented | Tested in `projects/tests/test_isolation.py` |
| Fernet Encryption, SSRF Guard, AuditLog | Implemented | Non-DB unit tests verified in `core/tests/test_security.py` |
| Plain-HTML Crawler & 5/hr Limit & Public Audit | Implemented | Tested with mocked fetcher in `seo_audit/tests/test_crawler_and_limits.py` |
| Keyword Fallback, Scoring, Deep Research, GEO, Briefs | Implemented | Scoring verified; Ubersuggest remains an intentionally disabled stub |
| Project Brain & Child LLM Q&A / Lesson Distillation | Implemented | Word-overlap retrieval implemented; vector embeddings remain Planned |
| Article Drafts, Versions, Quality Checks, Approval Gate | Implemented | SHA-256 `409` gate + WordPress/GitHub/Webhook adapters |
| Autopilot 5-Phase Celery Workflows | Implemented | Async task orchestration with tenant revalidation |
| GSC OAuth, Rank & Backlink Tracking | Implemented | Slipping-post auto-detection remains Planned |
| Billing, Credit Ledger & Stripe Deduplication | Implemented | Tested with mocked Stripe verification |
| MariaDB Tenant Session Context | Implemented | `TenantRLSContextMiddleware` sets `@rankpilot_tenant_id` for the database connection |
| Live Third-Party Runs (Semrush, Claude, OpenAI, Stripe, GSC) | Planned / Unverified Live | External APIs are mocked in tests; live keys were not supplied |
