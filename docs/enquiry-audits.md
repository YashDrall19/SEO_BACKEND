# Private website audits

The RankPilot audit form posts to `POST /api/v1/analytics/public/enquiries/` with `source=audit_form`. Django saves the contact details and a queued report in the same MariaDB transaction. A successful request returns HTTP 201 with `ok` and the enquiry ID. Nothing in this workflow sends email or publishes a report.

## Running the worker

From the backend directory, activate the same Python environment and settings as the API. Apply migrations once per deployment.

```sh
python manage.py migrate
python manage.py run_audit_worker
```

Run the second command as a separate long-lived process alongside the web service, with automatic restart on exit. Use MariaDB 10.6+ with InnoDB for row locking and SKIP LOCKED. The worker needs access to that database and outbound DNS and HTTP(S). It takes one job at a time, polls every three seconds when idle and reclaims jobs without a heartbeat for ten minutes. Interrupting a worker can cause a fresh crawl of the interrupted site. To process at most one job for a diagnostic check, add `--once`.

The queue needs no external crawler, API key, email service or Celery broker. Keep the project's existing production cache and Celery setup for request throttling and unrelated tasks. Stop or restart any old workers running the previous email-enabled code during rollout.

## Storage and access

- `analytics.Enquiry` stores the submitted form fields.
- `seo_audit.EnquiryAuditReport` stores the job status, target, scores, JSON report and HTML preview. It links to the enquiry and crawl. Failed jobs record the error. An admin rerun replaces the current report.
- `seo_audit.SiteCrawl` stores coverage, robots and sitemap information, redirects, response statistics and site-level findings. `seo_audit.CrawledPage` stores per-page measurements, headings, schema and issues. HTTP status zero indicates a fetch error.
- The admin Enquiries tab refreshes pending statuses and loads the report on demand. The summary shows up to 10 eligible or failed URLs. The detailed report includes every eligible or failed URL and is restricted to the super_admin role. For large reports marked `page_storage=linked`, read the complete page records via `report.crawl.pages.all()` and site findings via `report.crawl.findings`. Raw website HTML is not archived.
- Admin-only API routes are `GET /api/v1/seo-audit/admin/enquiries/{id}/report/` and `POST /api/v1/seo-audit/admin/enquiries/{id}/run-report/`. The separate three-page public preview never exposes enquiry reports.

## Crawl coverage

The crawler starts at the submitted path and site root, follows same-site HTML links and XML sitemaps (including indexes and gzip), accepts the www equivalent, and checks robots.txt. It does not log in, execute JavaScript or measure browser Core Web Vitals. Server & HTML Health scores use HTTP response times, payload size, compression and script counts. The crawler does not send contact details to the target site.

Page discovery removes query strings and fragments before queueing. Links such as `/blogs?tag=seo` and `/blogs?page=2` lead to one request for `/blogs`. Redirects to query URLs also go through the queue with the query removed. This skips content available only through parameters, including pagination. Query variants use no page budget and create no progress entries or report rows. The sitemap entry count still reflects the source XML. Sitemap files and stylesheets keep their query strings. A clean URL needs an initial response to check the robots header, meta tags and canonical. When a page declares noindex or points to a different canonical, the crawler skips further analysis, link expansion, layout checks and page storage. These requests still consume the safety budget.

The default limits are 5,000 attempted page URLs, 7,200 seconds, 100 sitemap files, 2 MiB per response, 0.5 seconds between requests and five public submissions per hour per client. Adjust the settings in `.env.example` and restart the relevant services. These limits are separate from the existing project crawl and public preview page limits.

A completed job may have partial coverage. Check `report_json.crawl.coverage` and `limitations`. A site without accessible HTML fails instead of receiving scores. Check that the worker is running if reports remain queued.

## Device checks and PDF reports

Deploy the backend requirements and migrations on the API and worker hosts. Install a sandbox-capable Chromium browser for both services, running under a non-root account.

```sh
python -m pip install -r requirements/base.txt
python -m playwright install chromium
python manage.py migrate
```

Restart the API and audit workers after deploying. On macOS, installed Google Chrome is selected automatically. Set `AUDIT_BROWSER_CHANNEL=chrome` for an installed Chrome on another host. If Chromium cannot launch, HTML auditing continues with device measurements marked unavailable, and PDF downloads return HTTP 503. Set `AUDIT_DEVICE_CHECKS=False` to explicitly omit geometry checks.

Each eligible HTML response is rendered offline at 390 × 844 and 1440 × 900 CSS pixels. Scripts are disabled. Same-site stylesheets are fetched by the crawler under its normal access checks and cached per audit. The limits are 16 stylesheets per page, 80 distinct files per audit and 512 KiB per stylesheet. Other network assets, CSS imports, fonts and image bytes are excluded. Layout, text sizes, media, control labels and control dimensions are diagnostic checks. Confirm findings on a live page before deciding whether to change it. Timing and Server & HTML Health scores come from the HTTP crawl, independent of viewport.

To measure an older completed audit, use `python manage.py measure_audit_layouts REPORT_UUID`. This requests the existing public HTML URLs again, skips already measured pages and recomputes derived report data from the original crawl. The summary marks the separate measurement date. A full rerun also refreshes SEO data.

The API renders reports from database records. It does not save PDF files, email reports or publish download URLs. Each preview and download checks the authenticated role. Relative to `/api/v1/seo-audit/admin/enquiries/{enquiry_id}/`, the GET routes are:

| Preview | Download | Roles |
| --- | --- | --- |
| `report/` | `report/pdf/` | admin, super_admin |
| `detailed-report/` | `detailed-report/pdf/` | super_admin |

The detailed document is assembled on demand using the saved crawl and page evidence, including records that exceed the JSON embedding threshold. No fresh website request is required to download either PDF.

## Report version 4

Admin counts, both previews and both PDFs use the same set of reportable URLs. Scoring, duplicate checks, image and HTML averages, and device summaries use successful HTML without noindex or a canonical pointing elsewhere. Failed requests still affect technical SEO. Relative canonical URLs resolve against the document base. Older raw observations are preserved. Query variants, noindex pages and alternate canonicals are filtered out whenever these reports are rebuilt or opened. Layout refreshes skip those variants. No eligible pages yields unavailable scores. The internal field `performance_score` remains compatible with existing API clients.

A static snapshot with more than 50 HTML words and zero visible text elements needs a live rendering check. This heuristic cannot distinguish missing CSS from script-dependent content. Target sizing exempts inline text links in paragraphs or running text. The checker does not certify WCAG compliance. Recognized interactive routes, markup and schema suppress the short-copy warning only.

Repeated labeled elements are grouped when they occur on more than 80% of eligible measured pages for a device, with at least two affected pages. New snapshots retain up to 128 distinct labeled signatures per check. A shared issue counts once across devices. The report distinguishes clear pages, pages with only template findings and page-specific flags.

Restart every running audit worker after a code change. Starting another worker leaves the original process able to claim jobs. Then run `python manage.py rebuild_audit_reports` to recalculate older completed reports from saved observations. Pass `--report-id UUID` for one audit. This updates cached summaries and scores without fetching pages. Older samples contain at most three examples per check and have no inline-link context. To fetch eligible pages again for upgraded measurements, run `python manage.py measure_audit_layouts UUID --refresh-legacy`. A full rerun also updates HTML and SEO fields.
