"""
store.py 단위 테스트 (AWS 없이 가짜 테이블로 실행)
실행: backend/inbound_webhook 폴더에서  python -m unittest -v test_store
"""
import unittest

import store


class ConditionFailed(Exception):
    response = {"Error": {"Code": "ConditionalCheckFailedException"}}


class FakeTable:
    """DynamoDB Table의 put_item·get_item·update_item 중 쓰는 부분만 흉내 낸다"""

    def __init__(self):
        self.items = {}

    def put_item(self, Item, ConditionExpression=None):
        if ConditionExpression and Item["messageId"] in self.items:
            raise ConditionFailed()
        self.items[Item["messageId"]] = dict(Item)

    def get_item(self, Key, ConsistentRead=False):
        item = self.items.get(Key["messageId"])
        return {"Item": dict(item)} if item else {}

    def update_item(self, Key, UpdateExpression, ExpressionAttributeNames,
                    ExpressionAttributeValues):
        self.items[Key["messageId"]]["status"] = ExpressionAttributeValues[":s"]


class BeginTest(unittest.TestCase):
    def setUp(self):
        self.tbl = FakeTable()

    def test_first_mail_is_new(self):
        self.assertEqual(store.begin("k1", now=1000, tbl=self.tbl), (store.NEW, None))
        self.assertEqual(self.tbl.items["k1"]["status"], store.PROCESSING)

    def test_same_key_twice_is_duplicate(self):
        store.begin("k1", now=1000, tbl=self.tbl)
        state, _ = store.begin("k1", now=1001, tbl=self.tbl)
        self.assertEqual(state, store.DUPLICATE)

    def test_done_mail_is_duplicate(self):
        store.begin("k1", now=1000, tbl=self.tbl)
        store.set_status("k1", store.DONE, tbl=self.tbl)
        state, old = store.begin("k1", now=5000, tbl=self.tbl)
        self.assertEqual((state, old["status"]), (store.DUPLICATE, store.DONE))

    def test_stale_processing_is_retried_from_start(self):
        store.begin("k1", now=1000, tbl=self.tbl)
        state, _ = store.begin("k1", now=1000 + store.STALE_SEC + 1, tbl=self.tbl)
        self.assertEqual(state, store.NEW)

    def test_fresh_processing_is_duplicate(self):
        store.begin("k1", now=1000, tbl=self.tbl)
        state, _ = store.begin("k1", now=1000 + store.STALE_SEC - 1, tbl=self.tbl)
        self.assertEqual(state, store.DUPLICATE)

    def test_notify_pending_returns_retry_with_saved_item(self):
        store.begin("k1", now=1000, tbl=self.tbl)
        store.save("k1", {"level": "urgent", "sender": "a@b.com"},
                   store.NOTIFY_PENDING, now=1001, tbl=self.tbl)
        state, old = store.begin("k1", now=2000, tbl=self.tbl)
        self.assertEqual((state, old["level"]), (store.RETRY_NOTIFY, "urgent"))

    def test_other_db_error_is_raised(self):
        class Broken(FakeTable):
            def put_item(self, **kwargs):
                raise RuntimeError("boom")
        with self.assertRaises(RuntimeError):
            store.begin("k1", tbl=Broken())


class SaveTest(unittest.TestCase):
    def test_subject_is_cut_and_ttl_is_set(self):
        tbl = FakeTable()
        record = {"sender": "a@b.com", "subject": "가" * 80, "level": "normal"}
        store.save("k1", record, store.DONE, now=1000, tbl=tbl)
        item = tbl.items["k1"]
        self.assertEqual(len(item["subject"]), store.SUBJECT_LIMIT)
        self.assertEqual(item["expiresAt"], 1000 + store.TTL_DAYS * 86400)
        self.assertEqual(item["status"], store.DONE)
        self.assertNotIn("body", item)


if __name__ == "__main__":
    unittest.main(verbosity=2)
