from django.utils.text import slugify
from rest_framework import serializers

from content.models import (
    BlogCategory,
    BlogPost,
    CallbackRequest,
    ContactInquiry,
    StoreContactInfo,
)
from content.services import notify_callback_request, notify_contact_inquiry
from core.utils import build_media_url


class BlogCategorySerializer(serializers.ModelSerializer):
    """Public serializer for blog category navigation tabs."""

    class Meta:
        model = BlogCategory
        fields = ["id", "name", "slug", "sort_order"]


class BlogPostSummarySerializer(serializers.ModelSerializer):
    """Compact blog post card serializer for homepage preview and /blog feed."""

    category = serializers.CharField(source="category.name", read_only=True)
    category_slug = serializers.CharField(source="category.slug", read_only=True)
    featured_image = serializers.SerializerMethodField()

    class Meta:
        model = BlogPost
        fields = [
            "id",
            "title",
            "short_title",
            "slug",
            "category",
            "category_slug",
            "author_name",
            "excerpt",
            "featured_image",
            "read_time",
            "tags",
            "is_featured",
            "published_at",
        ]

    def get_featured_image(self, obj):
        return build_media_url(self.context.get("request"), obj.featured_image)


class BlogPostDetailSerializer(BlogPostSummarySerializer):
    """Full blog article serializer with structured sections and related articles."""

    related_posts = serializers.SerializerMethodField()

    class Meta(BlogPostSummarySerializer.Meta):
        fields = [
            *BlogPostSummarySerializer.Meta.fields,
            "content_blocks",
            "related_posts",
        ]

    def get_related_posts(self, obj):
        qs = (
            BlogPost.objects.select_related("category")
            .filter(is_published=True)
            .exclude(pk=obj.pk)
            .order_by("-published_at")[:3]
        )
        return BlogPostSummarySerializer(qs, many=True, context=self.context).data


class ContactInquirySerializer(serializers.ModelSerializer):
    """Public contact-us inquiry creation serializer with notification dispatch."""

    class Meta:
        model = ContactInquiry
        fields = ["id", "name", "email", "subject", "message", "status", "created_at"]
        read_only_fields = ["id", "status", "created_at"]

    def validate_name(self, value):
        cleaned = value.strip()
        if not cleaned:
            raise serializers.ValidationError("Name is required.")
        return cleaned

    def validate_subject(self, value):
        cleaned = value.strip()
        if not cleaned:
            raise serializers.ValidationError("Subject is required.")
        return cleaned

    def validate_message(self, value):
        cleaned = value.strip()
        if not cleaned:
            raise serializers.ValidationError("Message is required.")
        return cleaned

    def create(self, validated_data):
        inquiry = super().create(validated_data)
        notify_contact_inquiry(inquiry)
        return inquiry


class CallbackRequestSerializer(serializers.ModelSerializer):
    """Public callback request creation serializer with notification dispatch."""

    class Meta:
        model = CallbackRequest
        fields = ["id", "name", "phone", "topic", "status", "created_at"]
        read_only_fields = ["id", "status", "created_at"]

    def validate_name(self, value):
        cleaned = value.strip()
        if not cleaned:
            raise serializers.ValidationError("Name is required.")
        return cleaned

    def validate_phone(self, value):
        cleaned = value.strip()
        if len(cleaned) < 6:
            raise serializers.ValidationError("Please enter a valid phone number.")
        return cleaned

    def create(self, validated_data):
        callback = super().create(validated_data)
        notify_callback_request(callback)
        return callback


class StoreContactInfoSerializer(serializers.ModelSerializer):
    """Serializer exposing storefront address, phone number, and email from database."""

    class Meta:
        model = StoreContactInfo
        fields = ["id", "address", "phone_number", "email_address", "updated_at"]
        read_only_fields = ["id", "updated_at"]


class StoreInfoSerializer(serializers.Serializer):
    """Read-only storefront contact metadata and policy copy serializer."""

    name = serializers.CharField()
    address = serializers.CharField(allow_blank=True)
    phones = serializers.ListField(child=serializers.CharField())
    email = serializers.EmailField(allow_blank=True)
    hours = serializers.DictField()
    policies = serializers.DictField()


class AdminBlogCategorySerializer(serializers.ModelSerializer):
    """Staff-only CRUD serializer for BlogCategory."""

    slug = serializers.SlugField(required=False, allow_blank=True)

    class Meta:
        model = BlogCategory
        fields = ["id", "name", "slug", "sort_order", "is_active", "created_at", "updated_at"]
        read_only_fields = ["id", "created_at", "updated_at"]

    def validate(self, attrs):
        if not attrs.get("slug") and attrs.get("name") and not self.instance:
            attrs["slug"] = slugify(attrs["name"])
        return attrs


class AdminBlogPostSerializer(serializers.ModelSerializer):
    """Staff-only CRUD serializer for BlogPost authoring & publishing."""

    slug = serializers.SlugField(required=False, allow_blank=True)

    class Meta:
        model = BlogPost
        fields = [
            "id",
            "category",
            "author",
            "author_name",
            "title",
            "short_title",
            "slug",
            "excerpt",
            "content_blocks",
            "featured_image",
            "read_time",
            "tags",
            "is_featured",
            "is_published",
            "published_at",
            "created_at",
            "updated_at",
        ]
        read_only_fields = ["id", "created_at", "updated_at"]

    def validate(self, attrs):
        if not attrs.get("slug") and attrs.get("title") and not self.instance:
            attrs["slug"] = slugify(attrs["title"])
        return attrs


class AdminContactInquiryStatusSerializer(serializers.ModelSerializer):
    """Staff-only status update serializer for ContactInquiry."""

    class Meta:
        model = ContactInquiry
        fields = ["id", "name", "email", "subject", "message", "status", "created_at", "updated_at"]
        read_only_fields = ["id", "name", "email", "subject", "message", "created_at", "updated_at"]


class AdminCallbackRequestStatusSerializer(serializers.ModelSerializer):
    """Staff-only status update serializer for CallbackRequest."""

    class Meta:
        model = CallbackRequest
        fields = ["id", "name", "phone", "topic", "status", "created_at", "updated_at"]
        read_only_fields = ["id", "name", "phone", "topic", "created_at", "updated_at"]