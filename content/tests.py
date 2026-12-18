from django.core import mail
from django.core.management import call_command
from django.urls import reverse
from rest_framework import status
from rest_framework.test import APITestCase

from content.models import BlogPost, CallbackRequest, ContactInquiry, NotificationLog


class ContentPhase11APITests(APITestCase):
    """Verify blog categories/posts/detail, contact/callback leads, notifications, and store info."""

    @classmethod
    def setUpTestData(cls):
        call_command("seed_phase11", "--images-dir", "__nonexistent__")

    def test_blog_categories_and_post_filtering(self):
        cat_res = self.client.get(reverse("content:blog-categories"))
        self.assertEqual(cat_res.status_code, status.HTTP_200_OK)
        self.assertEqual(
            [c["slug"] for c in cat_res.json()["data"]],
            ["buying-guides", "products", "how-tos"],
        )

        posts_url = reverse("content:blog-post-list")
        all_res = self.client.get(posts_url)
        self.assertEqual(all_res.status_code, status.HTTP_200_OK)
        self.assertEqual(all_res.json()["data"]["pagination"]["count"], 5)

        filtered_res = self.client.get(posts_url, {"category": "Buying Guides"})
        self.assertEqual(filtered_res.status_code, status.HTTP_200_OK)
        self.assertEqual(filtered_res.json()["data"]["pagination"]["count"], 3)

        featured_res = self.client.get(posts_url, {"featured": "true"})
        self.assertEqual(len(featured_res.json()["data"]["items"]), 1)
        self.assertEqual(
            featured_res.json()["data"]["items"][0]["slug"], "routers-buying-guide"
        )

        limited_res = self.client.get(posts_url, {"limit": 2, "search": "UPS"})
        self.assertEqual(len(limited_res.json()["data"]["items"]), 1)

    def test_blog_detail_related_posts_and_unpublished_hidden(self):
        detail_url = reverse(
            "content:blog-post-detail", kwargs={"slug": "routers-buying-guide"}
        )
        res = self.client.get(detail_url)
        self.assertEqual(res.status_code, status.HTTP_200_OK)
        data = res.json()["data"]
        self.assertEqual(len(data["content_blocks"]), 3)
        self.assertEqual(len(data["related_posts"]), 3)
        self.assertNotIn(
            "routers-buying-guide", [p["slug"] for p in data["related_posts"]]
        )

        BlogPost.objects.filter(slug="routers-buying-guide").update(is_published=False)
        self.assertEqual(self.client.get(detail_url).status_code, status.HTTP_404_NOT_FOUND)

    def test_contact_inquiry_and_notification_logging(self):
        url = reverse("content:contact-create")
        bad_res = self.client.post(
            url,
            {"name": "", "email": "not-an-email", "subject": "Hi", "message": ""},
            format="json",
        )
        self.assertEqual(bad_res.status_code, status.HTTP_400_BAD_REQUEST)

        mail.outbox.clear()
        res = self.client.post(
            url,
            {
                "name": "Peter Kamau",
                "email": "peter@example.com",
                "subject": "Bulk Laptop Quote",
                "message": "Please quote for 15 Dell Latitude laptops.",
            },
            format="json",
        )
        self.assertEqual(res.status_code, status.HTTP_201_CREATED)
        self.assertEqual(res.json()["data"]["status"], ContactInquiry.Status.NEW)
        self.assertEqual(ContactInquiry.objects.count(), 1)
        self.assertEqual(
            NotificationLog.objects.filter(status=NotificationLog.Status.SENT).count(), 2
        )
        self.assertEqual(len(mail.outbox), 2)

    def test_callback_request_and_notification_logging(self):
        url = reverse("content:callback-create")
        bad_res = self.client.post(
            url, {"name": "Sam", "phone": "123"}, format="json"
        )
        self.assertEqual(bad_res.status_code, status.HTTP_400_BAD_REQUEST)

        mail.outbox.clear()
        res = self.client.post(
            url,
            {
                "name": "Samuel Otieno",
                "phone": "+254700123456",
                "topic": "Bulk order quote",
            },
            format="json",
        )
        self.assertEqual(res.status_code, status.HTTP_201_CREATED)
        self.assertEqual(res.json()["data"]["status"], CallbackRequest.Status.NEW)
        self.assertEqual(CallbackRequest.objects.count(), 1)
        self.assertEqual(
            NotificationLog.objects.filter(
                status=NotificationLog.Status.SENT,
                subject__icontains="Callback Request",
            ).count(),
            1,
        )
        self.assertEqual(len(mail.outbox), 1)

    def test_store_info_endpoint(self):
        res = self.client.get(reverse("content:store-info"))
        self.assertEqual(res.status_code, status.HTTP_200_OK)
        data = res.json()["data"]
        self.assertEqual(data["name"], "DukaTech Electronics")
        self.assertIn("delivery", data["policies"])
        self.assertIn("returns", data["policies"])