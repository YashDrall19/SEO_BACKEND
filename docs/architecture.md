# RankPilot Backend Architecture

## Layering & Separation of Concerns

1. **Controllers (`views.py`, `serializers.py`)**: Parse/validate input, enforce DRF authentication/permissions/throttling, resolve tenant-scoped resources, and delegate to services. Never contain external HTTP calls or raw SQL.
2. **Selectors (`selectors.py`)**: Tenant-filtered read queries (`Q(project__owner=user) | Q(project__memberships__user=user)`), returning `404` on unauthorized IDs to prevent enumeration.
3. **Services (`services.py` / `services/`)**: Transactional business logic (`@transaction.atomic`, `select_for_update`), audit logging, and domain invariants (such as the SHA-256 approval gate).
4. **Integrations (`integrations/providers/`)**: Isolated third-party HTTP/SDK adapters with timeouts, error normalization, and SSRF protection.
5. **Background Workers (`tasks.py`)**: Celery tasks carry `(user_id, project_id, resource_id)` and revalidate active user + project write permissions before execution.

## Security Architecture

- **Authentication**: Email-identifier custom `User`, Argon2id password hashing, email verification required prior to activation, 5-attempt login lockout, single-use hashed password reset tokens, rotating & blacklisted JWT refresh tokens, and TOTP MFA gating sensitive admin operations.
- **Encryption**: Fernet/MultiFernet application-level encryption (`core/security/encryption.py`) for WordPress app passwords, GitHub PATs, webhook signing secrets, and Google OAuth tokens. Secrets are never returned on read endpoints (webhook signing secrets are returned once upon creation).
- **SSRF Protection**: `core/security/ssrf.py` rejects private/loopback/link-local/CGNAT/metadata IPs, rejects credentials in URLs, checks every resolved DNS IP, pins the resolved IP at connection time (`sni_hostname` + `Host` header) to defeat DNS rebinding, blocks redirects for WordPress/webhooks, and enforces timeouts and byte caps.
- **Human Approval Gate**: `publishing.services.require_approval` computes SHA-256 over canonical `(title, meta_description, body_markdown)` and raises `409 Conflict` if `status != approved` or content mutated after approval. Direct `PATCH` of `status` is blocked.
- **Audit Logging**: `core.models.AuditLog` records security/billing/publishing events with recursive metadata redaction and blocks updates/deletions at the model layer.
