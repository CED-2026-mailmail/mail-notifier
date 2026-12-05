"""
대시보드 API 단위 테스트 (AWS 없이 가짜 테이블로 실행)
실행: backend/dashboard_api 폴더에서  python -m unittest -v
"""
import json
import unittest
from unittest import mock

import lambda_function as lf

TOKEN = "good-token"


class FakeTable:
    def __init__(self, items=()):
        self.items = list(items)

    def scan(self, **kwargs):
        return {"Items": [dict(i) for i in self.items]}

    def put_item(self, Item):
        self.items = [i for i in self.items
                      if (i["ruleType"], i["value"]) != (Item["ruleType"], Item["value"])]
        self.items.append(dict(Item))

    def delete_item(self, Key):
        self.items = [i for i in self.items
                      if (i["ruleType"], i["value"]) != (Key["ruleType"], Key["value"])]


def event(route, token=TOKEN, query=None, body=None):
    return {"routeKey": route, "headers": {"x-dashboard-token": token} if token else {},
            "queryStringParameters": query, "body": json.dumps(body) if body else None}


class DashboardApiTest(unittest.TestCase):
    def setUp(self):
        self.alerts = FakeTable([
            {"messageId": "a", "receivedAt": "2026-12-01T01:00:00Z", "sender": "a@x.com",
             "senderName": "에이", "level": "normal", "subject": "비밀 제목", "score": 0},
            {"messageId": "b", "receivedAt": "2026-12-01T03:00:00Z", "sender": "b@x.com",
             "senderName": "비", "level": "urgent", "subject": "비밀 제목2", "score": 8},
            {"messageId": "c", "receivedAt": "2026-12-01T02:00:00Z", "sender": "c@x.com",
             "senderName": "씨", "level": "important"},
            {"messageId": "d"},                       # 처리 중이라 receivedAt 없음
        ])
        self.rules = FakeTable()
        tables = {lf.ALERTS_TABLE: self.alerts, lf.RULES_TABLE: self.rules}
        for p in (mock.patch.object(lf, "DASHBOARD_TOKENS", [TOKEN, "other-token"]),
                  mock.patch.object(lf, "_table", lambda name: tables[name])):
            p.start()
        self.addCleanup(mock.patch.stopall)

    def call(self, *args, **kwargs):
        response = lf.lambda_handler(event(*args, **kwargs), None)
        return response["statusCode"], json.loads(response["body"])

    def test_missing_or_wrong_token_is_403(self):
        for token in (None, "", "wrong"):
            status, _ = self.call("GET /dashboard/alerts", token=token)
            self.assertEqual(status, 403)
        with mock.patch.object(lf, "DASHBOARD_TOKENS", []):
            self.assertEqual(self.call("GET /dashboard/alerts", token="")[0], 403)

    def test_alerts_newest_first_without_subject(self):
        status, body = self.call("GET /dashboard/alerts")
        self.assertEqual(status, 200)
        self.assertEqual([a["sender"] for a in body["alerts"]],
                         ["b@x.com", "c@x.com", "a@x.com"])
        self.assertNotIn("subject", json.dumps(body, ensure_ascii=False))
        self.assertEqual(set(body["alerts"][0]),
                         {"receivedAt", "sender", "senderName", "level"})

    def test_alerts_limit(self):
        _, body = self.call("GET /dashboard/alerts", query={"limit": "2"})
        self.assertEqual(len(body["alerts"]), 2)
        _, body = self.call("GET /dashboard/alerts", query={"limit": "abc"})
        self.assertEqual(len(body["alerts"]), 3)

    def test_rule_add_list_delete(self):
        status, _ = self.call("POST /dashboard/rules",
                              body={"ruleType": "vip_sender", "value": " Prof@Univ.ac.kr "})
        self.assertEqual(status, 200)
        self.call("POST /dashboard/rules", body={"ruleType": "vip_domain", "value": "univ.ac.kr"})
        self.call("POST /dashboard/rules", body={"ruleType": "vip_domain", "value": "univ.ac.kr"})
        _, body = self.call("GET /dashboard/rules")
        self.assertEqual([(r["ruleType"], r["value"]) for r in body["rules"]],
                         [("vip_domain", "univ.ac.kr"), ("vip_sender", "prof@univ.ac.kr")])
        status, _ = self.call("DELETE /dashboard/rules",
                              query={"ruleType": "vip_sender", "value": "prof@univ.ac.kr"})
        self.assertEqual(status, 200)
        _, body = self.call("GET /dashboard/rules")
        self.assertEqual(len(body["rules"]), 1)

    def test_invalid_rules_are_rejected(self):
        bad = [{"ruleType": "keyword", "value": "마감"},
               {"ruleType": "vip_sender", "value": "not-an-email"},
               {"ruleType": "vip_domain", "value": "@univ.ac.kr"},
               {"ruleType": "vip_sender", "value": 123},
               {"value": "a@b.com"}]
        for body in bad:
            self.assertEqual(self.call("POST /dashboard/rules", body=body)[0], 400, body)
        self.assertEqual(self.rules.items, [])
        status, _ = self.call("DELETE /dashboard/rules",
                              query={"ruleType": "keyword", "value": "x"})
        self.assertEqual(status, 400)

    def test_unknown_route_and_db_error(self):
        self.assertEqual(self.call("GET /dashboard/unknown")[0], 404)

        def broken(name):
            raise RuntimeError("boom")
        with mock.patch.object(lf, "_table", broken):
            self.assertEqual(self.call("GET /dashboard/rules")[0], 500)


if __name__ == "__main__":
    unittest.main(verbosity=2)
