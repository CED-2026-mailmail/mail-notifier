# 클라우드 리소스 현황

## 현재 리소스
| 서비스 | 리소스 | 주요 설정 | 비고 |
| --- | --- | --- | --- |
| Namecheap | mail-notifier.me | 만료일 2027-10-08, 자동 갱신 꺼짐, WHOIS 보호 | 소유자: 박강현, GitHub 학생 팩 |
| Namecheap DNS | mg 서브도메인 | TXT(SPF), TXT(DKIM), MX mxa/mxb.mailgun.org 우선순위 10 | |
| Mailgun | mg.mail-notifier.me (US) | Free 플랜, Route: inbound@ → Forward(웹훅) + Stop, Store 없음 | |
| AWS 계정 | 새 환경(프로젝트 방식) | 리전 ap-southeast-2(시드니) 고정, 무료 플랜 | 팀원은 AWS Settings → Team 초대 |
| Lambda | mail-notifier-inbound-webhook | Python 3.14, arm64, 512MB, timeout 10s | 환경변수 WEBHOOK_SECRET, MAILGUN_SIGNING_KEY, VIP_SENDERS, VIP_DOMAINS, REQUIRE_SENDER_AUTH, AI_ENABLED, GEMINI_API_KEY, AI_TIMEOUT_SEC (값 비공개) |
| API Gateway | mail-notifier-api (HTTP API) | POST /inbound, $default 자동 배포, rate 5 / burst 10 | API ID: w8ipkuz1zi|
| CloudWatch | Lambda·API Gateway 로그 그룹 | 보존 2주 | |
| Gmail | 프로젝트용 계정 | inbound@mg.mail-notifier.me로 전달, 사본 보관 | 시험 팀원 주소에 "스팸으로 보내지 않음" 필터 |

## 변경 이력 (최신순)
| 날짜 | 변경자 | 대상 | 변경 내용 | 이슈/PR |
| --- | --- | --- | --- | --- |
| 2026-12-01 | 박강현 | 프로젝트 Gmail | 시험 팀원 주소에 "스팸으로 보내지 않음" 필터 추가 (스팸 분류된 메일은 전달되지 않아 시험 메일이 누락됨, 주소 비공개) | #15 |
| 2026-12-01 | 박강현 | Lambda mail-notifier-inbound-webhook | 메모리 128MB → 512MB (128MB에서 Gemini 호출이 8초 넘게 걸려 TimeoutError), 환경변수 AI_TIMEOUT_SEC 변경 (값 5) | #15 |
| 2026-12-01 | 박강현 | Lambda mail-notifier-inbound-webhook | AI 판정 연결 배포(ai_client.py 추가, lambda_function.py 수정), 환경변수 AI_ENABLED, GEMINI_API_KEY 추가 (값 비공개) | #13 |
| 2026-11-20 | 박강현 | Lambda mail-notifier-inbound-webhook | 2단계 코드 배포(classifier.py 추가, lambda_function.py 교체), 환경변수 VIP_SENDERS, VIP_DOMAINS, REQUIRE_SENDER_AUTH 추가 (값 비공개) | #11 |
| 2026-10-26 | 박강현 | 1단계 전체 | 도메인·Mailgun·Lambda·API Gateway·Gmail 전달 최초 구성 | #3 |