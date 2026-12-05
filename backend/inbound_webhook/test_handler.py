"""
lambda_handler 전체 흐름 단위 테스트 (AWS·Firebase 없이 가짜 테이블과 가짜 응답으로 실행)
실행: backend/inbound_webhook 폴더에서  python -m unittest -v test_handler
"""
import hashlib
import hmac
import io
import json
import time
import unittest
from contextlib import redirect_stdout
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from unittest import mock
from urllib.parse import urlencode

import firebase_client
import lambda_function as lf
import store
from classifier import IGNORE, URGENT, Result
from test_store import FakeTable

SIGNING_KEY = "test-signing-key"
SECRET = "test-secret"
CONTEXT = SimpleNamespace(aws_request_id="req-1")


def make_event(message_id="<m1@mail.gmail.com>", subject="보고서 마감 안내", key=SECRET):
    fields = {"from": "김교수 <prof@univ.ac.kr>", "subject": subject,
              "body-plain": "본문 내용 비밀",
              "message-headers": json.dumps([["Message-Id", message_id]])}
    ts, token = str(int(time.time())), "t" * 50
    sig = hmac.new(SIGNING_KEY.encode(), (ts + token).encode(), hashlib.sha256).hexdigest()
    fields.update({"timestamp": ts, "token": token, "signature": sig})
    return {"queryStringParameters": {"key": key} if key else {},
            "headers": {"content-type": "application/x-www-form-urlencoded"},
            "body": urlencode(fields), "isBase64Encoded": False,
            "requestContext": {"http": {"sourceIp": "1.2.3.4"}}}


class HandlerTest(unittest.TestCase):
    def setUp(self):
        self.tbl = FakeTable()
        self.put_calls = []
        self.put_ok = True
        self.classify_calls = 0
        self.level = URGENT

        def fake_classify(mail, rules, ask_ai=None):
            self.classify_calls += 1
            return Result(self.level, ["VIP 발신자", "제목:마감"], 8)

        def fake_put(path, value):
            self.put_calls.append((path, value))
            return self.put_ok

        for p in (mock.patch.object(lf, "WEBHOOK_SECRET", SECRET),
                  mock.patch.object(lf, "MAILGUN_SIGNING_KEY", SIGNING_KEY),
                  mock.patch.object(store, "table", lambda: self.tbl),
                  mock.patch.object(lf, "classify", fake_classify),
                  mock.patch.object(lf.rules, "get_rules", lambda: {}),
                  mock.patch.object(firebase_client, "enabled", lambda: True),
                  mock.patch.object(firebase_client, "put", fake_put)):
            p.start()
        self.addCleanup(mock.patch.stopall)

    def call(self, event):
        with redirect_stdout(io.StringIO()) as out:
            response = lf.lambda_handler(event, CONTEXT)
        return response["statusCode"], json.loads(response["body"]), out.getvalue()

    def only_item(self):
        self.assertEqual(len(self.tbl.items), 1)
        return next(iter(self.tbl.items.values()))

    def test_new_mail_is_saved_and_notified(self):
        status, body, _ = self.call(make_event())
        self.assertEqual((status, body["importance"]), (200, URGENT))
        item = self.only_item()
        self.assertEqual(item["status"], store.DONE)
        self.assertEqual(item["sender"], "prof@univ.ac.kr")
        path, notice = self.put_calls[0]
        self.assertEqual(path, "devices/flag01/latest")
        self.assertEqual(set(notice), {"messageId", "sender", "importance",
                                       "displayText", "receivedAt"})
        self.assertEqual((notice["sender"], notice["importance"]), ("김교수", URGENT))
        self.assertEqual(len(notice["messageId"]), 16)

    def test_body_is_not_stored_and_subject_is_cut(self):
        self.call(make_event(subject="가" * 80))
        item = self.only_item()
        self.assertEqual(len(item["subject"]), store.SUBJECT_LIMIT)
        self.assertNotIn("본문 내용 비밀", json.dumps(item, ensure_ascii=False))

    def test_same_mail_twice_is_duplicate_and_notified_once(self):
        self.call(make_event())
        status, body, out = self.call(make_event())
        self.assertEqual((status, body["result"]), (200, "duplicate"))
        self.assertIn('"msg": "duplicate"', out)
        self.assertEqual(len(self.put_calls), 1)
        self.assertEqual(self.classify_calls, 1)

    def test_ignore_mail_is_stored_but_not_notified(self):
        self.level = IGNORE
        status, body, _ = self.call(make_event())
        self.assertEqual((status, body["importance"]), (200, IGNORE))
        self.assertEqual(self.only_item()["status"], store.DONE)
        self.assertEqual(self.put_calls, [])

    def test_firebase_failure_returns_500_then_retry_only_notifies(self):
        self.put_ok = False
        status, _, _ = self.call(make_event())
        self.assertEqual(status, 500)
        self.assertEqual(self.only_item()["status"], store.NOTIFY_PENDING)

        self.put_ok = True                      # Mailgun 재전송
        status, body, _ = self.call(make_event())
        self.assertEqual((status, body["importance"]), (200, URGENT))
        self.assertEqual(self.classify_calls, 1)        # 다시 판별하지 않는다
        self.assertEqual(len(self.put_calls), 2)
        self.assertEqual(self.put_calls[1][1]["sender"], "김교수")
        self.assertEqual(self.only_item()["status"], store.DONE)

    def test_retry_older_than_30_minutes_is_skipped(self):
        self.put_ok = False
        self.call(make_event())
        item = self.only_item()
        item["receivedAt"] = (datetime.now(timezone.utc) - timedelta(minutes=31)
                              ).strftime("%Y-%m-%dT%H:%M:%SZ")
        self.put_ok = True
        status, body, _ = self.call(make_event())
        self.assertEqual((status, body["result"]), (200, "skipped"))
        self.assertEqual(len(self.put_calls), 1)        # 재전송 때는 알림을 보내지 않았다
        self.assertEqual(self.only_item()["status"], store.DONE)

    def test_db_error_on_begin_returns_500(self):
        def broken():
            raise RuntimeError("boom")
        with mock.patch.object(store, "table", broken):
            status, _, out = self.call(make_event())
        self.assertEqual(status, 500)
        self.assertIn("store error", out)
        self.assertEqual(self.put_calls, [])

    def test_firebase_not_configured_still_finishes(self):
        with mock.patch.object(firebase_client, "enabled", lambda: False):
            status, _, out = self.call(make_event())
        self.assertEqual(status, 200)
        self.assertIn("firebase disabled", out)
        self.assertEqual(self.only_item()["status"], store.DONE)
        self.assertEqual(self.put_calls, [])

    def test_wrong_key_is_forbidden_and_nothing_is_stored(self):
        status, _, _ = self.call(make_event(key="wrong"))
        self.assertEqual(status, 403)
        self.assertEqual(self.tbl.items, {})


if __name__ == "__main__":
    unittest.main(verbosity=2)
