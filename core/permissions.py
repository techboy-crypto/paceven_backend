import hashlib
import hmac
import uuid
from django.conf import settings
from rest_framework.exceptions import ValidationError
from rest_framework.permissions import BasePermission


def parse_cart_session_header(request):
    """Parse optional X-Cart-Session UUID header, raising ValidationError if malformed."""
    raw = request.headers.get("X-Cart-Session")
    if not raw:
        return None
    try:
        return uuid.UUID(str(raw).strip())
    except ValueError as exc:
        raise ValidationError({"X-Cart-Session": "Must be a valid UUID."}) from exc


class IsOwner(BasePermission):
    """Object-level permission allowing access only to the resource owner."""

    def has_object_permission(self, request, view, obj):
        owner = getattr(obj, "user", None)
        return bool(request.user and request.user.is_authenticated and owner == request.user)


class IsCartOwnerOrGuest(BasePermission):
    """
    Authorize cart access for authenticated users or guests carrying X-Cart-Session.
    Rejects requests that supply an invalid UUID in X-Cart-Session.
    """

    def has_permission(self, request, view):
        if request.user and request.user.is_authenticated:
            return True
        # Validate header format upfront if provided
        parse_cart_session_header(request)
        return True

    def has_object_permission(self, request, view, obj):
        cart = getattr(obj, "cart", obj)
        if request.user and request.user.is_authenticated:
            return cart.user_id == request.user.id
        session_uuid = parse_cart_session_header(request)
        return bool(session_uuid and cart.session_token == session_uuid)


class VerifyGatewaySignature(BasePermission):
    """Verify HMAC-SHA256 X-Webhook-Signature header on payment gateway callbacks."""

    message = "Invalid or missing payment gateway signature."

    def has_permission(self, request, view):
        provided = (request.headers.get("X-Webhook-Signature") or "").strip()
        if not provided:
            return False
        secret = getattr(settings, "PAYMENT_WEBHOOK_SECRET", "").encode("utf-8")
        expected = hmac.new(secret, request.body or b"", hashlib.sha256).hexdigest()
        return hmac.compare_digest(provided.lower(), expected.lower())
