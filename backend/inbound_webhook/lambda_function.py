"""
메일 알리미 - 인바운드 웹훅 수신 Lambda (3단계: 수신 + 서명 검증 + 판별 + 저장 + 알림)
파일   : backend/inbound_webhook/lambda_function.py
핸들러 : lambda_function.lambda_handler
같이 배포할 파일: classifier.py, ai_client.py, store.py, rules.py, firebase_client.py
"""
import base64
import hashlib
import hmac
import html
import json
import os
import re
import time
from datetime import datetime, timezone
from email.header import decode_header, make_header
from email.parser import BytesParser
from email.policy import default as email_policy
from email.utils import parseaddr
from urllib.parse import parse_qs

import ai_client
import firebase_client
import rules
import store
from classifier import IGNORE, IMPORTANT, Mail, Result, classify

WEBHOOK_SECRET = os.environ.get("WEBHOOK_SECRET", "")
MAILGUN_SIGNING_KEY = os.environ.get("MAILGUN_SIGNING_KEY", "")
MAX_TIMESTAMP_SKEW = 15 * 60   # 서명 timestamp 허용 오차(초): 오래된 요청 재사용 방지
GMAIL_FORWARDING_SENDER = "forwarding-noreply@google.com"
# 발신자 인증: Gmail이 원래 메일을 받을 때 남긴 인증 결과만 믿는다
REQUIRE_SENDER_AUTH = os.environ.get("REQUIRE_SENDER_AUTH", "true").lower() != "false"
GMAIL_AUTHSERV_ID = "mx.google.com"
AUTH_HEADER_NAMES = ("arc-authentication-results", "authentication-results")
BODY_LIMIT = 20000             # 판별에 쓰는 본문 최대 글자 수
SENDER_NAME_LIMIT = 8          # OLED에 표시할 발신자 이름 최대 글자 수
DEVICE_ID = os.environ.get("DEVICE_ID", "flag01")
NOTIFY_MAX_AGE_SEC = 30 * 60   # 재전송으로 알림을 다시 보낼 때, 이보다 오래된 메일은 알리지 않는다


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


def _header_pairs(fields):
    """Mailgun message-headers(JSON 문자열: [[이름, 값], ...])를 리스트로 변환"""
    try:
        pairs = json.loads(fields.get("message-headers") or "[]")
        return [(str(name), str(value)) for name, value in pairs]
    except (ValueError, TypeError):
        return []


def _domain_of(address):
    return address.rsplit("@", 1)[-1].lower() if "@" in address else ""


def _check_sender_auth(pairs, from_domain):
    """From 주소가 진짜인지 판단. 반환: (통과 여부, 근거)
    Gmail(mx.google.com)이 남긴 인증 결과에서 dmarc=pass, 또는 From 도메인과
    같은 도메인의 dkim/spf pass를 찾는다. Mailgun의 SPF 결과는 Gmail 전달 때문에
    Gmail 서버를 검사한 값이라 쓰지 않는다."""
    found = False
    seen = set()
    for name, value in pairs:
        lname = name.lower()
        # 맨 위(Gmail이 마지막에 붙인) 헤더만 믿는다. 아래쪽 같은 이름의 헤더는
        # 보낸 사람이 원본 메일에 직접 써 넣은 위조일 수 있다
        if lname not in AUTH_HEADER_NAMES or lname in seen:
            continue
        seen.add(lname)
        v = value.lower()
        head = [token.strip() for token in v.split(";")[:2]]
        if GMAIL_AUTHSERV_ID not in head:          # 다른 서버가 쓴 결과는 무시
            continue
        found = True
        m = re.search(r"dmarc=pass[^;]*header\.from=([^\s;]+)", v)
        if m and m.group(1) == from_domain:
            return True, "dmarc"
        m = re.search(r"dkim=pass[^;]*header\.[id]=([^\s;]+)", v)
        if m:
            signer = m.group(1).rsplit("@", 1)[-1]
            if from_domain == signer or from_domain.endswith("." + signer):
                return True, "dkim"
        m = re.search(r"spf=pass[^;]*smtp\.mailfrom=([^\s;]+)", v)
        if m and _domain_of(m.group(1)) == from_domain:
            return True, "spf"
    if not found:
        return (not REQUIRE_SENDER_AUTH), "no-header"
    return False, "fail"


def _spam_score(headers):
    """Mailgun 스팸 필터(MIME 헤더 표시 모드)가 붙이는 X-Mailgun-Sscore. 없으면 0"""
    try:
        return float(headers.get("x-mailgun-sscore", "0"))
    except ValueError:
        return 0.0


def _message_key(headers, from_addr, subject):
    """중복 확인용 메일 키(16자). 3단계 DynamoDB 키와 ESP32 messageId로 쓴다"""
    source = headers.get("message-id") or (from_addr + "|" + subject + "|"
                                           + headers.get("date", ""))
    return hashlib.sha256(source.strip().encode("utf-8")).hexdigest()[:16]


def _html_to_text(html_text):
    """HTML만 있는 메일의 본문을 판별용 텍스트로 변환"""
    text = re.sub(r"(?is)<(script|style).*?</\1>", " ", html_text)
    text = re.sub(r"(?s)<[^>]+>", " ", text)
    return re.sub(r"\s+", " ", html.unescape(text)).strip()


def _build_mail(fields):
    """Mailgun 폼 필드 → classifier.Mail. 반환: (Mail, 인증 근거, 헤더 dict)"""
    pairs = _header_pairs(fields)
    headers = {}
    for name, value in pairs:
        headers.setdefault(name.lower(), value)   # 같은 이름이면 맨 위(최신) 값
    from_addr = parseaddr(fields.get("from", ""))[1].lower()
    auth_ok, auth_by = _check_sender_auth(pairs, _domain_of(from_addr))
    body = fields.get("stripped-text") or fields.get("body-plain", "")
    if not body.strip() and fields.get("body-html"):
        body = _html_to_text(fields["body-html"])
    mail = Mail(sender=from_addr,
                subject=fields.get("subject", ""),
                body=body[:BODY_LIMIT],
                headers=headers,
                spam_score=_spam_score(headers),
                auth_ok=auth_ok)
    return mail, auth_by, headers


def _display_name(from_field, from_addr):
    """From 헤더의 이름 부분. '김교수 <prof@univ.ac.kr>' → 김교수, 이름이 없으면 주소 앞부분"""
    name = parseaddr(from_field)[0]
    try:
        name = str(make_header(decode_header(name)))   # =?UTF-8?B?...?= 형식 해독
    except Exception:
        pass
    name = name.strip().strip('"') or from_addr.split("@")[0]
    return name[:SENDER_NAME_LIMIT]


def _now_iso():
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _age_sec(iso_text):
    try:
        then = datetime.fromisoformat(iso_text.replace("Z", "+00:00"))
    except ValueError:
        return 0
    return (datetime.now(timezone.utc) - then).total_seconds()


def _notice(message_key, sender_name, level, received_at):
    """ESP32가 읽는 알림 상태: 중간 보고서의 네 필드 + 수신 시각"""
    return {"messageId": message_key, "sender": sender_name, "importance": level,
            "displayText": "", "receivedAt": received_at}


def _finish(message_key):
    """알림까지 끝난 메일을 done으로 표시. 실패해도 알림은 이미 나갔으므로 로그만 남긴다"""
    try:
        store.set_status(message_key, store.DONE)
    except Exception as exc:
        print(json.dumps({"level": "WARN", "msg": "store error", "step": "finish",
                          "error": type(exc).__name__, "messageKey": message_key}))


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

    # 4) 메일 정보 구성과 메일 키 계산
    from_field = fields.get("from", "")
    from_addr = parseaddr(from_field)[1].lower()
    subject = fields.get("subject", "")
    try:
        mail, auth_by, mail_headers = _build_mail(fields)
    except Exception as exc:
        print(json.dumps({"level": "ERROR", "msg": "build error",
                          "error": type(exc).__name__}))
        mail, auth_by, mail_headers = None, "error", {}
    message_key = _message_key(mail_headers, from_addr, subject)

    # 5) 중복 확인: 판별·AI 호출보다 먼저 한다 (재전송 때 비용과 알림이 두 번 나가지 않게)
    #    DB 오류는 500 → Mailgun이 10분쯤 뒤 다시 보낸다
    try:
        state, old = store.begin(message_key)
    except Exception as exc:
        print(json.dumps({"level": "ERROR", "msg": "store error", "step": "begin",
                          "error": type(exc).__name__, "messageKey": message_key}))
        return _response(500, {"result": "retry later"})
    if state == store.DUPLICATE:
        print(json.dumps({"level": "INFO", "msg": "duplicate", "messageKey": message_key,
                          "status": old.get("status")}))
        return _response(200, {"result": "duplicate"})

    if state == store.RETRY_NOTIFY:
        # 지난번에 Firebase 쓰기만 실패한 메일: 다시 판별하지 않고 저장된 결과로 알림만 보낸다
        level = old.get("level", IMPORTANT)
        notice = _notice(message_key, old.get("senderName", ""), level,
                         old.get("receivedAt", ""))
        if _age_sec(old.get("receivedAt", "")) > NOTIFY_MAX_AGE_SEC:
            print(json.dumps({"level": "WARN", "msg": "notify skipped (too old)",
                              "messageKey": message_key}))
            _finish(message_key)
            return _response(200, {"result": "skipped"})
    else:
        # 6) 중요도 판별. 판별 오류는 important로 처리하고 계속 진행한다
        try:
            if mail is None:
                raise ValueError("mail not built")
            ask_ai = ai_client.ask if ai_client.enabled() else None
            result = classify(mail, rules.get_rules(), ask_ai)
        except Exception as exc:
            print(json.dumps({"level": "ERROR", "msg": "classify error",
                              "error": type(exc).__name__}))
            result = Result(IMPORTANT, ["판별 오류, 기본값"], 0)
        level = result.level
        received_at = _now_iso()
        sender_name = _display_name(from_field, from_addr)

        # 7) 기록: 로그에는 제목·본문 내용을 남기지 않는다. DynamoDB에는 제목 앞부분만 저장
        log = {
            "level": "INFO",
            "msg": "mail received",
            "from": _mask_email(from_addr),
            "subjectLength": len(subject),
            "bodyChars": len(mail.body) if mail else 0,
            "hasHtml": bool(fields.get("body-html")),
            "attachmentCount": fields.get("attachment-count", "0"),
            "contentType": content_type.split(";")[0],
            "importance": level,
            "score": result.score,
            "reason": result.reason,
            "auth": auth_by,
            "spamScore": mail.spam_score if mail else None,
            "messageKey": message_key,
            "requestId": context.aws_request_id,
        }
        # Gmail 전달 주소 확인 메일만 제목을 기록 (제목에 확인 코드 포함)
        if from_addr == GMAIL_FORWARDING_SENDER:
            log["gmailForwardingSubject"] = subject
        print(json.dumps(log, ensure_ascii=False))

        record = {"sender": from_addr, "senderName": sender_name, "subject": subject,
                  "level": level, "reason": result.reason, "score": result.score,
                  "auth": auth_by, "receivedAt": received_at}
        try:
            store.save(message_key, record,
                       store.DONE if level == IGNORE else store.NOTIFY_PENDING)
        except Exception as exc:
            print(json.dumps({"level": "ERROR", "msg": "store error", "step": "save",
                              "error": type(exc).__name__, "messageKey": message_key}))
            return _response(500, {"result": "retry later"})
        if level == IGNORE:                       # 광고 등: 기록만 하고 알리지 않는다
            return _response(200, {"result": "ok", "importance": level,
                                   "requestId": context.aws_request_id})
        notice = _notice(message_key, sender_name, level, received_at)

    # 8) Firebase 알림 상태 갱신. 실패하면 500 → Mailgun 재전송 때 알림만 다시 시도한다
    if not firebase_client.enabled():
        print(json.dumps({"level": "WARN", "msg": "firebase disabled",
                          "messageKey": message_key}))
        _finish(message_key)
    elif firebase_client.put("devices/{}/latest".format(DEVICE_ID), notice):
        _finish(message_key)
    else:
        return _response(500, {"result": "notify failed"})
    return _response(200, {"result": "ok", "importance": level,
                           "requestId": context.aws_request_id})
