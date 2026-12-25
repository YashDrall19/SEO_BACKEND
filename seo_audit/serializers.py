from rest_framework import serializers

from seo_audit.models import CrawledPage, SiteCrawl


class CrawlTriggerSerializer(serializers.Serializer):
    url = serializers.URLField(max_length=500, required=False)
    project_id = serializers.UUIDField(required=False)


class PublicAuditSerializer(serializers.Serializer):
    url = serializers.URLField(max_length=500)


class CrawledPageSerializer(serializers.ModelSerializer):
    class Meta:
        model = CrawledPage
        fields = (
            "id",
            "url",
            "http_status",
            "response_time_ms",
            "page_size_bytes",
            "title",
            "meta_description",
            "canonical_url",
            "h1",
            "headings",
            "word_count",
            "images_total",
            "images_missing_alt",
            "scripts_count",
            "stylesheets_count",
            "has_viewport",
            "noindex",
            "schema_types",
            "issues",
        )
        read_only_fields = fields


class SiteCrawlSerializer(serializers.ModelSerializer):
    pages = CrawledPageSerializer(many=True, read_only=True)

    class Meta:
        model = SiteCrawl
        fields = (
            "id",
            "project",
            "root_url",
            "status",
            "seo_score",
            "pages_crawled",
            "summary",
            "findings",
            "robots_txt_data",
            "sitemap_data",
            "error_message",
            "pages",
            "created_at",
        )
        read_only_fields = fields
