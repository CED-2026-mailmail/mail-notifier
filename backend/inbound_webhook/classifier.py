"""
메일 알리미 - 중요도 판별 모듈 (2단계)
파일 : backend/inbound_webhook/classifier.py
입력 : Mail (From 주소, 제목, 본문, 헤더, 스팸 점수, 발신자 인증 결과)
출력 : Result (level, reason, score)

level 값은 Lambda, DynamoDB, Firebase, ESP32가 똑같이 쓰는 값이다.
  urgent    : 즉시 확인 (깃발 + 부저)
  important : 오늘 안에 확인 (깃발 + 짧은 부저)
  normal    : 참고 (깃발만)
  ignore    : 알림 없음 (기록만)
"""
import re
from dataclasses import dataclass, field

URGENT, IMPORTANT, NORMAL, IGNORE = "urgent", "important", "normal", "ignore"
NOTIFY_LEVELS = (URGENT, IMPORTANT, NORMAL)   # AI가 고를 수 있는 값

SCORE_VIP_SENDER = 5
SCORE_VIP_DOMAIN = 3
SCORE_SUBJECT_KEYWORD = 3
SCORE_BODY_KEYWORD = 1
URGENT_THRESHOLD = 5

# 기본 규칙. VIP 목록은 예시값이고, 실제 주소는 Lambda 환경변수(VIP_SENDERS,
# VIP_DOMAINS)로 넣는다. 3단계에서 DynamoDB Rules 테이블로 옮긴다.
CONFIG = {
    "vip_senders": {"prof@univ.ac.kr"},
    "vip_domains": {"univ.ac.kr"},
    "keywords": ["긴급", "마감", "필수", "회신", "urgent", "deadline"],
    # 키워드를 포함하지만 오히려 중요하지 않다는 표현: 점수 계산 전에 지운다
    "negative_phrases": ["회신 불필요", "회신불필요", "회신하지 마", "no reply needed"],
    "spam_threshold": 5.0,
    "body_keyword_cap": 2,     # 본문 키워드 점수 상한
}

BLOCK_SENDER = re.compile(
    r"^(no-?reply|newsletter|marketing|promo|notification)[^@]*@", re.I)


@dataclass
class Mail:
    sender: str                    # From 헤더의 주소 (Mailgun의 sender 필드가 아님)
    subject: str = ""
    body: str = ""
    headers: dict = field(default_factory=dict)   # 헤더 이름은 소문자
    spam_score: float = 0.0
    auth_ok: bool = False          # 발신자 인증 통과 여부. 확인 못 하면 False


@dataclass
class Result:
    level: str
    reason: list
    score: int = 0


def _domain_of(address):
    return address.rsplit("@", 1)[-1].lower() if "@" in address else ""


def _domain_matches(domain, vip_domains):
    """univ.ac.kr이 VIP면 cs.univ.ac.kr도 VIP로 본다"""
    return any(domain == d or domain.endswith("." + d) for d in vip_domains)


def is_vip(m, cfg):
    if not m.auth_ok:
        return False
    sender = m.sender.lower()
    return (sender in cfg["vip_senders"]
            or _domain_matches(_domain_of(sender), cfg["vip_domains"]))


def is_blocked(m, cfg):
    subject = m.subject.strip()
    if subject.startswith(("(광고)", "[광고]")):
        return "광고 표기"
    if "list-unsubscribe" in m.headers:
        return "수신거부 헤더"
    if str(m.headers.get("precedence", "")).lower() in ("bulk", "list", "junk"):
        return "대량 발송 표시"
    if BLOCK_SENDER.match(m.sender):
        return "자동발신 주소"
    if m.spam_score >= cfg["spam_threshold"]:
        return "스팸 점수 초과"
    return None


def _clean(text, cfg):
    text = text.lower()
    for phrase in cfg["negative_phrases"]:
        text = text.replace(phrase.lower(), " ")
    return text


def score_mail(m, cfg):
    score, why = 0, []
    sender = m.sender.lower()
    if m.auth_ok and sender in cfg["vip_senders"]:
        score += SCORE_VIP_SENDER
        why.append("VIP 발신자")
    elif m.auth_ok and _domain_matches(_domain_of(sender), cfg["vip_domains"]):
        score += SCORE_VIP_DOMAIN
        why.append("VIP 도메인")

    subject, body = _clean(m.subject, cfg), _clean(m.body, cfg)
    body_points = 0
    for kw in cfg["keywords"]:
        kw = kw.lower()
        if kw in subject:
            score += SCORE_SUBJECT_KEYWORD
            why.append("제목:" + kw)
        elif kw in body and body_points < cfg["body_keyword_cap"]:
            body_points += SCORE_BODY_KEYWORD
            score += SCORE_BODY_KEYWORD
            why.append("본문:" + kw)
    return score, why


def classify(m, cfg=CONFIG, ask_ai=None):
    """ask_ai(m)는 'urgent'/'important'/'normal' 중 하나 또는 None을 돌려주는 함수"""
    if not is_vip(m, cfg):
        blocked = is_blocked(m, cfg)
        if blocked:
            return Result(IGNORE, [blocked], 0)

    score, why = score_mail(m, cfg)
    if score >= URGENT_THRESHOLD:
        return Result(URGENT, why, score)
    if score == 0:
        return Result(NORMAL, ["해당 규칙 없음"], 0)

    # 1~4점: 규칙만으로는 애매한 구간. AI에 묻고, 묻지 못하면 important
    if ask_ai is None:
        return Result(IMPORTANT, why + ["AI 미사용, 규칙 기본값"], score)
    try:
        level = ask_ai(m)
    except Exception:
        level = None
    if level in NOTIFY_LEVELS:
        return Result(level, why + ["AI 판정"], score)
    return Result(IMPORTANT, why + ["AI 실패, 규칙 기본값"], score)
