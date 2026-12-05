"""
메일 알리미 - Firebase Realtime Database 쓰기 (3단계)
파일 : backend/inbound_webhook/firebase_client.py
Lambda 전용 Firebase 인증 계정(이메일/비밀번호)으로 로그인해 받은 ID 토큰으로 REST API를 쓴다.
서비스 계정 키를 쓰지 않으므로 보안 규칙이 이 계정에도 그대로 적용된다.
표준 라이브러리(urllib)만 써서 Lambda 계층(Layer) 없이 배포한다.
"""
import json
import os
import time
import urllib.error
import urllib.parse
import urllib.request

FIREBASE_API_KEY = os.environ.get("FIREBASE_API_KEY", "")     # 프로젝트 설정의 웹 API 키
FIREBASE_DB_URL = os.environ.get("FIREBASE_DB_URL", "").rstrip("/")
FIREBASE_EMAIL = os.environ.get("FIREBASE_EMAIL", "")
FIREBASE_PASSWORD = os.environ.get("FIREBASE_PASSWORD", "")
TIMEOUT_SEC = float(os.environ.get("FIREBASE_TIMEOUT_SEC", "4"))
SIGN_IN_URL = ("https://identitytoolkit.googleapis.com/v1/"
               "accounts:signInWithPassword?key={key}")
TOKEN_MARGIN_SEC = 300   # 만료 5분 전부터는 새로 로그인

_token = {"value": "", "expires": 0.0}


def enabled():
    return all((FIREBASE_API_KEY, FIREBASE_DB_URL, FIREBASE_EMAIL, FIREBASE_PASSWORD))


def _send(url, body, method):
    data = json.dumps(body, ensure_ascii=False).encode("utf-8")
    request = urllib.request.Request(url, data=data, method=method,
                                     headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(request, timeout=TIMEOUT_SEC) as response:
        return json.loads(response.read().decode("utf-8") or "null")


def _id_token(now=None):
    """ID 토큰은 1시간 유효. Lambda 실행 환경이 재사용되는 동안 전역 변수에 보관한다"""
    now = time.time() if now is None else now
    if _token["value"] and now < _token["expires"]:
        return _token["value"]
    data = _send(SIGN_IN_URL.format(key=FIREBASE_API_KEY),
                 {"email": FIREBASE_EMAIL, "password": FIREBASE_PASSWORD,
                  "returnSecureToken": True}, "POST")
    _token["value"] = data["idToken"]
    _token["expires"] = now + int(data.get("expiresIn", "3600")) - TOKEN_MARGIN_SEC
    return _token["value"]


def put(path, value):
    """path 예: devices/flag01/latest. 성공하면 True.
    URL에 토큰이 들어가므로 URL과 응답 본문은 로그에 남기지 않는다"""
    for attempt in (1, 2):
        try:
            url = "{}/{}.json?auth={}".format(
                FIREBASE_DB_URL, path, urllib.parse.quote(_id_token(), safe=""))
            _send(url, value, "PUT")
            return True
        except urllib.error.HTTPError as exc:
            if exc.code == 401 and attempt == 1:     # 토큰 만료 등: 다시 로그인해 한 번 더
                _token["value"] = ""
                continue
            error, status = "HTTPError", exc.code
        except Exception as exc:                     # 시간 초과, 로그인 실패, 네트워크 오류
            error, status = type(exc).__name__, getattr(exc, "code", None)
        print(json.dumps({"level": "WARN", "msg": "firebase error",
                          "error": error, "status": status, "path": path}))
        return False
    return False
