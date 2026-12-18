import hashlib
import hmac
import json
from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.urls import reverse
from rest_framework import status
from rest_framework.test import APITestCase

from cart.models import Cart, CartItem
from catalog.models import Product
from orders.models import Order, ShippingMethod
from orders.services import place_order_from_cart
from payments.models import Payment

User = get_user_model()


class PaymentsPhase9APITests(APITestCase):
    """Verify payment methods, initiation idempotency, polling, and signed webhooks."""

    @classmethod
    def setUpTestData(cls):
        call_command("seed_phase4", "--images-dir", "__nonexistent__")
        call_command("seed_phase8")

    def setUp(self):
        self.methods_url = reverse("payments:payment-methods")
        self.initiate_url = reverse("payments:payment-initiate")
        self.user1 = User.objects.create_user(
            email="payer1@example.com",
            password="StrongPassword!2026",
            first_name="Amina",
            last_name="Mwangi",
        )
        self.user2 = User.objects.create_user(
            email="payer2@example.com",
            password="StrongPassword!2026",
            first_name="Brian",
            last_name="Otieno",
        )
        self.product = Product.objects.get(slug="asus-vivobook-14-x1404-i7-1355u")
        self.shipping = ShippingMethod.objects.get(code="standard")
        cart = Cart.objects.create(user=self.user1)
        CartItem.objects.create(cart=cart, product=self.product, quantity=1)
        self.order = place_order_from_cart(
            user=self.user1,
            shipping_method=self.shipping,
            customer_name="Amina Mwangi",
            customer_email="payer1@example.com",
            customer_phone="+254712345678",
            shipping_address_snapshot={"street": "Westlands", "city": "Nairobi"},
        )

    def _sign_body(self, raw_bytes):
        secret = settings.PAYMENT_WEBHOOK_SECRET.encode("utf-8")
        return hmac.new(secret, raw_bytes, hashlib.sha256).hexdigest()

    def test_payment_methods_endpoint(self):
        res = self.client.get(self.methods_url)
        self.assertEqual(res.status_code, status.HTTP_200_OK)
        codes = [m["code"] for m in res.json()["data"]]
        self.assertEqual(codes, ["mpesa", "card", "cod"])

    def test_initiate_payment_idempotency_and_ownership(self):
        # Cross-user initiation forbidden
        self.client.force_authenticate(user=self.user2)
        cross_res = self.client.post(
            self.initiate_url,
            {"order_number": self.order.order_number, "provider": "mpesa"},
            format="json",
        )
        self.assertEqual(cross_res.status_code, status.HTTP_403_FORBIDDEN)

        # Owner initiates M-Pesa payment with Idempotency-Key
        self.client.force_authenticate(user=self.user1)
        res1 = self.client.post(
            self.initiate_url,
            {
                "order_number": self.order.order_number,
                "provider": "mpesa",
                "phone": "+254712345678",
            },
            format="json",
            HTTP_IDEMPOTENCY_KEY="idem-mpesa-001",
        )
        self.assertEqual(res1.status_code, status.HTTP_201_CREATED)
        tx_id = res1.json()["data"]["transaction_id"]
        self.assertEqual(res1.json()["data"]["status"], "pending")

        # Duplicate request with same Idempotency-Key returns same Payment cleanly
        res2 = self.client.post(
            self.initiate_url,
            {
                "order_number": self.order.order_number,
                "provider": "mpesa",
                "phone": "+254712345678",
            },
            format="json",
            HTTP_IDEMPOTENCY_KEY="idem-mpesa-001",
        )
        self.assertEqual(res2.status_code, status.HTTP_200_OK)
        self.assertEqual(res2.json()["data"]["transaction_id"], tx_id)
        self.assertEqual(Payment.objects.filter(order=self.order).count(), 1)

        # Status polling checks ownership
        status_url = reverse("payments:payment-status", kwargs={"transaction_id": tx_id})
        self.assertEqual(self.client.get(status_url).status_code, status.HTTP_200_OK)
        self.client.force_authenticate(user=self.user2)
        self.assertEqual(self.client.get(status_url).status_code, status.HTTP_403_FORBIDDEN)

    def test_signed_webhook_marks_order_paid_and_is_idempotent(self):
        self.client.force_authenticate(user=self.user1)
        init_res = self.client.post(
            self.initiate_url,
            {"order_number": self.order.order_number, "provider": "mpesa"},
            format="json",
        )
        tx_id = init_res.json()["data"]["transaction_id"]
        self.client.force_authenticate(user=None)

        webhook_url = reverse("payments:payment-webhook", kwargs={"provider": "mpesa"})
        payload_bytes = json.dumps(
            {
                "transaction_id": tx_id,
                "provider_reference": "MPE987654321",
                "status": "succeeded",
            }
        ).encode("utf-8")

        # Unsigned or tampered webhook is rejected
        bad_sig_res = self.client.post(
            webhook_url,
            data=payload_bytes,
            content_type="application/json",
            HTTP_X_WEBHOOK_SIGNATURE="invalid-signature",
        )
        self.assertEqual(bad_sig_res.status_code, status.HTTP_403_FORBIDDEN)

        # Valid signed webhook transitions payment to succeeded and order to paid
        sig = self._sign_body(payload_bytes)
        ok_res = self.client.post(
            webhook_url,
            data=payload_bytes,
            content_type="application/json",
            HTTP_X_WEBHOOK_SIGNATURE=sig,
        )
        self.assertEqual(ok_res.status_code, status.HTTP_200_OK)
        self.assertFalse(ok_res.json()["data"]["idempotent_replay"])
        self.order.refresh_from_db()
        self.assertEqual(self.order.status, Order.Status.PAID)
        self.assertEqual(Payment.objects.get(transaction_id=tx_id).status, Payment.Status.SUCCEEDED)

        # Replay of webhook (even with conflicting status) is ignored idempotently
        replay_bytes = json.dumps(
            {"transaction_id": tx_id, "status": "failed"}
        ).encode("utf-8")
        replay_res = self.client.post(
            webhook_url,
            data=replay_bytes,
            content_type="application/json",
            HTTP_X_WEBHOOK_SIGNATURE=self._sign_body(replay_bytes),
        )
        self.assertEqual(replay_res.status_code, status.HTTP_200_OK)
        self.assertTrue(replay_res.json()["data"]["idempotent_replay"])
        self.assertEqual(Payment.objects.get(transaction_id=tx_id).status, Payment.Status.SUCCEEDED)
        self.order.refresh_from_db()
        self.assertEqual(self.order.status, Order.Status.PAID)

    def test_failed_webhook_allows_retry_and_cod_sets_processing(self):
        self.client.force_authenticate(user=self.user1)
        card_res = self.client.post(
            self.initiate_url,
            {"order_number": self.order.order_number, "provider": "card"},
            format="json",
        )
        card_tx = card_res.json()["data"]["transaction_id"]

        fail_bytes = json.dumps({"transaction_id": card_tx, "status": "failed"}).encode("utf-8")
        self.client.force_authenticate(user=None)
        fail_webhook = self.client.post(
            reverse("payments:payment-webhook", kwargs={"provider": "card"}),
            data=fail_bytes,
            content_type="application/json",
            HTTP_X_WEBHOOK_SIGNATURE=self._sign_body(fail_bytes),
        )
        self.assertEqual(fail_webhook.status_code, status.HTTP_200_OK)
        self.order.refresh_from_db()
        self.assertEqual(self.order.status, Order.Status.PENDING)

        # Customer retries using Pay on Delivery -> order moves to processing
        self.client.force_authenticate(user=self.user1)
        cod_res = self.client.post(
            self.initiate_url,
            {"order_number": self.order.order_number, "provider": "cod"},
            format="json",
        )
        self.assertEqual(cod_res.status_code, status.HTTP_201_CREATED)
        self.order.refresh_from_db()
        self.assertEqual(self.order.status, Order.Status.PROCESSING)
