# 클라우드 리소스 현황

## 현재 리소스
| 서비스 | 리소스 | 주요 설정 | 비고 |
| --- | --- | --- | --- |
| Namecheap | mail-notifier.me | 만료일 2027-10-08, 자동 갱신 꺼짐, WHOIS 보호 | 소유자: 박강현, GitHub 학생 팩 |
| Namecheap DNS | mg 서브도메인 | TXT(SPF), TXT(DKIM), MX mxa/mxb.mailgun.org 우선순위 10 | |
| Mailgun | mg.mail-notifier.me (US) | Free 플랜, Route: inbound@ → Forward(웹훅) + Stop, Store 없음 | |
| AWS 계정 | 새 환경(프로젝트 방식) | 리전 ap-southeast-2(시드니) 고정, 무료 플랜 | 팀원은 AWS Settings → Team 초대 |
| Lambda | mail-notifier-inbound-webhook | Python 3.14, arm64, 512MB, timeout 15s, 실행 역할 PowerUserRole(PowerUserAccess) | 환경변수 WEBHOOK_SECRET, MAILGUN_SIGNING_KEY, REQUIRE_SENDER_AUTH, AI_ENABLED, GEMINI_API_KEY, AI_TIMEOUT_SEC (값 비공개). FIREBASE_API_KEY, FIREBASE_DB_URL, FIREBASE_EMAIL, FIREBASE_PASSWORD (값 비공개) |
| Lambda | mail-notifier-dashboard-api | Python 3.14, arm64, 512MB, timeout 15s, 실행 역할 PowerUserRole(PowerUserAccess) | 환경변수 DASHBOARD_TOKENS (값 비공개, 쉼표로 여러 개). 코드: backend/dashboard_api |
| API Gateway | mail-notifier-api (HTTP API) | POST /inbound, GET /dashboard/alerts, GET·POST·DELETE /dashboard/rules, $default 자동 배포, rate 5 / burst 10. CORS: 허용 오리진 http://localhost:5173, 헤더 content-type·x-dashboard-token, 메서드 GET·POST·DELETE·OPTIONS | API ID: w8ipkuz1zi. /dashboard/* 는 mail-notifier-dashboard-api 연결 |
| DynamoDB | Alerts, Rules | ap-southeast-2, 온디맨드. Alerts: 파티션 키 messageId, TTL expiresAt(90일). Rules: 파티션 키 ruleType, 정렬 키 value | 본문은 저장하지 않음 |
| CloudWatch | Lambda·API Gateway 로그 그룹 | 보존 2주 | |
| Gmail | 프로젝트용 계정 | inbound@mg.mail-notifier.me로 전달, 사본 보관 | 시험 팀원 주소에 "스팸으로 보내지 않음" 필터 |

## 변경 이력 (최신순)
| 날짜 | 변경자 | 대상 | 변경 내용 | 이슈/PR |
| --- | --- | --- | --- | --- |
| 2026-12-06 | 박강현 | Lambda (웹훅) | 환경변수 VIP_SENDERS, VIP_DOMAINS 삭제 (Rules 테이블 이관 완료, 시험 9로 확인) | #27 |
| 2026-12-05 | 김용준 | Firebase 프로젝트 ced-2026-mailmail (mail-notifier) | Realtime Database 생성(싱가포르 asia-southeast1), Authentication 이메일/비밀번호 사용, 웹 앱 mail-notifier-backend 등록, 계정 2개 생성(Lambda 쓰기용 lambda-writer, ESP32 읽기용 flag01), 규칙 게시(firebase/database.rules.json, UID 기준). Lambda에 FIREBASE_* 환경변수 4개 추가(값 비공개). 가짜 이벤트 시험으로 devices/flag01/latest 쓰기 확인 | #26 |
| 2026-12-05 | 김용준 | Lambda mail-notifier-inbound-webhook | 이슈 B·C 코드 배포(rules.py, firebase_client.py 추가, lambda_function.py 교체). VIP는 Rules 테이블에서 읽음. Firebase 환경변수는 아직 없어 알림 쓰기는 건너뜀 | #23, #26 |
| 2026-12-05 | 김용준 | DynamoDB Rules | 기존 환경변수 VIP 값을 Rules 테이블로 옮김 (vip_sender 1건, vip_domain 1건, 값 비공개) | #23 |
| 2026-12-05 | 김용준 | Lambda mail-notifier-dashboard-api | 새로 생성(Python 3.14, arm64, 512MB, timeout 15s, PowerUserRole), 환경변수 DASHBOARD_TOKENS 추가 (값 비공개). 기본 제한 시간 3초에서는 처음 호출이 500으로 실패해 15초로 늘림 | #24 |
| 2026-12-05 | 김용준 | API Gateway mail-notifier-api | 경로 4개(GET /dashboard/alerts, GET·POST·DELETE /dashboard/rules)를 mail-notifier-dashboard-api에 연결, CORS 설정(허용 오리진 http://localhost:5173) | #24 |
| 2026-12-01 | 김용준 | Lambda mail-notifier-inbound-webhook | 제한 시간 10초 → 15초 (AI 호출 5초 + 저장 호출을 함께 기다릴 여유) | #22 |
| 2026-12-01 | 김용준 | DynamoDB Alerts, Rules | 테이블 생성(온디맨드), Alerts에 TTL expiresAt 설정 | #22 |
| 2026-12-01 | 박강현 | 프로젝트 Gmail | 시험 팀원 주소에 "스팸으로 보내지 않음" 필터 추가 (스팸 분류된 메일은 전달되지 않아 시험 메일이 누락됨, 주소 비공개) | #15 |
| 2026-12-01 | 박강현 | Lambda mail-notifier-inbound-webhook | 메모리 128MB → 512MB (128MB에서 Gemini 호출이 8초 넘게 걸려 TimeoutError), 환경변수 AI_TIMEOUT_SEC 변경 (값 5) | #15 |
| 2026-12-01 | 박강현 | Lambda mail-notifier-inbound-webhook | AI 판정 연결 배포(ai_client.py 추가, lambda_function.py 수정), 환경변수 AI_ENABLED, GEMINI_API_KEY 추가 (값 비공개) | #13 |
| 2026-11-20 | 박강현 | Lambda mail-notifier-inbound-webhook | 2단계 코드 배포(classifier.py 추가, lambda_function.py 교체), 환경변수 VIP_SENDERS, VIP_DOMAINS, REQUIRE_SENDER_AUTH 추가 (값 비공개) | #11 |
| 2026-10-26 | 박강현 | 1단계 전체 | 도메인·Mailgun·Lambda·API Gateway·Gmail 전달 최초 구성 | #3 |