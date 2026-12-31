"""Messenger mini-app login through POST /auth/messengers/{provider}/.

Only ``eitaa`` is a valid provider. Valid HMAC-signed ``init_data`` returns
the Knox ``{token, expiry}`` shape. Missing or invalid ``init_data``, a
wrong hash, and a stale ``auth_date`` return 400. A missing
``EITAA_APP_TOKEN`` returns 503. Repeat logins reuse the MessengerAccount
keyed by (provider, external_id); a new external_id creates a separate user.

Failures are left failing. Nothing here is skipped or marked xfail, and
these tests do not change the application code.
"""

import hashlib
import hmac
import json
import os
import time
from unittest.mock import patch
from urllib.parse import parse_qsl, urlencode

from django.contrib.auth import get_user_model
from django.test import override_settings
from rest_framework import status

from account.models import MessengerAccount
from account.tests.utils import AccountAPITestCase

User = get_user_model()

APP_TOKEN = "test-eitaa-app-token"
LOGIN_URL = "/auth/messengers/eitaa/"
MAX_AGE_SECONDS = 86400
FROZEN_NOW = 1_800_000_000


def sign_init_data(fields, app_token=APP_TOKEN):
    """Build query-string initData with the Eitaa/Telegram WebApp HMAC."""
    payload = {key: str(value) for key, value in fields.items() if key != "hash"}
    data_check_string = "\n".join(
        f"{key}={value}" for key, value in sorted(payload.items())
    )
    secret_key = hmac.new(
        b"WebAppData", app_token.encode("utf-8"), hashlib.sha256
    ).digest()
    payload["hash"] = hmac.new(
        secret_key, data_check_string.encode("utf-8"), hashlib.sha256
    ).hexdigest()
    return urlencode(payload)


def eitaa_init_data(external_id, *, auth_date=None, first_name="Mehdi"):
    if auth_date is None:
        auth_date = int(time.time())
    return sign_init_data(
        {
            "auth_date": str(auth_date),
            "user": json.dumps(
                {"id": external_id, "first_name": first_name},
                separators=(",", ":"),
            ),
        }
    )


@override_settings(
    ALLOWED_HOSTS=["*"],
    EITAA_APP_TOKEN=APP_TOKEN,
    EITAA_REMOTE_VERIFY=False,
)
class MessengerLoginTests(AccountAPITestCase):
    def post_login(self, init_data=None, provider="eitaa", payload=None):
        if payload is None:
            payload = {} if init_data is None else {"init_data": init_data}
        return self.client.post(
            f"/auth/messengers/{provider}/",
            payload,
            format="json",
        )

    def test_unknown_provider_returns_404(self):
        response = self.post_login(eitaa_init_data(279058397), provider="telegram")
        self.assert_status(response, status.HTTP_404_NOT_FOUND, "unknown provider")

    def test_valid_init_data_returns_knox_token_and_expiry(self):
        response = self.post_login(eitaa_init_data(279058397))
        self.assert_status(response, status.HTTP_200_OK, "valid eitaa login")
        self.assertEqual(set(response.data.keys()), {"token", "expiry"})
        self.assertTrue(response.data["token"])
        self.assertTrue(response.data["expiry"])

    def test_missing_init_data_returns_400(self):
        response = self.post_login()
        self.assert_status(response, status.HTTP_400_BAD_REQUEST, "missing init_data")

    def test_invalid_init_data_returns_400(self):
        response = self.post_login("not-valid-init-data")
        self.assert_status(response, status.HTTP_400_BAD_REQUEST, "invalid init_data")

    def test_wrong_hash_returns_400(self):
        fields = dict(parse_qsl(eitaa_init_data(279058397), keep_blank_values=True))
        fields["hash"] = "0" * 64
        response = self.post_login(urlencode(fields))
        self.assert_status(response, status.HTTP_400_BAD_REQUEST, "wrong hash")

    def test_stale_auth_date_returns_400(self):
        stale = FROZEN_NOW - MAX_AGE_SECONDS - 1
        with patch("account.messenger.time.time", return_value=FROZEN_NOW):
            response = self.post_login(eitaa_init_data(279058397, auth_date=stale))
        self.assert_status(response, status.HTTP_400_BAD_REQUEST, "stale auth_date")

    def test_missing_app_token_returns_503(self):
        init_data = eitaa_init_data(279058397)
        with override_settings(EITAA_APP_TOKEN=""), patch.dict(os.environ):
            os.environ.pop("EITAA_APP_TOKEN", None)
            response = self.post_login(init_data)
        self.assert_status(
            response,
            status.HTTP_503_SERVICE_UNAVAILABLE,
            "missing EITAA_APP_TOKEN",
        )

    def test_repeat_login_reuses_messenger_account_and_user(self):
        first = self.post_login(eitaa_init_data(279058397))
        self.assert_status(first, status.HTTP_200_OK, "first login")
        account = MessengerAccount.objects.get(
            provider=MessengerAccount.EITAA, external_id="279058397"
        )
        user_id = account.user_id

        second = self.post_login(eitaa_init_data(279058397))
        self.assert_status(second, status.HTTP_200_OK, "repeat login")
        self.assertEqual(
            MessengerAccount.objects.filter(
                provider=MessengerAccount.EITAA, external_id="279058397"
            ).count(),
            1,
        )
        account.refresh_from_db()
        self.assertEqual(account.user_id, user_id)
        self.assertEqual(User.objects.filter(pk=user_id).count(), 1)

    def test_new_external_id_creates_separate_user(self):
        first = self.post_login(eitaa_init_data(279058397))
        self.assert_status(first, status.HTTP_200_OK, "first external user")
        second = self.post_login(eitaa_init_data(111111111))
        self.assert_status(second, status.HTTP_200_OK, "second external user")

        accounts = list(
            MessengerAccount.objects.filter(provider=MessengerAccount.EITAA).order_by(
                "external_id"
            )
        )
        self.assertEqual(len(accounts), 2)
        self.assertEqual(
            {account.external_id for account in accounts},
            {"111111111", "279058397"},
        )
        self.assertNotEqual(accounts[0].user_id, accounts[1].user_id)
