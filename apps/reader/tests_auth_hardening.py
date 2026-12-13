"""Regression tests for the R01 authentication hardening.

Each test pins one of the bypasses found in the R01 audit: empty passwords,
derivable secret tokens, token-less starred RSS, Host-header dev autologin and
session-only gReader writes.
"""

import hashlib
from unittest.mock import patch

from django.contrib.auth.models import User
from django.test import TestCase, override_settings
from django.urls import reverse

from apps.reader.views.greader import issue_token

UA = "Mozilla/5.0 (X11; Linux x86_64) Chrome/126.0"


class AuthHardeningTestCase(TestCase):
    def setUp(self):
        self.user = User.objects.create_user("hardened", "hardened@example.com", "correct-horse-42")
        self.other = User.objects.create_user("intruder", "intruder@example.com", "other-pass-42")
        self.client.defaults["HTTP_USER_AGENT"] = UA

    def test_homepage_user_has_no_usable_password(self):
        with patch("utils.user_functions.settings.HOMEPAGE_USERNAME", "brand-new-homepage"):
            response = self.client.get("/")
        self.assertIn(response.status_code, (200, 302))
        homepage = User.objects.get(username="brand-new-homepage")
        self.assertFalse(homepage.has_usable_password())

    def test_login_form_rejects_an_empty_password(self):
        self.user.set_unusable_password()
        self.user.save(update_fields=["password"])
        response = self.client.post(
            "/account/login",
            {"login-username": "hardened", "login-password": ""},
        )
        self.assertEqual(response.status_code, 200)
        self.assertNotIn("_auth_user_id", self.client.session)

    def test_prefixed_landing_login_form_logs_in(self):
        response = self.client.post(
            "/account/login",
            {"login-username": "hardened", "login-password": "correct-horse-42"},
        )
        self.assertEqual(response.status_code, 302)
        self.assertEqual(int(self.client.session["_auth_user_id"]), self.user.pk)

    def test_greader_login_rejects_empty_and_unusable_passwords(self):
        self.user.set_unusable_password()
        self.user.save(update_fields=["password"])
        response = self.client.post("/reader/api/0/login", {"Email": "hardened", "Passwd": ""})
        self.assertEqual(response.status_code, 401)
        response = self.client.post("/reader/api/0/login", {"Email": "hardened", "Passwd": "correct-horse-42"})
        self.assertEqual(response.status_code, 401)

    def test_secret_token_is_not_derivable_from_username_and_secret_key(self):
        from django.conf import settings

        token = self.user.profile.secret_token
        legacy = hashlib.sha256(f"hardened {settings.SECRET_KEY}".encode()).hexdigest()[:12]
        self.assertNotEqual(token, legacy)
        self.assertGreaterEqual(len(token), 32)

    def test_starred_rss_requires_the_matching_token(self):
        wrong = self.client.get(
            reverse(
                "starred-stories-rss-feed",
                kwargs={"user_id": self.user.pk, "secret_token": "deadbeef0000"},
            )
        )
        self.assertEqual(wrong.status_code, 404)
        right = self.client.get(
            reverse(
                "starred-stories-rss-feed",
                kwargs={"user_id": self.user.pk, "secret_token": self.user.profile.secret_token},
            )
        )
        self.assertEqual(right.status_code, 200)

    def test_folder_rss_requires_the_matching_token(self):
        response = self.client.get(
            reverse(
                "folder-rss-feed",
                kwargs={
                    "user_id": self.user.pk,
                    "secret_token": "deadbeef0000",
                    "unread_filter": "all",
                    "folder_slug": "news",
                },
            )
        )
        self.assertEqual(response.status_code, 404)

    def test_autologin_rejects_a_bad_secret(self):
        response = self.client.get(
            reverse("autologin", kwargs={"username": "hardened", "secret": "deadbeef0000"})
        )
        self.assertEqual(response.status_code, 403)

    @override_settings(DEBUG=True, DEV_AUTOLOGIN_ENABLED=True)
    def test_dev_autologin_ignores_a_spoofed_host_header(self):
        response = self.client.get(
            "/reader/dev/autologin/hardened/",
            REMOTE_ADDR="10.1.2.3",
            HTTP_HOST="127.0.0.1",
        )
        self.assertEqual(response.status_code, 403)

    @override_settings(DEBUG=True, DEV_AUTOLOGIN_ENABLED=True)
    def test_dev_autologin_allows_a_loopback_peer(self):
        response = self.client.get("/reader/dev/autologin/hardened/", REMOTE_ADDR="127.0.0.1")
        self.assertEqual(response.status_code, 302)

    @override_settings(DEBUG=False, DEV_AUTOLOGIN_ENABLED=True)
    def test_dev_autologin_is_disabled_outside_debug(self):
        response = self.client.get("/reader/dev/autologin/hardened/", REMOTE_ADDR="127.0.0.1")
        self.assertEqual(response.status_code, 403)

    def test_greader_writes_need_a_token_not_just_a_session(self):
        self.client.force_login(self.user)
        get_response = self.client.get("/reader/api/0/mark-all-as-read")
        self.assertEqual(get_response.status_code, 405)
        post_response = self.client.post("/reader/api/0/mark-all-as-read", {})
        self.assertEqual(post_response.status_code, 401)

    def test_greader_token_is_revoked_when_the_secret_token_rotates(self):
        token = issue_token(self.user)
        headers = {"HTTP_AUTHORIZATION": "GoogleLogin auth=%s" % token}
        self.assertEqual(self.client.get("/reader/api/0/user-info", **headers).status_code, 200)
        self.user.profile.secret_token = "a" * 43
        self.user.profile.save(update_fields=["secret_token"])
        self.assertEqual(self.client.get("/reader/api/0/user-info", **headers).status_code, 401)

    def test_login_next_cannot_redirect_off_site(self):
        response = self.client.post(
            "/account/login",
            {
                "username": "hardened",
                "password": "correct-horse-42",
                "next": "https://evil.example.com/steal",
            },
        )
        self.assertEqual(response.status_code, 302)
        self.assertNotIn("evil.example.com", response["Location"])
