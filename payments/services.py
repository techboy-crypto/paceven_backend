import secrets
from django.db import transaction
from rest_framework.exceptions import ValidationError

from orders.models import Order
from payments.models import Payment

PAYMENT_METHODS_CATALOG = [
    {
        "code": Payment.Provider.MPESA,
        "title": "M-Pesa Mobile Money",
        "subtitle": "Instant STK push prompt to your Safaricom M-Pesa phone number",
        "supports_stk_push": True,
    },
    {
        "code": Payment.Provider.CARD,
        "title": "Visa / Mastercard",
        "subtitle": "Pay securely using debit or credit card",
        "supports_stk_push": False,
    },
    {
        "code": Payment.Provider.COD,
        "title": "Pay on Delivery",
        "subtitle": "Cash or mobile transfer upon courier arrival",
        "supports_stk_push": False,
    },
]


def _generate_transaction_id():
    return f"TXN-{secrets.token_hex(6).upper()}"


@transaction.atomic
def initiate_order_payment(*, order, user, provider, phone="", idempotency_key=None):
    """
    Initiate a payment attempt via the selected provider adapter.
    Supports idempotent retries when idempotency_key is supplied.
    """
    if idempotency_key:
        existing = Payment.objects.filter(
            idempotency_key=idempotency_key,
            user=user,
            order=order,
        ).first()
        if existing:
            return existing, False

    locked_order = Order.objects.select_for_update().get(pk=order.pk)
    if locked_order.status in (Order.Status.PAID, Order.Status.CANCELLED, Order.Status.DELIVERED):
        raise ValidationError(
            {"order": f"Cannot initiate payment for order in '{locked_order.status}' status."}
        )

    tx_id = _generate_transaction_id()
    raw_payload = {"mode": "sandbox"}

    if provider == Payment.Provider.MPESA:
        target_phone = (phone or locked_order.customer_phone).strip()
        if not target_phone:
            raise ValidationError({"phone": "Phone number is required for M-Pesa STK push."})
        provider_ref = f"ws_CO_{secrets.token_hex(5).upper()}"
        payment_status = Payment.Status.PENDING
        raw_payload["phone"] = target_phone
        raw_payload["stk_message"] = f"STK push simulated for {target_phone}"
    elif provider == Payment.Provider.CARD:
        provider_ref = f"pi_{secrets.token_hex(8)}"
        payment_status = Payment.Status.PENDING
        raw_payload["client_secret"] = f"{provider_ref}_secret_sandbox"
    else:
        # Cash / Pay on Delivery confirms order for dispatch processing
        provider_ref = f"COD-{locked_order.order_number}"
        payment_status = Payment.Status.PENDING
        if locked_order.status == Order.Status.PENDING:
            locked_order.status = Order.Status.PROCESSING
            locked_order.save(update_fields=["status", "updated_at"])

    payment = Payment.objects.create(
        transaction_id=tx_id,
        order=locked_order,
        user=user,
        provider=provider,
        amount=locked_order.total,
        currency="KES",
        status=payment_status,
        provider_reference=provider_ref,
        idempotency_key=idempotency_key or None,
        raw_payload=raw_payload,
    )
    return payment, True


@transaction.atomic
def process_payment_webhook(*, provider, payload):
    """
    Idempotently process signed gateway webhook callbacks and update Order status.
    Returns (payment, already_processed).
    """
    tx_id = (payload.get("transaction_id") or "").strip()
    provider_ref = (payload.get("provider_reference") or "").strip()
    event_status = (payload.get("status") or "").strip().lower()

    if event_status not in (Payment.Status.SUCCEEDED, Payment.Status.FAILED):
        raise ValidationError({"status": "Webhook status must be 'succeeded' or 'failed'."})

    query = Payment.objects.select_for_update().filter(provider=provider)
    if tx_id:
        payment = query.filter(transaction_id=tx_id).first()
    elif provider_ref:
        payment = query.filter(provider_reference=provider_ref).first()
    else:
        raise ValidationError(
            {"transaction_id": "Either transaction_id or provider_reference is required."}
        )

    if not payment:
        raise ValidationError({"transaction_id": "Matching payment transaction not found."})

    # Idempotency guard: terminal payment states cannot be re-applied
    if payment.status in (
        Payment.Status.SUCCEEDED,
        Payment.Status.FAILED,
        Payment.Status.REFUNDED,
    ):
        return payment, True

    locked_order = Order.objects.select_for_update().get(pk=payment.order_id)

    if provider_ref:
        payment.provider_reference = provider_ref
    payment.raw_payload = {**(payment.raw_payload or {}), "webhook": payload}
    payment.status = event_status
    payment.save(update_fields=["status", "provider_reference", "raw_payload", "updated_at"])

    if event_status == Payment.Status.SUCCEEDED:
        if locked_order.status in (Order.Status.PENDING, Order.Status.PROCESSING):
            locked_order.status = Order.Status.PAID
            locked_order.save(update_fields=["status", "updated_at"])

    return payment, False
