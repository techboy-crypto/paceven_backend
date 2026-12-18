from decimal import Decimal
from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.urls import reverse
from rest_framework import status
from rest_framework.test import APITestCase

from catalog.models import Product
from reviews.models import Review

User = get_user_model()


class ReviewsPhase10APITests(APITestCase):
    """Verify product reviews CRUD, uniqueness, permissions, and Product rating sync."""

    @classmethod
    def setUpTestData(cls):
        call_command("seed_phase4", "--images-dir", "__nonexistent__")

    def setUp(self):
        self.product = Product.objects.get(slug="asus-vivobook-14-x1404-i7-1355u")
        self.reviews_url = reverse(
            "reviews:product-reviews", kwargs={"slug": self.product.slug}
        )
        self.user1 = User.objects.create_user(
            email="reviewer1@example.com",
            password="StrongPassword!2026",
            first_name="Grace",
            last_name="Njeri",
        )
        self.user2 = User.objects.create_user(
            email="reviewer2@example.com",
            password="StrongPassword!2026",
            first_name="David",
            last_name="Kiprop",
        )

    def test_public_read_and_auth_required_post(self):
        unauth_post = self.client.post(
            self.reviews_url,
            {"author_name": "Anon", "rating": 5, "comment": "Great laptop"},
            format="json",
        )
        self.assertEqual(unauth_post.status_code, status.HTTP_401_UNAUTHORIZED)

        unauth_get = self.client.get(self.reviews_url)
        self.assertEqual(unauth_get.status_code, status.HTTP_200_OK)
        self.assertEqual(unauth_get.json()["data"]["items"], [])

    def test_create_duplicate_edit_delete_and_rating_recalculation(self):
        # User 1 submits 5-star review
        self.client.force_authenticate(user=self.user1)
        res1 = self.client.post(
            self.reviews_url,
            {"author": "Grace N.", "rating": 5, "comment": "Fast SSD and crisp display."},
            format="json",
        )
        self.assertEqual(res1.status_code, status.HTTP_201_CREATED)
        review1_id = res1.json()["data"]["id"]
        self.assertEqual(res1.json()["data"]["author_name"], "Grace N.")

        self.product.refresh_from_db()
        self.assertEqual(self.product.rating, Decimal("5.00"))
        self.assertEqual(self.product.review_count, 1)

        # Duplicate review by same user on same product is rejected
        dup_res = self.client.post(
            self.reviews_url,
            {"rating": 4, "comment": "Trying second review"},
            format="json",
        )
        self.assertEqual(dup_res.status_code, status.HTTP_400_BAD_REQUEST)

        # User 2 submits 3-star review -> average becomes 4.00, count 2
        self.client.force_authenticate(user=self.user2)
        res2 = self.client.post(
            self.reviews_url,
            {"rating": 3, "comment": "Battery life is okay."},
            format="json",
        )
        self.assertEqual(res2.status_code, status.HTTP_201_CREATED)
        review2_id = res2.json()["data"]["id"]

        self.product.refresh_from_db()
        self.assertEqual(self.product.rating, Decimal("4.00"))
        self.assertEqual(self.product.review_count, 2)

        # User 2 cannot edit or delete User 1's review
        detail1_url = reverse("reviews:review-detail", kwargs={"id": review1_id})
        self.assertEqual(
            self.client.patch(detail1_url, {"rating": 1}, format="json").status_code,
            status.HTTP_403_FORBIDDEN,
        )
        self.assertEqual(
            self.client.delete(detail1_url).status_code,
            status.HTTP_403_FORBIDDEN,
        )

        # User 2 edits own review to 4 stars -> average becomes (5 + 4)/2 = 4.50
        detail2_url = reverse("reviews:review-detail", kwargs={"id": review2_id})
        patch_res = self.client.patch(detail2_url, {"rating": 4}, format="json")
        self.assertEqual(patch_res.status_code, status.HTTP_200_OK)
        self.product.refresh_from_db()
        self.assertEqual(self.product.rating, Decimal("4.50"))
        self.assertEqual(self.product.review_count, 2)

        # Unapproved reviews are excluded from public list and rating calculation
        Review.objects.filter(pk=review2_id).update(is_approved=False)
        Review.objects.get(pk=review2_id).save()
        self.product.refresh_from_db()
        self.assertEqual(self.product.rating, Decimal("5.00"))
        self.assertEqual(self.product.review_count, 1)

        list_res = self.client.get(self.reviews_url)
        self.assertEqual(len(list_res.json()["data"]["items"]), 1)

        # Deleting User 1's review resets rating to 0.00 and count to 0
        self.client.force_authenticate(user=self.user1)
        del_res = self.client.delete(detail1_url)
        self.assertEqual(del_res.status_code, status.HTTP_200_OK)
        self.product.refresh_from_db()
        self.assertEqual(self.product.rating, Decimal("0.00"))
        self.assertEqual(self.product.review_count, 0)