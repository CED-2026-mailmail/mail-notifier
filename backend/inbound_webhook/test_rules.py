"""
rules.py 단위 테스트 (AWS 없이 가짜 테이블로 실행)
실행: backend/inbound_webhook 폴더에서  python -m unittest -v test_rules
"""
import unittest

import rules


class FakeTable:
    def __init__(self, pages):
        self.pages, self.calls = pages, 0

    def scan(self, **kwargs):
        page = self.pages[self.calls]
        self.calls += 1
        return page


class BrokenTable:
    def scan(self, **kwargs):
        raise RuntimeError("boom")


class RulesTest(unittest.TestCase):
    def setUp(self):
        rules._cache.update({"rules": None, "at": 0.0})

    def test_values_are_lowercased_and_split_by_type(self):
        built = rules.build_rules([
            {"ruleType": "vip_sender", "value": " Prof@Univ.ac.kr "},
            {"ruleType": "vip_domain", "value": "Univ.ac.kr"},
            {"ruleType": "keyword", "value": "무시됨"}])
        self.assertEqual(built["vip_senders"], {"prof@univ.ac.kr"})
        self.assertEqual(built["vip_domains"], {"univ.ac.kr"})

    def test_empty_table_means_no_vip_not_config_example(self):
        built = rules.build_rules([])
        self.assertEqual(built["vip_senders"], set())
        self.assertEqual(built["vip_domains"], set())
        self.assertEqual(built["keywords"], rules.CONFIG["keywords"])

    def test_scan_follows_last_evaluated_key(self):
        tbl = FakeTable([
            {"Items": [{"ruleType": "vip_sender", "value": "a@x.com"}],
             "LastEvaluatedKey": {"ruleType": "vip_sender", "value": "a@x.com"}},
            {"Items": [{"ruleType": "vip_sender", "value": "b@x.com"}]}])
        got = rules.get_rules(now=100, tbl=tbl)
        self.assertEqual(got["vip_senders"], {"a@x.com", "b@x.com"})
        self.assertEqual(tbl.calls, 2)

    def test_cache_is_used_within_60_seconds(self):
        tbl = FakeTable([{"Items": [{"ruleType": "vip_sender", "value": "a@x.com"}]},
                         {"Items": []}])
        rules.get_rules(now=100, tbl=tbl)
        got = rules.get_rules(now=100 + rules.CACHE_SEC - 1, tbl=tbl)
        self.assertEqual(got["vip_senders"], {"a@x.com"})
        self.assertEqual(tbl.calls, 1)

    def test_cache_expires_after_60_seconds(self):
        tbl = FakeTable([{"Items": [{"ruleType": "vip_sender", "value": "a@x.com"}]},
                         {"Items": []}])
        rules.get_rules(now=100, tbl=tbl)
        got = rules.get_rules(now=100 + rules.CACHE_SEC + 1, tbl=tbl)
        self.assertEqual(got["vip_senders"], set())
        self.assertEqual(tbl.calls, 2)

    def test_db_error_uses_last_rules_or_empty(self):
        self.assertEqual(rules.get_rules(now=100, tbl=BrokenTable())["vip_senders"], set())
        tbl = FakeTable([{"Items": [{"ruleType": "vip_sender", "value": "a@x.com"}]}])
        rules.get_rules(now=200, tbl=tbl)
        got = rules.get_rules(now=500, tbl=BrokenTable())
        self.assertEqual(got["vip_senders"], {"a@x.com"})


if __name__ == "__main__":
    unittest.main(verbosity=2)
