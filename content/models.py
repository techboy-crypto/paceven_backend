from django.conf import settings
from django.db import models
from django.utils import timezone

from core.models import BaseUUIDModel


class BlogCategory(BaseUUIDModel):
    """Editorial category for grouping storefront blog articles."""

    name = models.CharField(max_length=100, unique=True)
    slug = models.SlugField(max_length=110, unique=True, db_index=True)
    sort_order = models.PositiveSmallIntegerField(default=0)
    is_active = models.BooleanField(default=True, db_index=True)

    class Meta:
        ordering = ["sort_order", "name"]
        verbose_name_plural = "Blog categories"

    def __str__(self):
        return self.name


class BlogPost(BaseUUIDModel):
    """Rich structured editorial guide or announcement published on the blog."""

    category = models.ForeignKey(
        BlogCategory,
        on_delete=models.PROTECT,
        related_name="posts",
    )
    author = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="blog_posts",
    )
    author_name = models.CharField(max_length=120, default="Paceven Hardware Lab")
    title = models.CharField(max_length=255)
    short_title = models.CharField(max_length=200, blank=True, default="")
    slug = models.SlugField(max_length=260, unique=True, db_index=True)
    excerpt = models.TextField(blank=True, default="")
    content_blocks = models.JSONField(default=list, blank=True)
    featured_image = models.ImageField(upload_to="blog/", null=True, blank=True)
    read_time = models.CharField(max_length=40, default="5 min read")
    tags = models.JSONField(default=list, blank=True)
    is_featured = models.BooleanField(default=False, db_index=True)
    is_published = models.BooleanField(default=True, db_index=True)
    published_at = models.DateTimeField(default=timezone.now, db_index=True)

    class Meta:
        ordering = ["-is_featured", "-published_at", "-created_at"]
        indexes = [
            models.Index(
                fields=["is_published", "-published_at"],
                name="blog_pub_date_idx",
            ),
        ]

    def __str__(self):
        return self.title


class ContactInquiry(BaseUUIDModel):
    """Customer message submitted from the storefront Contact Us page."""

    class Status(models.TextChoices):
        NEW = "new", "New"
        RESOLVED = "resolved", "Resolved"

    name = models.CharField(max_length=160)
    email = models.EmailField()
    subject = models.CharField(max_length=200)
    message = models.TextField()
    status = models.CharField(
        max_length=20,
        choices=Status.choices,
        default=Status.NEW,
        db_index=True,
    )

    class Meta:
        ordering = ["-created_at"]
        verbose_name_plural = "Contact inquiries"
        indexes = [
            models.Index(fields=["status", "-created_at"], name="contact_status_idx"),
        ]

    def __str__(self):
        return f"{self.subject} ({self.email})"


class CallbackRequest(BaseUUIDModel):
    """Customer phone callback lead submitted via RequestCallModal."""

    class Status(models.TextChoices):
        NEW = "new", "New"
        CALLED = "called", "Called"

    name = models.CharField(max_length=160)
    phone = models.CharField(max_length=40)
    topic = models.CharField(max_length=120, default="Product inquiry")
    status = models.CharField(
        max_length=20,
        choices=Status.choices,
        default=Status.NEW,
        db_index=True,
    )

    class Meta:
        ordering = ["-created_at"]
        indexes = [
            models.Index(fields=["status", "-created_at"], name="callback_status_idx"),
        ]

    def __str__(self):
        return f"{self.name} ({self.phone}) - {self.topic}"


class NotificationLog(BaseUUIDModel):
    """Audit log of outbound customer/admin email & SMS notifications."""

    class Channel(models.TextChoices):
        EMAIL = "email", "Email"
        SMS = "sms", "SMS"

    class Status(models.TextChoices):
        QUEUED = "queued", "Queued"
        SENT = "sent", "Sent"
        FAILED = "failed", "Failed"

    channel = models.CharField(
        max_length=16,
        choices=Channel.choices,
        default=Channel.EMAIL,
    )
    recipient = models.CharField(max_length=255)
    subject = models.CharField(max_length=255)
    body = models.TextField(blank=True, default="")
    status = models.CharField(
        max_length=16,
        choices=Status.choices,
        default=Status.QUEUED,
        db_index=True,
    )
    error_message = models.TextField(blank=True, default="")
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="notifications",
    )
    order = models.ForeignKey(
        "orders.Order",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="notifications",
    )

    class Meta:
        ordering = ["-created_at"]
        indexes = [
            models.Index(fields=["status", "-created_at"], name="notif_status_idx"),
        ]

    def __str__(self):
        return f"[{self.channel}:{self.status}] {self.recipient} - {self.subject}"


class StoreContactInfo(BaseUUIDModel):
    """Dynamic storefront address, phone, and email managed from Django Admin."""

    address = models.CharField(max_length=255)
    phone_number = models.CharField(max_length=40)
    email_address = models.EmailField()

    class Meta:
        verbose_name = "Contact Information"
        verbose_name_plural = "Contact Information"
        ordering = ["-updated_at", "-created_at"]

    def __str__(self):
        return f"{self.address} | {self.phone_number} | {self.email_address}"
