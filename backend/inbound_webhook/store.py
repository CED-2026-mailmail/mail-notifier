"""
메일 알리미 - 알림 이력 저장과 중복 확인 (3단계)
파일 : backend/inbound_webhook/store.py
테이블: Alerts (파티션 키 messageId: 문자열)

처리 상태(status)
  processing     : 처리를 시작함 (조건부 쓰기로 먼저 자리를 잡는다)
  notify_pending : 판별·저장은 끝났고 Firebase 알림을 아직 못 보냄
  done           : 끝 (ignore 메일은 저장 후 바로 done)
"""
import os
import time

ALERTS_TABLE = os.environ.get("ALERTS_TABLE", "Alerts")
TTL_DAYS = 90          # 이력 보관 기간. expiresAt이 지나면 DynamoDB가 자동으로 지운다
SUBJECT_LIMIT = 50     # 저장하는 제목 글자 수. 0이면 제목을 저장하지 않는다
STALE_SEC = 60         # processing이 이보다 오래되면 이전 실행이 중간에 멈춘 것으로 본다

PROCESSING, NOTIFY_PENDING, DONE = "processing", "notify_pending", "done"
NEW, DUPLICATE, RETRY_NOTIFY = "new", "duplicate", "retry_notify"

_table = None


def table():
    """boto3는 Lambda 런타임에 들어 있다. 테스트에서는 가짜 테이블을 넘기므로 여기서만 import"""
    global _table
    if _table is None:
        import boto3
        _table = boto3.resource("dynamodb").Table(ALERTS_TABLE)
    return _table


def _is_condition_failed(exc):
    error = getattr(exc, "response", {}).get("Error", {})
    return error.get("Code") == "ConditionalCheckFailedException"


def begin(message_id, now=None, tbl=None):
    """이 메일을 처리해도 되는지 정한다. 반환: (NEW | DUPLICATE | RETRY_NOTIFY, 기존 항목)"""
    tbl = tbl or table()
    now = int(time.time() if now is None else now)
    try:
        tbl.put_item(
            Item={"messageId": message_id, "status": PROCESSING, "startedAt": now,
                  "expiresAt": now + TTL_DAYS * 86400},
            ConditionExpression="attribute_not_exists(messageId)")
        return NEW, None
    except Exception as exc:
        if not _is_condition_failed(exc):
            raise
    item = tbl.get_item(Key={"messageId": message_id}, ConsistentRead=True).get("Item", {})
    status = item.get("status")
    if status == NOTIFY_PENDING:
        return RETRY_NOTIFY, item
    if status == PROCESSING and now - int(item.get("startedAt", 0)) > STALE_SEC:
        return NEW, None
    return DUPLICATE, item


def save(message_id, record, status, now=None, tbl=None):
    """판별 결과를 저장한다. record: sender, senderName, subject, level, reason, score,
    auth, receivedAt. 본문은 받지도 저장하지도 않는다"""
    tbl = tbl or table()
    now = int(time.time() if now is None else now)
    item = {k: v for k, v in record.items() if k != "subject"}
    if SUBJECT_LIMIT > 0:
        item["subject"] = record.get("subject", "")[:SUBJECT_LIMIT]
    item.update({"messageId": message_id, "status": status, "startedAt": now,
                 "expiresAt": now + TTL_DAYS * 86400})
    tbl.put_item(Item=item)


def set_status(message_id, status, tbl=None):
    """status만 바꾼다. status는 DynamoDB 예약어라 #s로 바꿔 쓴다"""
    tbl = tbl or table()
    tbl.update_item(Key={"messageId": message_id},
                    UpdateExpression="SET #s = :s",
                    ExpressionAttributeNames={"#s": "status"},
                    ExpressionAttributeValues={":s": status})
