# Production Deployment Guide

## Pre-Flight Security Checklist

1. Set `APP_ENV=production` on web and worker processes. Production forces debug off. Use a random `SECRET_KEY` of at least 50 characters and valid Fernet keys in `CREDENTIAL_ENCRYPTION_KEY`. Retain old decryption keys during rotation until all encrypted values have been migrated.
2. Store `SECRET_KEY`, `CREDENTIAL_ENCRYPTION_KEY`, database credentials, and third-party API keys in a managed secrets manager (AWS Secrets Manager / GCP Secret Manager / Vault).
3. Use MariaDB with TLS, restricted network/VPC access, and automated encrypted daily backups.
4. Use Redis with authentication (`AUTH` / TLS) for cache and Celery broker/result backend.
5. Run Django migrations explicitly before deploying new workers/web replicas:
   ```bash
   python manage.py migrate --noinput
   python manage.py collectstatic --noinput
   ```
6. Serve behind an HTTPS reverse proxy (Nginx / ALB / Cloudflare) forwarding `X-Forwarded-Proto: https`:
   ```bash
   gunicorn config.wsgi:application --bind 0.0.0.0:8000 --workers 4 --timeout 60
   ```
7. Run Celery workers and beat separately:
   ```bash
   celery -A config worker -l info --concurrency=4
   ```
8. Configure S3/GCS-compatible object storage for generated images (`media/`) instead of ephemeral container local disk.
9. Set provider spend alerts on Anthropic, OpenAI, Semrush, DataForSEO, and Searlo dashboards.

## Google audits

Production audits use the shared Celery worker. Remove any previous dedicated audit service before upgrading. See [Private website audits](enquiry-audits.md) for configuration, recovery and verification.

## Required controls for the admin and session rollout

- Set explicit API hostnames in `ALLOWED_HOSTS`. Use HTTPS origins without trailing slashes for `APP_URL`, `PUBLIC_URL`, `CORS_ALLOWED_ORIGINS` and `CSRF_TRUSTED_ORIGINS`. Include the frontend origin in the last two. Build the frontend with its API URLs ending in `/api/v1`.
- Only allow the trusted gateway to reach the web servers. Overwrite incoming forwarded headers, including scheme and client address. Set `TRUSTED_PROXY_HOPS` to the verified number of trusted forwarding hops. Zero uses the direct peer and can group proxied visitors into one rate limit. Verify both proxy and public API paths. Apply request size and per-client limits at the gateway. Restrict Django's separate operations admin and health URL to a private network.
- Disable shared caching for private paths and API responses. Do not record cookies, authorization headers, request bodies, or query strings in access logs, monitoring or error reporting. IP geolocation through an external provider is off by default.
- Use a dedicated non-root MariaDB account with only required grants. Use a separate account for migrations. Set `MARIADB_SSL_CA` to a readable CA bundle for remote connections. Test certificate and hostname verification with the deployed database driver. Encrypt volumes and backups, verify restore procedures and set retention limits for reports, enquiries, visitor data and logs.
- Configure authenticated `REDIS_URL`, `CELERY_BROKER_URL` and `CELERY_RESULT_BACKEND`. Remote endpoints require `rediss://` with `?ssl_cert_reqs=required`. Use separate credentials and limited Redis ACLs. Keep broker and cache networks private and separate production from development. Development uses a process-local cache unless `DEV_USE_REDIS_CACHE=True`.
- Set `CELERY_TASK_ALWAYS_EAGER=False`. Run workers as an unprivileged user. Block crawler access to private services and cloud metadata at the network layer. Allow only required database, broker, DNS and outbound web traffic. Keep the offline Chromium sandbox enabled.
- Configure authenticated SMTP with TLS. Stop older workers before rolling out the API and new workers together. Existing browser and API clients must sign in again. New account mail bodies are encrypted until delivery and scrubbed afterward. Review pre-existing notification rows, old logs and backups separately under the data retention policy.
- Enroll administrators in MFA and limit staff access. Schedule `manage.py clearsessions` and `manage.py flushexpiredtokens` daily. Alert on repeated login failures, queue failures and abnormal report downloads.
- Run `python manage.py check --deploy` with the actual production environment. Verify MariaDB and Redis access from each service, process a test job, check the admin pages and report permissions, and test sign-out and revocation before opening traffic.

See the [Django deployment checklist](https://docs.djangoproject.com/en/6.0/howto/deployment/checklist/) and [Redis security guidance](https://redis.io/docs/latest/operate/oss_and_stack/management/security/).
