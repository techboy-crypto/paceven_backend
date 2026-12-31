from django.core import mail
from django.core.management import call_command
from django.urls import reverse
from rest_framework import status
from rest_framework.test import APITestCase

from content.models import (
    BlogPost,
    CallbackRequest,
    ContactInquiry,
    NotificationLog,
    StoreContactInfo,
)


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
        self.assertEqual(data["name"], "Paceven Electronics")
        self.assertIn("delivery", data["policies"])
        self.assertIn("returns", data["policies"])

    def test_dynamic_contact_info_endpoint_and_admin_updates(self):
        from django.contrib import admin
        from django.contrib.auth import get_user_model

        # Initial seeded record should exist and be returned by /contact-info/ and /store/info/
        url = reverse("content:contact-info")
        res = self.client.get(url)
        self.assertEqual(res.status_code, status.HTTP_200_OK)
        data = res.json()["data"]
        self.assertEqual(data["address"], "Tech Hub Plaza M2, Kimathi Way, Nairobi")
        self.assertEqual(data["phone_number"], "0739315099")
        self.assertEqual(data["email_address"], "sales@paceven.co.ke")
        self.assertIn("no-store", res.headers.get("Cache-Control", ""))

        # Verify model is registered in Django Admin and supports create/edit/delete
        self.assertIn(StoreContactInfo, admin.site._registry)
        User = get_user_model()
        staff = User.objects.create_superuser(
            email="admin-contact@example.com",
            password="StrongPassword123!",
            first_name="Admin",
            last_name="User",
        )
        self.client.force_login(staff)

        contact = StoreContactInfo.objects.first()
        change_url = reverse("admin:content_storecontactinfo_change", args=[contact.id])
        change_res = self.client.post(
            change_url,
            {
                "address": "Westlands Square 4F, Nairobi",
                "phone_number": "+254 722 111 222",
                "email_address": "support@paceven.co.ke",
            },
        )
        self.assertEqual(change_res.status_code, status.HTTP_302_FOUND)

        # Updated record should reflect immediately across both endpoints
        updated_res = self.client.get(url)
        self.assertEqual(updated_res.status_code, status.HTTP_200_OK)
        updated_data = updated_res.json()["data"]
        self.assertEqual(updated_data["address"], "Westlands Square 4F, Nairobi")
        self.assertEqual(updated_data["phone_number"], "+254 722 111 222")
        self.assertEqual(updated_data["email_address"], "support@paceven.co.ke")

        store_res = self.client.get(reverse("content:store-info"))
        store_data = store_res.json()["data"]
        self.assertEqual(store_data["address"], "Westlands Square 4F, Nairobi")
        self.assertEqual(store_data["phones"], ["+254 722 111 222"])
        self.assertEqual(store_data["email"], "support@paceven.co.ke")

        # Creating another record in Django Admin should supersede previous one
        add_url = reverse("admin:content_storecontactinfo_add")
        add_res = self.client.post(
            add_url,
            {
                "address": "Mombasa Road Tech Park",
                "phone_number": "+254 733 444 555",
                "email_address": "desk@paceven.co.ke",
            },
        )
        self.assertEqual(add_res.status_code, status.HTTP_302_FOUND)
        latest_data = self.client.get(url).json()["data"]
        self.assertEqual(latest_data["address"], "Mombasa Road Tech Park")
        self.assertEqual(latest_data["phone_number"], "+254 733 444 555")
        self.assertEqual(latest_data["email_address"], "desk@paceven.co.ke")

        # Empty DB must return null / empty strings without hardcoded values
        StoreContactInfo.objects.all().delete()
        empty_res = self.client.get(url)
        self.assertEqual(empty_res.status_code, status.HTTP_200_OK)
        self.assertIsNone(empty_res.json()["data"])
        empty_store = self.client.get(reverse("content:store-info")).json()["data"]
        self.assertEqual(empty_store["address"], "")
        self.assertEqual(empty_store["phones"], [])
        self.assertEqual(empty_store["email"], "")