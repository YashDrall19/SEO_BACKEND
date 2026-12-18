# Production Deployment Guide

## Pre-Flight Security Checklist

1. Set `APP_ENV=production` (`config/settings_prod.py` refuses startup if `DEBUG=True`, `SECRET_KEY` is weak, `CREDENTIAL_ENCRYPTION_KEY` is missing, `ALLOWED_HOSTS` is unset/wildcard, `CORS_ALLOWED_ORIGINS` is empty, or the database is not PostgreSQL).
2. Store `SECRET_KEY`, `CREDENTIAL_ENCRYPTION_KEY`, database credentials, and third-party API keys in a managed secrets manager (AWS Secrets Manager / GCP Secret Manager / Vault).
3. Use PostgreSQL with TLS (`?sslmode=require`), restricted network/VPC access, and automated encrypted daily backups.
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
