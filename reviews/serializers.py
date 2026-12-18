from rest_framework import serializers

from reviews.models import Review


class ReviewSerializer(serializers.ModelSerializer):
    """Public and authenticated read serializer for product reviews."""

    product_id = serializers.UUIDField(source="product.id", read_only=True)
    user_id = serializers.UUIDField(source="user.id", read_only=True)

    class Meta:
        model = Review
        fields = [
            "id",
            "product_id",
            "user_id",
            "author_name",
            "rating",
            "comment",
            "is_approved",
            "created_at",
            "updated_at",
        ]


class ReviewCreateSerializer(serializers.ModelSerializer):
    """Create serializer for authenticated product reviews (one review per user/product)."""

    author_name = serializers.CharField(max_length=120, required=False, allow_blank=True)
    author = serializers.CharField(max_length=120, required=False, allow_blank=True, write_only=True)
    rating = serializers.IntegerField(min_value=1, max_value=5)

    class Meta:
        model = Review
        fields = ["author_name", "author", "rating", "comment"]

    def validate_comment(self, value):
        cleaned = value.strip()
        if not cleaned:
            raise serializers.ValidationError("Review comment cannot be empty.")
        return cleaned

    def validate(self, attrs):
        request = self.context["request"]
        product = self.context["product"]
        user = request.user

        if Review.objects.filter(product=product, user=user).exists():
            raise serializers.ValidationError(
                {"product": "You have already submitted a review for this product."}
            )

        author_alias = attrs.pop("author", "")
        raw_name = (attrs.get("author_name") or author_alias or "").strip()
        if not raw_name:
            raw_name = (user.get_full_name() or user.email.split("@")[0]).strip()
        attrs["author_name"] = raw_name[:120]
        return attrs

    def create(self, validated_data):
        return Review.objects.create(
            product=self.context["product"],
            user=self.context["request"].user,
            **validated_data,
        )


class ReviewUpdateSerializer(serializers.ModelSerializer):
    """Update serializer allowing owners to edit their review rating, comment, or author_name."""

    author_name = serializers.CharField(max_length=120, required=False, allow_blank=True)
    rating = serializers.IntegerField(min_value=1, max_value=5, required=False)
    comment = serializers.CharField(required=False)

    class Meta:
        model = Review
        fields = ["author_name", "rating", "comment"]

    def validate_author_name(self, value):
        cleaned = value.strip()
        if not cleaned:
            raise serializers.ValidationError("Author name cannot be blank.")
        return cleaned

    def validate_comment(self, value):
        cleaned = value.strip()
        if not cleaned:
            raise serializers.ValidationError("Review comment cannot be empty.")
        return cleaned


class AdminReviewModerationSerializer(serializers.ModelSerializer):
    """Staff-only review moderation serializer for toggling is_approved."""

    class Meta:
        model = Review
        fields = [
            "id",
            "product_id",
            "user_id",
            "author_name",
            "rating",
            "comment",
            "is_approved",
            "created_at",
            "updated_at",
        ]
        read_only_fields = [
            "id",
            "product_id",
            "user_id",
            "author_name",
            "rating",
            "comment",
            "created_at",
            "updated_at",
        ]