"""
메일 알리미 - 인바운드 웹훅 수신 Lambda (1단계: Mailgun 수신 + 서명 검증)
파일   : backend/inbound_webhook/lambda_function.py
핸들러 : lambda_function.lambda_handler
"""
import base64
import hashlib
import hmac
import json
import os
import time
from email.parser import BytesParser
from email.policy import default as email_policy
from email.utils import parseaddr
from urllib.parse import parse_qs

WEBHOOK_SECRET = os.environ.get("WEBHOOK_SECRET", "")
MAILGUN_SIGNING_KEY = os.environ.get("MAILGUN_SIGNING_KEY", "")
MAX_TIMESTAMP_SKEW = 15 * 60   # 서명 timestamp 허용 오차(초): 오래된 요청 재사용 방지
GMAIL_FORWARDING_SENDER = "forwarding-noreply@google.com"


def _response(status_code, body):
    """API Gateway(HTTP API, payload 2.0) 응답 형식"""
    return {
        "statusCode": status_code,
        "headers": {"Content-Type": "application/json; charset=utf-8"},
        "body": json.dumps(body, ensure_ascii=False),
    }


def _is_valid_key(event):
    """1차 방어: 쿼리스트링 key와 WEBHOOK_SECRET 비교 (compare_digest: 타이밍 공격 방지)"""
    if not WEBHOOK_SECRET:
        print("[ERROR] WEBHOOK_SECRET 환경변수가 비어 있음")
        return False
    params = event.get("queryStringParameters") or {}
    received = params.get("key", "")
    return hmac.compare_digest(received.encode("utf-8"),
                               WEBHOOK_SECRET.encode("utf-8"))


def _read_body(event):
    """본문을 bytes로 복원. 폼/멀티파트 본문은 base64로 인코딩되어 올 수 있음"""
    body = event.get("body") or ""
    if event.get("isBase64Encoded", False):
        return base64.b64decode(body)
    return body.encode("utf-8")


def _parse_form(raw, content_type):
    """폼 본문(bytes)을 {필드명: 문자열} 딕셔너리로 변환. 첨부파일은 건너뜀"""
    if content_type.lower().startswith("multipart/form-data"):
        header = ("MIME-Version: 1.0\r\nContent-Type: " + content_type
                  + "\r\n\r\n").encode("utf-8")
        msg = BytesParser(policy=email_policy).parsebytes(header + raw)
        fields = {}
        for part in msg.iter_parts():
            if part.get_filename():          # 첨부파일: 이번 단계에서는 사용하지 않음
                continue
            name = part.get_param("name", header="content-disposition")
            if name:
                payload = part.get_payload(decode=True) or b""
                fields[name] = payload.decode("utf-8", errors="replace")
        return fields
    # application/x-www-form-urlencoded
    parsed = parse_qs(raw.decode("utf-8", errors="replace"), keep_blank_values=True)
    return {k: v[0] for k, v in parsed.items()}


def _check_mailgun_signature(fields):
    """2차 방어: HMAC-SHA256(서명 키, timestamp + token) == signature
    반환: (통과 여부, 사유)"""
    if not MAILGUN_SIGNING_KEY:
        return False, "MAILGUN_SIGNING_KEY not set"
    timestamp = fields.get("timestamp", "")
    token = fields.get("token", "")
    signature = fields.get("signature", "")
    if not (timestamp.isdigit() and token and signature):
        return False, "signature fields missing"
    if abs(time.time() - int(timestamp)) > MAX_TIMESTAMP_SKEW:
        return False, "stale timestamp"
    expected = hmac.new(MAILGUN_SIGNING_KEY.encode("utf-8"),
                        (timestamp + token).encode("utf-8"),
                        hashlib.sha256).hexdigest()
    if not hmac.compare_digest(expected.encode("utf-8"), signature.encode("utf-8")):
        return False, "signature mismatch"
    return True, "ok"


def _mask_email(address):
    """로그용 이메일 마스킹: professor@univ.ac.kr → pr***@univ.ac.kr"""
    if "@" not in address:
        return "***"
    local, domain = address.rsplit("@", 1)
    return local[:2] + "***@" + domain


def lambda_handler(event, context):
    http = event.get("requestContext", {}).get("http", {})

    # 1) 1차 방어: URL 비밀키 검증
    if not _is_valid_key(event):
        print(json.dumps({"level": "WARN", "msg": "invalid key",
                          "sourceIp": http.get("sourceIp")}))
        return _response(403, {"result": "forbidden"})

    # 2) 본문 파싱 (Mailgun은 multipart/form-data 또는 x-www-form-urlencoded로 전송)
    headers = event.get("headers") or {}   # HTTP API는 헤더 이름을 소문자로 전달
    content_type = headers.get("content-type", "")
    try:
        fields = _parse_form(_read_body(event), content_type)
    except Exception as exc:  # 형식이 깨진 요청
        print(json.dumps({"level": "WARN", "msg": "parse error", "error": str(exc)}))
        return _response(400, {"result": "bad request"})

    # 3) 2차 방어: Mailgun 서명 검증
    ok, reason = _check_mailgun_signature(fields)
    if not ok:
        print(json.dumps({"level": "WARN", "msg": "invalid signature",
                          "reason": reason, "sourceIp": http.get("sourceIp")}))
        return _response(403, {"result": "forbidden"})

    # 4) 수신 기록: 본문은 글자 수만, 발신자는 마스킹 (본문·비밀키·event 전체 출력 금지)
    from_addr = parseaddr(fields.get("from", ""))[1].lower()
    subject = fields.get("subject", "")
    body_text = fields.get("stripped-text") or fields.get("body-plain", "")
    log = {
        "level": "INFO",
        "msg": "mail received",
        "from": _mask_email(from_addr),
        "subjectLength": len(subject),
        "bodyChars": len(body_text),
        "hasHtml": bool(fields.get("body-html")),
        "attachmentCount": fields.get("attachment-count", "0"),
        "contentType": content_type.split(";")[0],
        "requestId": context.aws_request_id,
    }
    # Gmail 전달 주소 확인 메일만 제목을 기록 (제목에 확인 코드 포함, Step 6에서 사용)
    if from_addr == GMAIL_FORWARDING_SENDER:
        log["gmailForwardingSubject"] = subject
    print(json.dumps(log, ensure_ascii=False))

    # 5) 메일 게이트웨이에는 빠르게 2xx 응답 (2xx가 아니면 재전송을 시도함)
    return _response(200, {"result": "ok", "requestId": context.aws_request_id})