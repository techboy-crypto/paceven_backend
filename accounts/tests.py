from django.contrib.auth.tokens import default_token_generator
from django.core import mail
from django.db import IntegrityError, transaction
from django.test import override_settings
from django.urls import reverse
from django.utils.encoding import force_bytes
from django.utils.http import urlsafe_base64_encode
from rest_framework import status
from rest_framework.test import APITestCase

from accounts.models import CustomerProfile, ShippingAddress, User
from accounts.tokens import email_verification_token_generator


@override_settings(EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend")
class AccountsAuthAndProfileAPITests(APITestCase):
    """Verify registration, JWT auth lifecycle, password recovery, and profile endpoints."""

    def setUp(self):
        self.register_url = reverse("accounts:register")
        self.login_url = reverse("accounts:login")
        self.refresh_url = reverse("accounts:token-refresh")
        self.logout_url = reverse("accounts:logout")
        self.profile_url = reverse("accounts:profile")
        self.forgot_url = reverse("accounts:password-forgot")
        self.reset_url = reverse("accounts:password-reset")
        self.change_pw_url = reverse("accounts:password-change")
        self.verify_email_url = reverse("accounts:email-verify")

        self.valid_payload = {
            "first_name": "Amina",
            "last_name": "Mwangi",
            "email": "Amina.Mwangi@example.com",
            "phone": "+254 712 345 678",
            "company": "Horizon Digital Ltd",
            "password": "StrongPassword!2026",
            "confirm_password": "StrongPassword!2026",
        }

    def test_register_creates_user_profile_and_returns_jwt_tokens(self):
        response = self.client.post(self.register_url, self.valid_payload, format="json")
        self.assertEqual(response.status_code, status.HTTP_201_CREATED)
        body = response.json()
        self.assertTrue(body["success"])
        self.assertIsNone(body["errors"])
        self.assertEqual(body["data"]["user"]["email"], "amina.mwangi@example.com")
        self.assertEqual(body["data"]["user"]["phone"], "+254 712 345 678")
        self.assertFalse(body["data"]["user"]["is_email_verified"])
        self.assertIn("access", body["data"]["tokens"])
        self.assertIn("refresh", body["data"]["tokens"])

        user = User.objects.get(email="amina.mwangi@example.com")
        self.assertTrue(CustomerProfile.objects.filter(user=user).exists())
        self.assertEqual(len(mail.outbox), 1)

    def test_register_rejects_duplicate_email_case_insensitive(self):
        self.client.post(self.register_url, self.valid_payload, format="json")
        dup_payload = {**self.valid_payload, "email": "AMINA.MWANGI@example.com"}
        response = self.client.post(self.register_url, dup_payload, format="json")
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        body = response.json()
        self.assertFalse(body["success"])
        self.assertIn("email", body["errors"])

    def test_register_rejects_password_mismatch(self):
        bad_payload = {**self.valid_payload, "confirm_password": "DifferentPassword!2026"}
        response = self.client.post(self.register_url, bad_payload, format="json")
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn("confirm_password", response.json()["errors"])

    def test_login_refresh_rotation_and_logout_blacklist(self):
        self.client.post(self.register_url, self.valid_payload, format="json")

        # Login with normalized email
        login_res = self.client.post(
            self.login_url,
            {"email": "amina.mwangi@example.com", "password": "StrongPassword!2026"},
            format="json",
        )
        self.assertEqual(login_res.status_code, status.HTTP_200_OK)
        tokens = login_res.json()["data"]["tokens"]
        access = tokens["access"]
        refresh = tokens["refresh"]

        # Refresh rotates token and blacklists old refresh token
        refresh_res = self.client.post(self.refresh_url, {"refresh": refresh}, format="json")
        self.assertEqual(refresh_res.status_code, status.HTTP_200_OK)
        rotated = refresh_res.json()["data"]
        self.assertIn("access", rotated)
        self.assertIn("refresh", rotated)
        self.assertNotEqual(rotated["refresh"], refresh)

        # Old refresh token is now blacklisted
        reuse_old = self.client.post(self.refresh_url, {"refresh": refresh}, format="json")
        self.assertEqual(reuse_old.status_code, status.HTTP_401_UNAUTHORIZED)
        self.assertFalse(reuse_old.json()["success"])

        # Logout blacklists the active rotated refresh token
        self.client.credentials(HTTP_AUTHORIZATION=f"Bearer {access}")
        logout_res = self.client.post(
            self.logout_url,
            {"refresh": rotated["refresh"]},
            format="json",
        )
        self.assertEqual(logout_res.status_code, status.HTTP_200_OK)

        # Blacklisted token cannot be refreshed again
        after_logout = self.client.post(
            self.refresh_url,
            {"refresh": rotated["refresh"]},
            format="json",
        )
        self.assertEqual(after_logout.status_code, status.HTTP_401_UNAUTHORIZED)

    def test_login_invalid_credentials_returns_401(self):
        self.client.post(self.register_url, self.valid_payload, format="json")
        res = self.client.post(
            self.login_url,
            {"email": "amina.mwangi@example.com", "password": "WrongPassword"},
            format="json",
        )
        self.assertEqual(res.status_code, status.HTTP_401_UNAUTHORIZED)
        self.assertFalse(res.json()["success"])

    def test_profile_requires_auth_and_updates_fields(self):
        unauth_res = self.client.get(self.profile_url)
        self.assertEqual(unauth_res.status_code, status.HTTP_401_UNAUTHORIZED)

        reg_res = self.client.post(self.register_url, self.valid_payload, format="json")
        access = reg_res.json()["data"]["tokens"]["access"]
        self.client.credentials(HTTP_AUTHORIZATION=f"Bearer {access}")

        get_res = self.client.get(self.profile_url)
        self.assertEqual(get_res.status_code, status.HTTP_200_OK)
        self.assertEqual(get_res.json()["data"]["first_name"], "Amina")

        patch_res = self.client.patch(
            self.profile_url,
            {"first_name": "Amina-Updated", "phone": "+254 700 999 888", "company": "DukaTech"},
            format="json",
        )
        self.assertEqual(patch_res.status_code, status.HTTP_200_OK)
        data = patch_res.json()["data"]
        self.assertEqual(data["first_name"], "Amina-Updated")
        self.assertEqual(data["phone"], "+254 700 999 888")
        self.assertEqual(data["company"], "DukaTech")

    def test_verify_email_and_single_use_invalidation(self):
        self.client.post(self.register_url, self.valid_payload, format="json")
        user = User.objects.get(email="amina.mwangi@example.com")
        uid = urlsafe_base64_encode(force_bytes(user.pk))
        token = email_verification_token_generator.make_token(user)

        verify_res = self.client.post(
            self.verify_email_url,
            {"uid": uid, "token": token},
            format="json",
        )
        self.assertEqual(verify_res.status_code, status.HTTP_200_OK)
        self.assertTrue(verify_res.json()["data"]["is_email_verified"])

        # Reusing token after verification fails
        second_res = self.client.post(
            self.verify_email_url,
            {"uid": uid, "token": token},
            format="json",
        )
        self.assertEqual(second_res.status_code, status.HTTP_400_BAD_REQUEST)

    def test_forgot_reset_and_change_password_flow(self):
        self.client.post(self.register_url, self.valid_payload, format="json")
        user = User.objects.get(email="amina.mwangi@example.com")

        # Unknown email still returns generic 200 to avoid account enumeration
        unknown_res = self.client.post(
            self.forgot_url,
            {"email": "nobody@example.com"},
            format="json",
        )
        self.assertEqual(unknown_res.status_code, status.HTTP_200_OK)

        # Known email sends reset email
        known_res = self.client.post(
            self.forgot_url,
            {"email": "amina.mwangi@example.com"},
            format="json",
        )
        self.assertEqual(known_res.status_code, status.HTTP_200_OK)
        self.assertEqual(len(mail.outbox), 2)

        uid = urlsafe_base64_encode(force_bytes(user.pk))
        reset_token = default_token_generator.make_token(user)
        reset_res = self.client.post(
            self.reset_url,
            {
                "uid": uid,
                "token": reset_token,
                "new_password": "NewResetPassword!2026",
                "confirm_password": "NewResetPassword!2026",
            },
            format="json",
        )
        self.assertEqual(reset_res.status_code, status.HTTP_200_OK)

        # Login with new password succeeds
        login_res = self.client.post(
            self.login_url,
            {"email": "amina.mwangi@example.com", "password": "NewResetPassword!2026"},
            format="json",
        )
        self.assertEqual(login_res.status_code, status.HTTP_200_OK)
        access = login_res.json()["data"]["tokens"]["access"]

        # Change password requires accurate current_password
        self.client.credentials(HTTP_AUTHORIZATION=f"Bearer {access}")
        bad_change = self.client.post(
            self.change_pw_url,
            {
                "current_password": "WrongPassword",
                "new_password": "FinalPassword!2026",
                "confirm_password": "FinalPassword!2026",
            },
            format="json",
        )
        self.assertEqual(bad_change.status_code, status.HTTP_400_BAD_REQUEST)

        good_change = self.client.post(
            self.change_pw_url,
            {
                "current_password": "NewResetPassword!2026",
                "new_password": "FinalPassword!2026",
                "confirm_password": "FinalPassword!2026",
            },
            format="json",
        )
        self.assertEqual(good_change.status_code, status.HTTP_200_OK)


class ShippingAddressPhase7APITests(APITestCase):
    """Verify ShippingAddress CRUD, atomic default switching, and ownership protection."""

    def setUp(self):
        self.list_url = reverse("accounts:address-list-create")
        self.user1 = User.objects.create_user(
            email="amina@example.com",
            password="StrongPassword!2026",
            first_name="Amina",
            last_name="Mwangi",
        )
        self.user2 = User.objects.create_user(
            email="brian@example.com",
            password="StrongPassword!2026",
            first_name="Brian",
            last_name="Otieno",
        )

    def test_addresses_require_authentication(self):
        self.assertEqual(self.client.get(self.list_url).status_code, status.HTTP_401_UNAUTHORIZED)
        self.assertEqual(
            self.client.post(self.list_url, {}, format="json").status_code,
            status.HTTP_401_UNAUTHORIZED,
        )

    def test_create_list_update_set_default_and_delete(self):
        self.client.force_authenticate(user=self.user1)

        # First address automatically becomes default
        res1 = self.client.post(
            self.list_url,
            {
                "label": "Office",
                "phone": "+254 712 345 678",
                "street": "Westlands Business Park, Suite 402",
                "city": "Nairobi",
                "postal_code": "00100",
            },
            format="json",
        )
        self.assertEqual(res1.status_code, status.HTTP_201_CREATED)
        addr1 = res1.json()["data"]
        self.assertTrue(addr1["is_default"])
        self.assertEqual(addr1["full_name"], "Amina Mwangi")

        # Second address stays non-default unless requested
        res2 = self.client.post(
            self.list_url,
            {
                "label": "Home",
                "full_name": "Amina Mwangi",
                "phone": "+254 712 345 678",
                "street": "Kilimani Courtyard, Block B",
                "city": "Nairobi",
                "postal_code": "00200",
            },
            format="json",
        )
        self.assertEqual(res2.status_code, status.HTTP_201_CREATED)
        addr2 = res2.json()["data"]
        self.assertFalse(addr2["is_default"])

        # Atomically switch default to addr2
        set_default_url = reverse("accounts:address-set-default", kwargs={"id": addr2["id"]})
        switch_res = self.client.post(set_default_url, {}, format="json")
        self.assertEqual(switch_res.status_code, status.HTTP_200_OK)
        self.assertTrue(switch_res.json()["data"]["is_default"])

        self.assertFalse(ShippingAddress.objects.get(pk=addr1["id"]).is_default)
        self.assertTrue(ShippingAddress.objects.get(pk=addr2["id"]).is_default)

        # Update addr1
        detail1_url = reverse("accounts:address-detail", kwargs={"id": addr1["id"]})
        patch_res = self.client.patch(detail1_url, {"city": "Mombasa"}, format="json")
        self.assertEqual(patch_res.status_code, status.HTTP_200_OK)
        self.assertEqual(patch_res.json()["data"]["city"], "Mombasa")

        # Deleting default addr2 promotes addr1 back to default
        detail2_url = reverse("accounts:address-detail", kwargs={"id": addr2["id"]})
        del_res = self.client.delete(detail2_url)
        self.assertEqual(del_res.status_code, status.HTTP_200_OK)
        self.assertTrue(ShippingAddress.objects.get(pk=addr1["id"]).is_default)

    def test_cross_user_access_forbidden_and_db_unique_default_constraint(self):
        addr = ShippingAddress.objects.create(
            user=self.user1,
            label="Office",
            full_name="Amina Mwangi",
            street="Westlands Rd",
            city="Nairobi",
            is_default=True,
        )

        # Partial unique constraint prevents two defaults at DB level
        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                ShippingAddress.objects.create(
                    user=self.user1,
                    label="Home",
                    full_name="Amina Mwangi",
                    street="Kilimani Rd",
                    city="Nairobi",
                    is_default=True,
                )

        # user2 cannot read, update, set-default, or delete user1's address
        self.client.force_authenticate(user=self.user2)
        detail_url = reverse("accounts:address-detail", kwargs={"id": addr.id})
        set_default_url = reverse("accounts:address-set-default", kwargs={"id": addr.id})

        self.assertEqual(self.client.get(detail_url).status_code, status.HTTP_403_FORBIDDEN)
        self.assertEqual(
            self.client.patch(detail_url, {"city": "Kisumu"}, format="json").status_code,
            status.HTTP_403_FORBIDDEN,
        )
        self.assertEqual(self.client.delete(detail_url).status_code, status.HTTP_403_FORBIDDEN)
        self.assertEqual(
            self.client.post(set_default_url, {}, format="json").status_code,
            status.HTTP_403_FORBIDDEN,
        )
