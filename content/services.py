from copy import deepcopy
import logging
from django.conf import settings
from django.core.mail import send_mail

from content.models import NotificationLog, StoreContactInfo

logger = logging.getLogger("content")

STORE_INFO_PAYLOAD = {
    "name": "Paceven Electronics",
    "address": "Tech Hub Plaza M2, Kimathi Way, Nairobi CBD",
    "phones": ["+254 700 123 456", "+254 711 987 654"],
    "email": "hello@paceven.co.ke",
    "hours": {
        "weekdays": "Mon–Fri: 8:00 a.m – 5:30 p.m",
        "saturday": "Sat: 9:00 a.m – 2:30 p.m",
        "sunday": "Closed",
    },
    "policies": {
        "delivery": {
            "title": "Delivery & Payment Information",
            "subtitle": "Transparent dispatch timelines and verified payment options.",
            "sections": [
                {
                    "heading": "Same-Day & Next-Day Courier",
                    "body": (
                        "Orders placed before 2:00 p.m EAT qualify for same-day dispatch within "
                        "Nairobi Metro (KSh 500 standard / KSh 1,200 express). Upcountry deliveries "
                        "reach Mombasa, Kisumu, Nakuru, and Eldoret within 24–48 hours."
                    ),
                },
                {
                    "heading": "Store Pickup",
                    "body": (
                        "Collect your order free of charge at Tech Hub Plaza M2, Kimathi Way "
                        "after receiving your ready-for-pickup confirmation."
                    ),
                },
                {
                    "heading": "Payment Options",
                    "body": (
                        "Pay seamlessly via M-Pesa Express STK push, Visa/Mastercard, "
                        "or Pay on Delivery across eligible orders."
                    ),
                },
            ],
        },
        "returns": {
            "title": "Returns & Manufacturer Warranty",
            "subtitle": "Shop confidently with verified electronics coverage.",
            "sections": [
                {
                    "heading": "7-Day Hassle-Free Return Window",
                    "body": (
                        "Items in unopened, factory-sealed packaging with original accessories "
                        "and receipt may be returned or exchanged within 7 days of delivery."
                    ),
                },
                {
                    "heading": "Official Distributor Warranty",
                    "body": (
                        "All laptops, monitors, printers, cameras, and appliances carry 12-to-24 "
                        "month manufacturer warranties serviced through authorized service centers."
                    ),
                },
            ],
        },
        "stores": {
            "title": "Store Locator",
            "subtitle": "Visit our Nairobi showroom and pickup counter.",
            "sections": [
                {
                    "heading": "Nairobi Flagship Pickup Desk",
                    "body": (
                        "Tech Hub Plaza M2, Kimathi Way, Nairobi CBD. Open Monday–Friday "
                        "8:00 a.m – 5:30 p.m and Saturday 9:00 a.m – 2:30 p.m."
                    ),
                },
                {
                    "heading": "Corporate & Enterprise Desk",
                    "body": (
                        "Dedicated B2B consultation for workstation rollouts, PoE networking "
                        "hardware, and structured office equipment quotes."
                    ),
                },
            ],
        },
        "about": {
            "title": "About Paceven Storefront",
            "subtitle": "Modern electronics shopping for workstations, networking, gaming, and imaging.",
            "sections": [
                {
                    "heading": "Our Electronics Catalog",
                    "body": (
                        "We curate computing hardware, mirrorless photography gear, gaming consoles, "
                        "enterprise networking switches, office printers, and smart home appliances."
                    ),
                },
                {
                    "heading": "Genuine Hardware & Local Support",
                    "body": (
                        "Every device is sourced through authorized regional distributors with "
                        "dedicated Nairobi pre-sales advice and warranty coordination."
                    ),
                },
            ],
        },
        "gift-certificates": {
            "title": "Gift Certificates",
            "subtitle": "Share tech flexibility with colleagues, family, and friends.",
            "sections": [
                {
                    "heading": "Use Code PACE10 or SAVE500 in Cart",
                    "body": (
                        "Apply promotional codes PACE10 (10% off), SAVE500 (KSh 500 off), or "
                        "TECH2026 (5% off) directly inside the Shopping Cart page."
                    ),
                },
            ],
        },
    },
}


def dispatch_notification(
    *,
    channel=NotificationLog.Channel.EMAIL,
    recipient,
    subject,
    body="",
    user=None,
    order=None,
):
    """Persist a NotificationLog entry and dispatch email/SMS notifications safely."""
    log_entry = NotificationLog.objects.create(
        channel=channel,
        recipient=recipient,
        subject=subject,
        body=body,
        status=NotificationLog.Status.QUEUED,
        user=user,
        order=order,
    )

    try:
        if channel == NotificationLog.Channel.EMAIL:
            send_mail(
                subject=subject,
                message=body,
                from_email=getattr(settings, "DEFAULT_FROM_EMAIL", "noreply@paceven.co.ke"),
                recipient_list=[recipient],
                fail_silently=False,
            )
        log_entry.status = NotificationLog.Status.SENT
        log_entry.save(update_fields=["status", "updated_at"])
    except Exception as exc:  # pragma: no cover - defensive SMTP fallback
        logger.warning("Notification dispatch failed for %s: %s", recipient, exc)
        log_entry.status = NotificationLog.Status.FAILED
        log_entry.error_message = str(exc)
        log_entry.save(update_fields=["status", "error_message", "updated_at"])

    return log_entry


def get_latest_contact_info():
    """Return the most recently created/updated StoreContactInfo record from the database."""
    return StoreContactInfo.objects.order_by("-updated_at", "-created_at").first()


def get_store_info_payload():
    """Build store metadata payload combining policies with DB-backed contact details."""
    payload = deepcopy(STORE_INFO_PAYLOAD)
    contact = get_latest_contact_info()
    if contact is not None:
        payload["address"] = contact.address
        payload["phones"] = [contact.phone_number] if contact.phone_number else []
        payload["email"] = contact.email_address
        payload["policies"]["delivery"]["sections"][1]["body"] = (
            f"Collect your order free of charge at {contact.address} "
            "after receiving your ready-for-pickup confirmation."
        )
        payload["policies"]["stores"]["sections"][0]["body"] = (
            f"{contact.address}. Open Monday–Friday "
            "8:00 a.m – 5:30 p.m and Saturday 9:00 a.m – 2:30 p.m."
        )
    else:
        payload["address"] = ""
        payload["phones"] = []
        payload["email"] = ""
    return payload


def notify_contact_inquiry(inquiry):
    """Send internal alert & customer confirmation logs for a new ContactInquiry."""
    support_email = getattr(settings, "STORE_SUPPORT_EMAIL", "hello@paceven.co.ke")
    dispatch_notification(
        channel=NotificationLog.Channel.EMAIL,
        recipient=support_email,
        subject=f"[Contact Inquiry] {inquiry.subject}",
        body=f"From: {inquiry.name} <{inquiry.email}>\n\n{inquiry.message}",
    )
    dispatch_notification(
        channel=NotificationLog.Channel.EMAIL,
        recipient=inquiry.email,
        subject=f"We received your message: {inquiry.subject}",
        body=(
            f"Hello {inquiry.name},\n\n"
            "Thank you for contacting Paceven. Our hardware support team will reply shortly."
        ),
    )


def notify_callback_request(callback):
    """Send internal support notification log for a new CallbackRequest."""
    support_email = getattr(settings, "STORE_SUPPORT_EMAIL", "hello@paceven.co.ke")
    dispatch_notification(
        channel=NotificationLog.Channel.EMAIL,
        recipient=support_email,
        subject=f"[Callback Request] {callback.topic} - {callback.name}",
        body=f"Customer: {callback.name}\nPhone: {callback.phone}\nTopic: {callback.topic}",
    )
