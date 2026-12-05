"""
firebase_client.py 단위 테스트 (네트워크 없이 _send를 가짜로 바꿔 실행)
실행: backend/inbound_webhook 폴더에서  python -m unittest -v test_firebase_client
"""
import io
import unittest
import urllib.error
from contextlib import redirect_stdout
from unittest import mock

import firebase_client as fc


def http_error(code):
    return urllib.error.HTTPError("https://x", code, "err", {}, io.BytesIO(b""))


class FirebaseClientTest(unittest.TestCase):
    def setUp(self):
        self.patches = [
            mock.patch.object(fc, "FIREBASE_API_KEY", "api-key"),
            mock.patch.object(fc, "FIREBASE_DB_URL", "https://db.example.app"),
            mock.patch.object(fc, "FIREBASE_EMAIL", "w@example.me"),
            mock.patch.object(fc, "FIREBASE_PASSWORD", "very-secret-pw"),
        ]
        for p in self.patches:
            p.start()
        fc._token.update({"value": "", "expires": 0.0})

    def tearDown(self):
        mock.patch.stopall()

    def test_enabled_needs_all_four_settings(self):
        self.assertTrue(fc.enabled())
        with mock.patch.object(fc, "FIREBASE_PASSWORD", ""):
            self.assertFalse(fc.enabled())

    def test_login_then_put(self):
        calls = []

        def fake_send(url, body, method):
            calls.append((url, method))
            return {"idToken": "tok", "expiresIn": "3600"} if method == "POST" else None

        with mock.patch.object(fc, "_send", fake_send):
            self.assertTrue(fc.put("devices/flag01/latest", {"a": 1}))
        self.assertIn("signInWithPassword", calls[0][0])
        self.assertEqual(calls[1], ("https://db.example.app/devices/flag01/latest.json?auth=tok", "PUT"))

    def test_token_is_reused(self):
        calls = []

        def fake_send(url, body, method):
            calls.append(method)
            return {"idToken": "tok", "expiresIn": "3600"} if method == "POST" else None

        with mock.patch.object(fc, "_send", fake_send):
            fc.put("p", {})
            fc.put("p", {})
        self.assertEqual(calls.count("POST"), 1)
        self.assertEqual(calls.count("PUT"), 2)

    def test_401_triggers_one_relogin(self):
        state = {"puts": 0, "logins": 0}

        def fake_send(url, body, method):
            if method == "POST":
                state["logins"] += 1
                return {"idToken": "tok%d" % state["logins"], "expiresIn": "3600"}
            state["puts"] += 1
            if state["puts"] == 1:
                raise http_error(401)
            return None

        with mock.patch.object(fc, "_send", fake_send):
            self.assertTrue(fc.put("p", {}))
        self.assertEqual(state, {"puts": 2, "logins": 2})

    def test_failure_returns_false_and_logs_no_secrets(self):
        def fake_send(url, body, method):
            if method == "POST":
                return {"idToken": "secret-token", "expiresIn": "3600"}
            raise http_error(403)

        out = io.StringIO()
        with mock.patch.object(fc, "_send", fake_send), redirect_stdout(out):
            self.assertFalse(fc.put("devices/flag01/latest", {}))
        log = out.getvalue()
        self.assertIn("firebase error", log)
        self.assertNotIn("secret-token", log)
        self.assertNotIn("very-secret-pw", log)
        self.assertNotIn("api-key", log)

    def test_network_error_returns_false(self):
        with mock.patch.object(fc, "_send", side_effect=TimeoutError()), \
                redirect_stdout(io.StringIO()):
            self.assertFalse(fc.put("p", {}))


if __name__ == "__main__":
    unittest.main(verbosity=2)
