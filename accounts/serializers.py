from django.contrib.auth import authenticate
from django.contrib.auth.password_validation import validate_password
from django.contrib.auth.tokens import default_token_generator
from django.db import transaction
from rest_framework import serializers
from rest_framework.exceptions import AuthenticationFailed
from rest_framework_simplejwt.exceptions import InvalidToken, TokenError
from rest_framework_simplejwt.serializers import TokenRefreshSerializer
from rest_framework_simplejwt.tokens import RefreshToken

from accounts.models import CustomerProfile, ShippingAddress, User
from accounts.services import (
    create_customer_account,
    create_shipping_address,
    decode_uid_and_get_user,
    send_password_reset_email,
    update_shipping_address,
)
from accounts.tokens import email_verification_token_generator


def _validate_password_pair(password, confirm_password=None, user=None):
    """Validate optional confirmation match and Django password complexity rules."""
    if confirm_password is not None and password != confirm_password:
        raise serializers.ValidationError({"confirm_password": "Passwords do not match."})
    validate_password(password, user=user)


class UserProfileSerializer(serializers.ModelSerializer):
    """Read serializer combining User identity and CustomerProfile fields."""

    phone = serializers.CharField(source="profile.phone", read_only=True, default="")
    company = serializers.CharField(source="profile.company", read_only=True, default="")
    avatar = serializers.SerializerMethodField()

    class Meta:
        model = User
        fields = [
            "id",
            "email",
            "first_name",
            "last_name",
            "phone",
            "company",
            "avatar",
            "is_email_verified",
            "date_joined",
        ]
        read_only_fields = fields

    def get_avatar(self, obj):
        profile = getattr(obj, "profile", None)
        if not profile or not profile.avatar:
            return None
        request = self.context.get("request")
        url = profile.avatar.url
        return request.build_absolute_uri(url) if request else url


class CustomerProfileUpdateSerializer(serializers.Serializer):
    """Write serializer for updating authenticated customer details."""

    first_name = serializers.CharField(max_length=150, required=False)
    last_name = serializers.CharField(max_length=150, required=False)
    phone = serializers.CharField(max_length=30, required=False, allow_blank=True)
    company = serializers.CharField(max_length=150, required=False, allow_blank=True)
    avatar = serializers.ImageField(required=False, allow_null=True)

    def validate_first_name(self, value):
        cleaned = value.strip()
        if not cleaned:
            raise serializers.ValidationError("First name cannot be blank.")
        return cleaned

    def validate_last_name(self, value):
        cleaned = value.strip()
        if not cleaned:
            raise serializers.ValidationError("Last name cannot be blank.")
        return cleaned

    @transaction.atomic
    def update(self, instance, validated_data):
        user_fields = []
        for field in ("first_name", "last_name"):
            if field in validated_data:
                setattr(instance, field, validated_data[field])
                user_fields.append(field)
        if user_fields:
            instance.save(update_fields=[*user_fields, "updated_at"])

        profile, _ = CustomerProfile.objects.get_or_create(user=instance)
        profile_fields = []
        for field in ("phone", "company", "avatar"):
            if field in validated_data:
                value = validated_data[field]
                setattr(profile, field, value.strip() if isinstance(value, str) else value)
                profile_fields.append(field)
        if profile_fields:
            profile.save(update_fields=[*profile_fields, "updated_at"])

        return instance


class RegisterSerializer(serializers.Serializer):
    """Customer registration payload validator and creator."""

    first_name = serializers.CharField(max_length=150)
    last_name = serializers.CharField(max_length=150)
    email = serializers.EmailField()
    phone = serializers.CharField(max_length=30, required=False, allow_blank=True, default="")
    company = serializers.CharField(max_length=150, required=False, allow_blank=True, default="")
    password = serializers.CharField(write_only=True, style={"input_type": "password"})
    confirm_password = serializers.CharField(
        write_only=True,
        required=False,
        style={"input_type": "password"},
    )

    def validate_first_name(self, value):
        cleaned = value.strip()
        if not cleaned:
            raise serializers.ValidationError("First name is required.")
        return cleaned

    def validate_last_name(self, value):
        cleaned = value.strip()
        if not cleaned:
            raise serializers.ValidationError("Last name is required.")
        return cleaned

    def validate_email(self, value):
        normalized = value.strip().lower()
        if User.objects.filter(email__iexact=normalized).exists():
            raise serializers.ValidationError("A user with this email already exists.")
        return normalized

    def validate(self, attrs):
        temp_user = User(
            email=attrs["email"],
            first_name=attrs["first_name"],
            last_name=attrs["last_name"],
        )
        _validate_password_pair(
            attrs["password"],
            attrs.get("confirm_password"),
            user=temp_user,
        )
        return attrs

    def create(self, validated_data):
        validated_data.pop("confirm_password", None)
        return create_customer_account(**validated_data)


class LoginSerializer(serializers.Serializer):
    """Email and password credential validator."""

    email = serializers.EmailField()
    password = serializers.CharField(write_only=True, style={"input_type": "password"})

    def validate(self, attrs):
        email = attrs["email"].strip().lower()
        password = attrs["password"]
        user = authenticate(
            request=self.context.get("request"),
            username=email,
            password=password,
        )
        if not user:
            raise AuthenticationFailed("Invalid email or password.")
        if not user.is_active:
            raise AuthenticationFailed("This account is disabled.")
        attrs["user"] = user
        return attrs


class TokenRefreshPayloadSerializer(TokenRefreshSerializer):
    """Expose SimpleJWT token refresh rotation inside GenericAPIView."""

    def validate(self, attrs):
        try:
            return super().validate(attrs)
        except TokenError as exc:
            raise InvalidToken(exc.args[0] if exc.args else "Token is invalid or expired.") from exc


class LogoutSerializer(serializers.Serializer):
    """Blacklist the supplied refresh token on logout."""

    refresh = serializers.CharField()

    def save(self, **kwargs):
        token_str = self.validated_data["refresh"]
        try:
            token = RefreshToken(token_str)
            token.blacklist()
        except TokenError as exc:
            raise serializers.ValidationError(
                {"refresh": "Token is invalid or has already been blacklisted."}
            ) from exc


class ForgotPasswordSerializer(serializers.Serializer):
    """Accept email for password reset without exposing account existence."""

    email = serializers.EmailField()

    def save(self, **kwargs):
        email = self.validated_data["email"].strip().lower()
        user = User.objects.filter(email__iexact=email, is_active=True).first()
        if user:
            send_password_reset_email(user)


class ResetPasswordSerializer(serializers.Serializer):
    """Validate UID + reset token and apply new password."""

    uid = serializers.CharField()
    token = serializers.CharField()
    new_password = serializers.CharField(write_only=True, style={"input_type": "password"})
    confirm_password = serializers.CharField(
        write_only=True,
        required=False,
        style={"input_type": "password"},
    )

    def validate(self, attrs):
        user = decode_uid_and_get_user(attrs["uid"])
        if not user or not default_token_generator.check_token(user, attrs["token"]):
            raise serializers.ValidationError({"token": "Invalid or expired password reset token."})
        _validate_password_pair(
            attrs["new_password"],
            attrs.get("confirm_password"),
            user=user,
        )
        attrs["user"] = user
        return attrs

    def save(self, **kwargs):
        user = self.validated_data["user"]
        user.set_password(self.validated_data["new_password"])
        user.save(update_fields=["password", "updated_at"])
        return user


class VerifyEmailSerializer(serializers.Serializer):
    """Validate UID + single-use email verification token."""

    uid = serializers.CharField()
    token = serializers.CharField()

    def validate(self, attrs):
        user = decode_uid_and_get_user(attrs["uid"])
        if not user or not email_verification_token_generator.check_token(user, attrs["token"]):
            raise serializers.ValidationError({"token": "Invalid or expired verification token."})
        attrs["user"] = user
        return attrs

    def save(self, **kwargs):
        user = self.validated_data["user"]
        if not user.is_email_verified:
            user.is_email_verified = True
            user.save(update_fields=["is_email_verified", "updated_at"])
        return user


class ChangePasswordSerializer(serializers.Serializer):
    """Authenticated password change requiring current password verification."""

    current_password = serializers.CharField(write_only=True, style={"input_type": "password"})
    new_password = serializers.CharField(write_only=True, style={"input_type": "password"})
    confirm_password = serializers.CharField(
        write_only=True,
        required=False,
        style={"input_type": "password"},
    )

    def validate_current_password(self, value):
        user = self.context["request"].user
        if not user.check_password(value):
            raise serializers.ValidationError("Current password is incorrect.")
        return value

    def validate(self, attrs):
        user = self.context["request"].user
        _validate_password_pair(
            attrs["new_password"],
            attrs.get("confirm_password"),
            user=user,
        )
        return attrs

    def save(self, **kwargs):
        user = self.context["request"].user
        user.set_password(self.validated_data["new_password"])
        user.save(update_fields=["password", "updated_at"])
        return user


class ShippingAddressSerializer(serializers.ModelSerializer):
    """Serializer for customer shipping address book CRUD."""

    full_name = serializers.CharField(max_length=160, required=False, allow_blank=True)
    country = serializers.CharField(max_length=100, required=False, default="Kenya")

    class Meta:
        model = ShippingAddress
        fields = [
            "id",
            "label",
            "full_name",
            "phone",
            "street",
            "city",
            "country",
            "postal_code",
            "is_default",
            "created_at",
            "updated_at",
        ]
        read_only_fields = ["id", "created_at", "updated_at"]

    def validate_label(self, value):
        cleaned = value.strip()
        if not cleaned:
            raise serializers.ValidationError("Address label is required.")
        return cleaned

    def validate_street(self, value):
        cleaned = value.strip()
        if not cleaned:
            raise serializers.ValidationError("Street address is required.")
        return cleaned

    def validate_city(self, value):
        cleaned = value.strip()
        if not cleaned:
            raise serializers.ValidationError("City is required.")
        return cleaned

    def validate(self, attrs):
        request = self.context.get("request")
        if self.instance is None:
            full_name = (attrs.get("full_name") or "").strip()
            if not full_name and request and request.user.is_authenticated:
                full_name = request.user.get_full_name()
            if not full_name:
                raise serializers.ValidationError({"full_name": "Full name is required."})
            attrs["full_name"] = full_name
        elif "full_name" in attrs:
            cleaned = attrs["full_name"].strip()
            if not cleaned:
                raise serializers.ValidationError({"full_name": "Full name cannot be blank."})
            attrs["full_name"] = cleaned
        return attrs

    def create(self, validated_data):
        return create_shipping_address(
            user=self.context["request"].user,
            validated_data=validated_data,
        )

    def update(self, instance, validated_data):
        return update_shipping_address(
            address=instance,
            validated_data=validated_data,
        )
