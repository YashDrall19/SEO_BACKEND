# API & Environment Reference

In development and tests, interactive OpenAPI documentation is served at `/api/docs/` (Swagger) and `/api/redoc/` (ReDoc), with raw schema at `/api/schema/`.

The browser uses the same-origin Next proxy at `/api/rankpilot/auth/browser`. Django handles it at `/api/v1/auth/browser/`. GET returns the current user or null and a CSRF token. POST accepts email, password and optional `otp_code` and rotates the session and CSRF token. DELETE ends the session. Both mutations require `X-CSRFToken`. Non-browser API clients continue to use login and refresh with revocable JWTs.

## Versioned Endpoints (`/api/v1/`)

- **Auth & Users**: `/api/v1/auth/register/`, `/api/v1/auth/login/`, `/api/v1/auth/logout/`, `/api/v1/auth/token/refresh/`, `/api/v1/auth/email/verify/`, `/api/v1/auth/password-reset/`, `/api/v1/auth/password-reset/confirm/`, `/api/v1/auth/password-change/`, `/api/v1/auth/mfa/setup/`, `/api/v1/auth/mfa/enable/`, `/api/v1/auth/sessions/`, `/api/v1/users/me/`, `/api/v1/users/profile/`, `/api/v1/users/settings/`, `/api/v1/users/export/`, `/api/v1/users/deactivate/`
- **Projects**: `/api/v1/projects/`, `/api/v1/projects/{id}/`, `/api/v1/projects/{id}/switch/`, `/api/v1/projects/{id}/members/`
- **SEO Audit**: `/api/v1/seo-audit/crawls/`, `/api/v1/seo-audit/crawls/run/`, `/api/v1/seo-audit/crawls/latest/`, `/api/v1/seo-audit/crawls/{id}/`, `/api/v1/seo-audit/public/`
- **Research**: `/api/v1/research/keywords/`, `/api/v1/research/competitors/analyze/`, `/api/v1/research/competitors/latest/`, `/api/v1/research/geo-audit/`, `/api/v1/research/geo-audit/history/`, `/api/v1/research/briefs/`, `/api/v1/research/ideas/`
- **Autopilot**: `/api/v1/autopilot/keywords/`, `/api/v1/autopilot/draft/`, `/api/v1/autopilot/publish/`, `/api/v1/autopilot/queue/`, `/api/v1/autopilot/workflows/{id}/`, `/api/v1/autopilot/workflows/{id}/cancel/`
- **Articles & Approval**: `/api/v1/articles/`, `/api/v1/articles/{id}/`, `/api/v1/articles/{id}/check/`, `/api/v1/articles/{id}/rating/`, `/api/v1/articles/{id}/versions/`, `/api/v1/articles/{id}/restore/{vid}/`, `/api/v1/articles/{id}/refresh/`, `/api/v1/articles/{id}/approval/`, `/api/v1/articles/{id}/publish/`, `/api/v1/articles/{id}/publish-to/`
- **Publishing Targets**: `/api/v1/publishing/targets/`, `/api/v1/publishing/targets/{id}/`, `/api/v1/publishing/wordpress/test/`, `/api/v1/publishing/history/`
- **Project Brain**: `/api/v1/brain/`, `/api/v1/brain/notes/`, `/api/v1/brain/ask/`, `/api/v1/brain/export/`, `/api/v1/brain/{id}/`
- **Tracking & GSC**: `/api/v1/tracking/search-console/connect/`, `/api/v1/tracking/search-console/callback/`, `/api/v1/tracking/search-console/status/`, `/api/v1/tracking/search-console/report/`, `/api/v1/tracking/tracker/`, `/api/v1/tracking/articles/{id}/rank/`, `/api/v1/tracking/backlinks/`, `/api/v1/tracking/backlinks/{id}/verify/`
- **Billing & Admin**: `/api/v1/billing/checkout/`, `/api/v1/billing/subscription/`, `/api/v1/billing/transactions/`, `/api/v1/billing/webhooks/stripe/`, `/api/v1/billing/admin/users/{id}/credits/`, `/api/v1/admin/users/`, `/api/v1/admin/users/{id}/{activate|deactivate}/`
- **Analytics & Notifications**: `/api/v1/analytics/projects/{id}/summary/`, `/api/v1/analytics/users/summary/`, `/api/v1/analytics/admin/stats/`, `/api/v1/notifications/`, `/api/v1/notifications/{id}/read/`

## Environment Variables

See `.env.example` for the complete list covering `APP_ENV`, `SECRET_KEY`, `CREDENTIAL_ENCRYPTION_KEY`, `MARIADB_*`, `REDIS_URL`, `CELERY_*`, `SEMRUSH_API_KEY`, `DATAFORSEO_*`, `SEARLO_API_KEY`, `LLM_PROVIDER`, `ANTHROPIC_API_KEY`, `OPENAI_API_KEY`, `GEMINI_API_KEY`, `GOOGLE_CLIENT_*`, and `STRIPE_*`.

See [Private website audits](enquiry-audits.md) for form submission, report access and admin reruns.
