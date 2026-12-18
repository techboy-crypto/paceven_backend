import logging
from django.conf import settings
from django.contrib.auth.tokens import default_token_generator
from django.core.mail import send_mail
from django.db import transaction
from django.utils.encoding import force_bytes, force_str
from django.utils.http import urlsafe_base64_decode, urlsafe_base64_encode

from accounts.models import CustomerProfile, ShippingAddress, User
from accounts.tokens import email_verification_token_generator

logger = logging.getLogger("core")


def send_verification_email(user):
    """Dispatch an email verification token to a newly registered customer."""
    uid = urlsafe_base64_encode(force_bytes(user.pk))
    token = email_verification_token_generator.make_token(user)
    try:
        send_mail(
            subject="Verify your DukaTech account email",
            message=(
                f"Hello {user.first_name},\n\n"
                f"Use the verification credentials below to verify your email:\n"
                f"uid={uid}\ntoken={token}\n"
            ),
            from_email=settings.DEFAULT_FROM_EMAIL,
            recipient_list=[user.email],
            fail_silently=False,
        )
    except Exception as exc:
        logger.warning("Failed to dispatch verification email for %s: %s", user.email, exc)
    return uid, token


def send_password_reset_email(user):
    """Dispatch a password reset token to an active user."""
    uid = urlsafe_base64_encode(force_bytes(user.pk))
    token = default_token_generator.make_token(user)
    try:
        send_mail(
            subject="DukaTech password reset instructions",
            message=(
                f"Hello {user.first_name},\n\n"
                f"Use the password reset credentials below:\n"
                f"uid={uid}\ntoken={token}\n"
            ),
            from_email=settings.DEFAULT_FROM_EMAIL,
            recipient_list=[user.email],
            fail_silently=False,
        )
    except Exception as exc:
        logger.warning("Failed to dispatch password reset email for %s: %s", user.email, exc)
    return uid, token


def decode_uid_and_get_user(uid):
    """Decode base64 user primary key and return matching active User or None."""
    try:
        user_id = force_str(urlsafe_base64_decode(uid))
        return User.objects.select_related("profile").get(pk=user_id, is_active=True)
    except Exception:
        return None


@transaction.atomic
def create_customer_account(*, email, password, first_name, last_name, phone="", company=""):
    """Atomically create User + CustomerProfile and trigger verification email."""
    user = User.objects.create_user(
        email=email,
        password=password,
        first_name=first_name.strip(),
        last_name=last_name.strip(),
    )
    CustomerProfile.objects.create(
        user=user,
        phone=phone.strip(),
        company=company.strip(),
    )
    send_verification_email(user)
    return user


@transaction.atomic
def create_shipping_address(*, user, validated_data):
    """Create a ShippingAddress, auto-defaulting the first or atomically switching default."""
    existing_qs = ShippingAddress.objects.select_for_update().filter(user=user)
    has_existing = existing_qs.exists()
    make_default = not has_existing or bool(validated_data.get("is_default", False))

    if make_default and has_existing:
        existing_qs.filter(is_default=True).update(is_default=False)

    data = dict(validated_data)
    data["is_default"] = make_default
    return ShippingAddress.objects.create(user=user, **data)


@transaction.atomic
def update_shipping_address(*, address, validated_data):
    """Update a ShippingAddress and atomically enforce single default flag."""
    if validated_data.get("is_default") is True and not address.is_default:
        ShippingAddress.objects.select_for_update().filter(
            user=address.user, is_default=True
        ).exclude(pk=address.pk).update(is_default=False)

    for attr, value in validated_data.items():
        setattr(address, attr, value)
    address.save()
    return address


@transaction.atomic
def set_default_shipping_address(*, address):
    """Atomically promote the target address to the user's sole default address."""
    ShippingAddress.objects.select_for_update().filter(
        user=address.user, is_default=True
    ).exclude(pk=address.pk).update(is_default=False)
    if not address.is_default:
        address.is_default = True
        address.save(update_fields=["is_default", "updated_at"])
    return address


@transaction.atomic
def delete_shipping_address(*, address):
    """Delete an address and promote the most recent remaining address if needed."""
    user = address.user
    was_default = address.is_default
    address.delete()
    if was_default:
        fallback = ShippingAddress.objects.filter(user=user).order_by("-created_at").first()
        if fallback:
            fallback.is_default = True
            fallback.save(update_fields=["is_default", "updated_at"])
