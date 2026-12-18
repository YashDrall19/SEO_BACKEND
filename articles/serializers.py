from rest_framework import serializers

from articles.models import Article, ArticleStatus, ArticleVersion
from articles.services import compute_article_content_hash


class ArticleVersionSerializer(serializers.ModelSerializer):
    class Meta:
        model = ArticleVersion
        fields = ("id", "version_number", "title", "meta_description", "body_markdown", "note", "created_at")
        read_only_fields = fields


class ArticleSerializer(serializers.ModelSerializer):
    approved_current = serializers.SerializerMethodField()

    class Meta:
        model = Article
        fields = (
            "id",
            "project",
            "keyword",
            "title",
            "slug",
            "meta_description",
            "body_markdown",
            "body_html",
            "faq",
            "key_takeaways",
            "image_briefs",
            "generated_images",
            "experience_notes",
            "status",
            "approved_current",
            "approved_at",
            "rating",
            "quality_report",
            "writer_provider",
            "research_summary",
            "created_at",
            "updated_at",
        )
        read_only_fields = fields

    def get_approved_current(self, obj: Article) -> bool:
        if obj.status != ArticleStatus.APPROVED or not obj.approved_content_hash:
            return False
        current = compute_article_content_hash(
            title=obj.title,
            meta_description=obj.meta_description,
            body_markdown=obj.body_markdown,
        )
        return current == obj.approved_content_hash


class ArticleCreateSerializer(serializers.Serializer):
    project_id = serializers.UUIDField(required=False)
    keyword = serializers.CharField(max_length=255)
    title = serializers.CharField(max_length=300)
    meta_description = serializers.CharField(required=False, default="", allow_blank=True)
    body_markdown = serializers.CharField(required=False, default="", allow_blank=True)
    faq = serializers.ListField(required=False, default=list)
    key_takeaways = serializers.ListField(required=False, default=list)
    experience_notes = serializers.CharField(required=False, default="", allow_blank=True)


class ArticleUpdateSerializer(serializers.Serializer):
    """Explicitly forbids setting status or approved_content_hash directly."""

    title = serializers.CharField(max_length=300, required=False)
    meta_description = serializers.CharField(required=False, allow_blank=True)
    body_markdown = serializers.CharField(required=False, allow_blank=True)
    faq = serializers.ListField(required=False)
    key_takeaways = serializers.ListField(required=False)
    experience_notes = serializers.CharField(required=False, allow_blank=True)
    note = serializers.CharField(max_length=255, required=False, default="Manual edit")

    def validate(self, attrs):
        for forbidden in ("status", "approved_content_hash", "approved_by", "approved_at"):
            if forbidden in self.initial_data:
                raise serializers.ValidationError(
                    {forbidden: "Direct status or approval hash updates are forbidden. Use the approval workflow."}
                )
        return attrs


class ArticleRatingSerializer(serializers.Serializer):
    rating = serializers.IntegerField(min_value=1, max_value=5)


class ArticleRefreshSerializer(serializers.Serializer):
    new_questions = serializers.ListField(child=serializers.CharField(), required=False, default=list)
