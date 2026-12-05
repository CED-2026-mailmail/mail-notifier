"""
메일 알리미 - 판별 규칙 읽기 (3단계)
파일 : backend/inbound_webhook/rules.py
테이블: Rules (파티션 키 ruleType, 정렬 키 value)
  ruleType = vip_sender : value = 메일 주소 전체 (예: prof@univ.ac.kr)
  ruleType = vip_domain : value = 도메인 (예: univ.ac.kr)
키워드·제외 표현·점수는 classifier.py의 CONFIG에 그대로 둔다.
"""
import json
import os
import time

from classifier import CONFIG

RULES_TABLE = os.environ.get("RULES_TABLE", "Rules")
CACHE_SEC = 60         # 이 시간 동안은 DB를 다시 읽지 않는다 (대시보드 변경은 최대 60초 뒤 반영)
RULE_TYPES = {"vip_sender": "vip_senders", "vip_domain": "vip_domains"}

_table = None
_cache = {"rules": None, "at": 0.0}


def table():
    global _table
    if _table is None:
        import boto3
        _table = boto3.resource("dynamodb").Table(RULES_TABLE)
    return _table


def _scan_all(tbl):
    """Scan은 한 번에 1MB까지만 돌려주므로 LastEvaluatedKey가 없을 때까지 반복"""
    items, kwargs = [], {}
    while True:
        page = tbl.scan(**kwargs)
        items.extend(page.get("Items", []))
        if "LastEvaluatedKey" not in page:
            return items
        kwargs["ExclusiveStartKey"] = page["LastEvaluatedKey"]


def build_rules(items):
    """Rules 항목 목록 → classify()에 넘길 규칙 dict. CONFIG의 예시 VIP는 쓰지 않는다"""
    rules = dict(CONFIG)
    for key in RULE_TYPES.values():
        rules[key] = set()
    for item in items:
        key = RULE_TYPES.get(item.get("ruleType"))
        value = str(item.get("value", "")).strip().lower()
        if key and value:
            rules[key].add(value)
    return rules


def get_rules(now=None, tbl=None):
    """캐시가 60초 안이면 캐시를, 아니면 DB를 읽는다.
    DB를 못 읽으면 마지막으로 읽은 규칙을 쓰고, 그것도 없으면 VIP 없이 판별한다"""
    now = time.time() if now is None else now
    if _cache["rules"] is not None and now - _cache["at"] < CACHE_SEC:
        return _cache["rules"]
    try:
        _cache["rules"] = build_rules(_scan_all(tbl or table()))
        _cache["at"] = now
    except Exception as exc:
        print(json.dumps({"level": "WARN", "msg": "rules load error",
                          "error": type(exc).__name__}))
        if _cache["rules"] is None:
            return build_rules([])
    return _cache["rules"]
