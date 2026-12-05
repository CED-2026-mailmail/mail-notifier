"""
메일 알리미 - 대시보드 조회 API Lambda (3단계, 이슈 D)
파일   : backend/dashboard_api/lambda_function.py
핸들러 : lambda_function.lambda_handler
경로(같은 HTTP API, 이 함수는 웹훅 함수와 따로 배포한다)
  GET    /dashboard/alerts   최근 알림 (최신순). 쿼리 limit: 기본 50, 최대 200
  GET    /dashboard/rules    VIP 목록
  POST   /dashboard/rules    VIP 추가  {"ruleType": "vip_sender" | "vip_domain", "value": "..."}
  DELETE /dashboard/rules    VIP 삭제  쿼리 ruleType, value
모든 요청에 헤더 x-dashboard-token 이 필요하다 (환경변수 DASHBOARD_TOKENS, 쉼표로 구분).
"""
import base64
import hmac
import json
import os
import re
from datetime import datetime, timezone

ALERTS_TABLE = os.environ.get("ALERTS_TABLE", "Alerts")
RULES_TABLE = os.environ.get("RULES_TABLE", "Rules")
DASHBOARD_TOKENS = [t.strip() for t in os.environ.get("DASHBOARD_TOKENS", "").split(",")
                    if t.strip()]
DEFAULT_LIMIT, MAX_LIMIT = 50, 200
RULE_TYPES = ("vip_sender", "vip_domain")
EMAIL_RE = re.compile(r"^[a-z0-9._%+\-]+@[a-z0-9\-]+(\.[a-z0-9\-]+)+$")
DOMAIN_RE = re.compile(r"^[a-z0-9\-]+(\.[a-z0-9\-]+)+$")

_tables = {}


def _table(name):
    """boto3는 Lambda 런타임에 들어 있다. 테스트에서는 이 함수를 가짜로 바꾼다"""
    if name not in _tables:
        import boto3
        _tables[name] = boto3.resource("dynamodb").Table(name)
    return _tables[name]


def _response(status_code, body):
    return {
        "statusCode": status_code,
        "headers": {"Content-Type": "application/json; charset=utf-8"},
        "body": json.dumps(body, ensure_ascii=False, default=str),
    }


def _token_ok(event):
    """x-dashboard-token 을 허용 토큰들과 비교 (compare_digest: 타이밍 공격 방지)"""
    received = ((event.get("headers") or {}).get("x-dashboard-token") or "").encode("utf-8")
    ok = False
    for token in DASHBOARD_TOKENS:
        ok = hmac.compare_digest(received, token.encode("utf-8")) or ok
    return ok


def _scan_all(tbl, **kwargs):
    """Scan은 한 번에 1MB까지만 돌려주므로 LastEvaluatedKey가 없을 때까지 반복"""
    items = []
    while True:
        page = tbl.scan(**kwargs)
        items.extend(page.get("Items", []))
        if "LastEvaluatedKey" not in page:
            return items
        kwargs["ExclusiveStartKey"] = page["LastEvaluatedKey"]


def _limit(event):
    params = event.get("queryStringParameters") or {}
    try:
        value = int(params.get("limit", DEFAULT_LIMIT))
    except (TypeError, ValueError):
        return DEFAULT_LIMIT
    return max(1, min(value, MAX_LIMIT))


def list_alerts(event):
    """최신순 이력. 시각·발신자·등급만 돌려주고 제목·점수 등은 내보내지 않는다.
    level은 DynamoDB 예약어라 #lv로 바꿔 쓴다"""
    items = _scan_all(_table(ALERTS_TABLE),
                      ProjectionExpression="receivedAt, sender, senderName, #lv",
                      ExpressionAttributeNames={"#lv": "level"})
    items = [i for i in items if i.get("receivedAt")]       # 아직 처리 중인 항목은 제외
    items.sort(key=lambda i: i["receivedAt"], reverse=True)
    alerts = [{"receivedAt": i["receivedAt"], "sender": i.get("sender", ""),
               "senderName": i.get("senderName", ""), "level": i.get("level", "")}
              for i in items[:_limit(event)]]
    return _response(200, {"alerts": alerts})


def list_rules(event):
    items = _scan_all(_table(RULES_TABLE))
    items.sort(key=lambda i: (i.get("ruleType", ""), i.get("value", "")))
    return _response(200, {"rules": [{"ruleType": i.get("ruleType"), "value": i.get("value"),
                                      "addedAt": i.get("addedAt", "")} for i in items]})


def _valid_rule(rule_type, value):
    """ruleType은 vip_sender·vip_domain만, 값은 소문자 메일 주소·도메인 형식만 허용"""
    if rule_type not in RULE_TYPES or not isinstance(value, str):
        return None
    value = value.strip().lower()
    pattern = EMAIL_RE if rule_type == "vip_sender" else DOMAIN_RE
    return value if pattern.match(value) else None


def _json_body(event):
    raw = event.get("body") or ""
    if event.get("isBase64Encoded"):
        raw = base64.b64decode(raw).decode("utf-8")
    data = json.loads(raw or "{}")
    return data if isinstance(data, dict) else {}


def add_rule(event):
    try:
        data = _json_body(event)
    except (ValueError, UnicodeDecodeError):
        return _response(400, {"result": "bad request"})
    value = _valid_rule(data.get("ruleType"), data.get("value"))
    if value is None:
        return _response(400, {"result": "invalid ruleType or value"})
    _table(RULES_TABLE).put_item(Item={
        "ruleType": data["ruleType"], "value": value,
        "addedAt": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")})
    return _response(200, {"result": "added", "ruleType": data["ruleType"], "value": value})


def delete_rule(event):
    params = event.get("queryStringParameters") or {}
    value = _valid_rule(params.get("ruleType"), params.get("value"))
    if value is None:
        return _response(400, {"result": "invalid ruleType or value"})
    _table(RULES_TABLE).delete_item(Key={"ruleType": params["ruleType"], "value": value})
    return _response(200, {"result": "deleted", "ruleType": params["ruleType"], "value": value})


ROUTES = {
    "GET /dashboard/alerts": list_alerts,
    "GET /dashboard/rules": list_rules,
    "POST /dashboard/rules": add_rule,
    "DELETE /dashboard/rules": delete_rule,
}


def lambda_handler(event, context):
    if not _token_ok(event):
        return _response(403, {"result": "forbidden"})
    route = ROUTES.get(event.get("routeKey", ""))
    if route is None:
        return _response(404, {"result": "not found"})
    try:
        return route(event)
    except Exception as exc:
        print(json.dumps({"level": "ERROR", "msg": "dashboard error",
                          "route": event.get("routeKey"), "error": type(exc).__name__}))
        return _response(500, {"result": "error"})
