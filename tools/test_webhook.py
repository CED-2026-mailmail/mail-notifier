import hashlib
import hmac
import os
import secrets
import sys
import time

import requests

URL = os.environ.get("MAIL_NOTIFIER_URL", "")
KEY = os.environ.get("MAIL_NOTIFIER_KEY", "")
MG_KEY = os.environ.get("MAIL_NOTIFIER_MG_KEY", "")


def call(name, expected, **kwargs):
    """POST 요청 후 상태 코드가 expected와 같은지 검사"""
    try:
        resp = requests.post(URL, timeout=15, **kwargs)
    except requests.RequestException as exc:
        print(f"[FAIL] {name}: 요청 실패 - {exc}")
        return False
    ok = resp.status_code == expected
    print(f"[{'PASS' if ok else 'FAIL'}] {name}: 기대 {expected}, "
          f"실제 {resp.status_code}, 응답 {resp.text}")
    return ok


def signed(fields, timestamp=None, signing_key=None):
    """Mailgun과 같은 방식으로 timestamp·token·signature를 붙인 사본을 반환"""
    ts = str(int(time.time()) if timestamp is None else timestamp)
    token = secrets.token_hex(25)                      # Mailgun과 같은 50자 토큰
    key = (signing_key or MG_KEY).encode("utf-8")
    sig = hmac.new(key, (ts + token).encode("utf-8"), hashlib.sha256).hexdigest()
    return {**fields, "timestamp": ts, "token": token, "signature": sig}


def main():
    if not URL or not KEY or not MG_KEY:
        sys.exit("MAIL_NOTIFIER_URL, MAIL_NOTIFIER_KEY, MAIL_NOTIFIER_MG_KEY 환경변수를 먼저 설정하세요.")

    q = {"key": KEY}
    mail = {"from": "Professor Kim <prof@example.ac.kr>",
            "sender": "prof@example.ac.kr",
            "subject": "서명 테스트",
            "body-plain": "안녕하세요. 내일 회의 자료를 확인 부탁드립니다.",
            "stripped-text": "안녕하세요. 내일 회의 자료를 확인 부탁드립니다."}
    attach = {"attachment-1": ("memo.txt", "첨부 테스트".encode("utf-8"), "text/plain")}
    old = int(time.time()) - 3600   # 1시간 전 timestamp

    results = [
        call("키 없음", 403, data=signed(mail)),
        call("잘못된 키", 403, params={"key": "wrong-key"}, data=signed(mail)),
        call("서명 없음", 403, params=q, data=mail),
        call("잘못된 서명 키", 403, params=q, data=signed(mail, signing_key="wrong-key")),
        call("오래된 timestamp", 403, params=q, data=signed(mail, timestamp=old)),
        call("정상 form-urlencoded", 200, params=q, data=signed(mail)),
        call("정상 multipart + 첨부", 200, params=q, data=signed(mail), files=attach),
    ]
    passed = sum(results)
    print(f"\n결과: {passed}/{len(results)} 통과")
    sys.exit(0 if passed == len(results) else 1)


if __name__ == "__main__":
    main()