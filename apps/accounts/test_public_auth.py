from django.contrib.auth import authenticate
from django.core import mail
from django.test import TestCase, override_settings
from django.urls import reverse

from .models import PublicRequestBucket, User


@override_settings(PASSWORD_HASHERS=["django.contrib.auth.hashers.MD5PasswordHasher"])
class PublicAuthenticationTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user("alice", "Alice@example.com", "Secret-Password-731")

    def test_login_by_username_and_case_insensitive_email(self):
        for identifier in ("alice", "ALICE@EXAMPLE.COM"):
            with self.subTest(identifier=identifier):
                self.assertEqual(authenticate(username=identifier, password="Secret-Password-731"), self.user)
        self.user.is_active = False
        self.user.save(update_fields=["is_active"])
        self.assertIsNone(authenticate(username="alice@example.com", password="Secret-Password-731"))

    def test_ambiguous_legacy_identifier_never_selects_another_account(self):
        User.objects.create_user("alice@example.com", "different@example.com", "Second-Password-731")
        self.assertIsNone(authenticate(username="alice@example.com", password="Second-Password-731"))

    def test_registration_requires_server_side_consent_and_records_it(self):
        payload = {"username": "new-user", "email": "new@example.com", "password1": "New-Password-731",
                   "password2": "New-Password-731"}
        response = self.client.post(reverse("accounts:signup"), payload)
        self.assertEqual(response.status_code, 200)
        self.assertFalse(User.objects.filter(username="new-user").exists())
        response = self.client.post(reverse("accounts:signup"), {**payload, "agree_to_terms": "on"})
        self.assertEqual(response.status_code, 302)
        new_user = User.objects.get(username="new-user")
        self.assertIsNotNone(new_user.terms_accepted_at)
        self.assertTrue(new_user.terms_version)

    @override_settings(EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend")
    def test_password_reset_still_sends_reset_link_via_selected_backend(self):
        response = self.client.post(reverse("password_reset"), {"email": "Alice@example.com"})
        self.assertEqual(response.status_code, 302)
        self.assertEqual(len(mail.outbox), 1)
        self.assertIn("/accounts/reset/", mail.outbox[0].body)

    @override_settings(PUBLIC_REQUEST_LIMITS={"login": 2, "lead": 10, "signup": 5, "password_reset": 5})
    def test_login_rate_limit_cannot_be_bypassed_with_forwarded_header(self):
        for ip in ("1.2.3.4", "5.6.7.8"):
            self.assertEqual(self.client.post(reverse("login"), {"username":"alice", "password":"wrong"},
                                             HTTP_X_FORWARDED_FOR=ip).status_code, 200)
        response = self.client.post(reverse("login"), {"username":"alice", "password":"wrong"})
        self.assertEqual(response.status_code, 429)
        self.assertIn("Retry-After", response)
        self.assertEqual(PublicRequestBucket.objects.get().attempts, 2)
