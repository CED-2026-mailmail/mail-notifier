# 테스트 결과

| 날짜 | 단계 | 항목 | 결과 | 비고 |
| --- | --- | --- | --- | --- |
| 2026-10-26 | 1단계 | Gmail 수신 → Lambda 기록 지연 (5회) | 평균 약 3.8초 (최소 3.46, 최대 4.32) | Gmail 시각이 초 단위라 각 지연 시간별 최대 -1초 보정 필요 |
| 2026-10-26 | 1단계 | Mailgun 수신 → Lambda 전달 | 1초 이내 | Mailgun Logs 기준 |
| 2026-10-26 | 1단계 | 웹훅 보안 테스트 (tools/test_webhook.py) | 7/7 통과 | 가짜 요청 403, 정상 요청 200 |
| 2026-12-01 | 2단계 | 중요도 판별 실제 메일 시험 (5건, AI 켜짐) | 정상 3건, 검토 필요 1건(3번), 재시험 필요 1건(9번) | 아래 "2단계 판별 시험" 참고 |
| 2026-12-01 | 2단계 | 판별 단위 테스트 (test_classifier, test_lambda_helpers) | 통과 | 실제 메일로 하지 않은 4·5·7·8·10번 대체 |
| 2026-12-05 | 3단계 | 단위 테스트 (inbound_webhook 전체) | 57건 통과 | 저장·중복 확인·VIP 규칙·Firebase 쓰기·핸들러 흐름 포함 |
| 2026-12-05 | 3단계 | 단위 테스트 (dashboard_api) | 6건 통과 | 토큰 검사, 규칙 추가·삭제 검증 |
| 2026-12-05 | 3단계 | 대시보드 API 실제 호출 (배포 후) | 정상 | 아래 "3단계 저장·동기화 시험" 참고 |
| 2026-12-06 | 3단계 | 실제 메일 시험 (저장·알림·광고·VIP 4건) | 4건 모두 기대대로 | 재전송 시험·규칙 플레이그라운드는 미실시. 아래 "3단계 저장·동기화 시험" 참고 |

## 2단계 판별 시험 (2026-12-01, AI 켜짐)

모두 프로젝트 Gmail로 보냈다. 시각은 CloudWatch 로그 기준(KST)이다. 메일 주소·제목·messageKey는 적지 않는다.

| # | 시각 | 시험 | 기대 | 결과 | score | reason | auth | 판정 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 1 | 13:09 | VIP 단독 | urgent | urgent | 5 | VIP 발신자 | dmarc | 정상 |
| 2 | 14:34 | VIP + 제목 키워드 | urgent | urgent | 8 | VIP 발신자, 제목:마감 | dmarc | 정상 |
| 3 | 16:29 | 제목 키워드 (AI 판정 대상) | AI 판정 (규칙만이면 important) | urgent | 3 | 제목:마감, AI 판정 | dmarc | 검토 필요: AI가 한 단계 높게 판정 |
| 6 | 16:42 | 광고 표기 | ignore | ignore | 0 | 광고 표기 | dmarc | 정상 |
| 9 | 14:46 | VIP 도메인 (학교 메일, AI 판정 대상) | AI 판정 (규칙만이면 important) | important | 3 | VIP 도메인, AI 미사용, 규칙 기본값 | dmarc | 규칙은 정상, AI 연결 전 결과라 재시험 필요 |

정리

- 오탐(필요 없는 알림) 0건, 미탐(필요한데 낮게 나옴·ignore) 0건, 검토 필요 1건(3번)
- 발신자 인증: 개인 Gmail과 학교 메일 모두 auth = dmarc. Gmail이 남긴 인증 결과가 Mailgun까지 전달됨을 확인했다
- 3번: 본문은 "확인 부탁합니다"뿐이고 "오늘까지" 같은 시한이 없는데 AI가 urgent로 판정했다. AI 프롬프트의 urgent 기준(오늘 안에 확인·조치)보다 높게 본 것이다. 같은 유형이 반복되면 프롬프트를 고치는 이슈를 만든다
- 9번: AI 코드를 연결하기 전(14:46)에 받은 메일이라 AI가 호출되지 않았다. 규칙 점수(VIP 도메인 3점)는 기대와 같다. AI 연결 후 다시 보내 결과를 추가한다

실제 메일 대신 단위 테스트로 확인한 번호

| # | 내용 | 단위 테스트 |
| --- | --- | --- |
| 4 | 제외 표현 (회신 불필요) | test_15_negative_phrase |
| 5 | 본문 키워드 상한 | test_16_body_keyword_cap |
| 7 | 뉴스레터 (List-Unsubscribe 헤더) | test_02_unsubscribe_header |
| 8 | 규칙 없음 | test_09_no_rule |
| 10 | HTML만 있는 메일 | test_html_only_body |

시험 중 발견한 문제와 조치

| 증상 | 원인 | 조치 |
| --- | --- | --- |
| 3·6번이 Mailgun·Lambda에 도착하지 않음 | 프로젝트 Gmail이 스팸으로 분류. Gmail은 스팸을 자동 전달하지 않는다 | 시험 팀원 주소에 "스팸으로 보내지 않음" 필터 추가 후 새로 발송 |
| AI를 설정했는데 reason이 "AI 미사용, 규칙 기본값" | lambda_function.py가 ai_client를 import·호출하지 않음 (저장소에 ai_client.py 없음) | ai_client.py 추가, classify()에 ask_ai 전달 |
| AI 호출이 TimeoutError (Duration 약 8.5초) | Lambda 메모리 128MB에서 CPU가 부족해 Gemini 호출이 시간 초과 | 메모리 512MB로 변경 후 AI 판정 확인 |

한계: Gmail이 스팸으로 판단한 메일은 시스템에 도달하지 않는다. 시연 전에 VIP 발신자 주소에도 같은 필터를 만든다.

## 3단계 저장·동기화 시험 (2026-12-05 ~ 12-06)

메일 주소·제목·messageKey·토큰 값은 적지 않는다.

| # | 시험 | 방법 | 결과 |
| --- | --- | --- | --- |
| 1 | 토큰 없이 대시보드 호출 | GET /dashboard/alerts, 헤더 없음 | 403 |
| 2 | 틀린 토큰으로 호출 | GET /dashboard/rules | 403 |
| 3 | 올바른 토큰으로 이력 조회 | GET /dashboard/alerts | 200, 빈 목록 (아직 저장된 알림 없음) |
| 4 | 올바른 토큰으로 VIP 목록 조회 | GET /dashboard/rules | 200, 기존 VIP 값 2건 (발신자 1, 도메인 1) |
| 5 | VIP 추가 → 삭제 | POST 후 DELETE (시험용 도메인) | 둘 다 200, 목록 건수 2 → 3 → 2로 원상 복구 |

실제 메일 시험 (2026-12-06)

| # | 시험 | 기대 | 결과 |
| --- | --- | --- | --- |
| 6 | 저장 + 알림 ([3단계-01], VIP 아닌 발신자) | Alerts에 status = done, 본문 없음, Firebase devices/flag01/latest 갱신 | 기대대로 |
| 7 | 광고 메일 ([3단계-02]) | Alerts에 level = ignore, status = done, latest 그대로 | 기대대로 |
| 8 | VIP를 Rules 테이블에서 읽음 ([3단계-03]) | urgent, reason = VIP 발신자 | 기대대로 |
| 9 | Lambda 환경변수 VIP_SENDERS·VIP_DOMAINS 삭제 후 ([3단계-04]) | 8번과 같음 | 기대대로 |

실시하지 않은 항목 (시간 부족)

- Firebase 쓰기 실패 후 Mailgun 재전송 처리(notify_pending → done): 실제 메일로는 하지 않았다. 같은 흐름을 test_handler.py의 단위 테스트(Firebase 실패 후 재전송, 30분 초과)가 확인한다
- 같은 메일이 두 번 들어올 때 중복 처리: test_store.py, test_handler.py의 단위 테스트로 대체
- Firebase 보안 규칙 플레이그라운드 4건(Lambda 쓰기 허용, ESP32 쓰기 거부, ESP32 읽기 허용, 비로그인 읽기 거부): 다음 단계에서 ESP32 연결 전에 확인한다
- 브라우저에서의 CORS 확인: 대시보드 화면이 생긴 뒤 허용 오리진(localhost:5173)에서 확인한다

시험 중 발견한 문제와 조치

| 증상 | 원인 | 조치 |
| --- | --- | --- |
| 올바른 토큰으로 호출했는데 500 Internal Server Error | 새 Lambda의 기본 제한 시간 3초·메모리 128MB로는 첫 호출(DynamoDB 연결 포함)이 끝나지 않음 | 제한 시간 15초, 메모리 512MB로 변경 후 200 확인 |
