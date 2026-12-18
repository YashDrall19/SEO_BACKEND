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
            "title",
            "meta_description",
            "h1",
            "headings",
            "word_count",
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
