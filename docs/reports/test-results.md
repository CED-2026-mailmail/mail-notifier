# 테스트 결과

| 날짜 | 단계 | 항목 | 결과 | 비고 |
| --- | --- | --- | --- | --- |
| 2026-10-26 | 1단계 | Gmail 수신 → Lambda 기록 지연 (5회) | 평균 약 3.8초 (최소 3.46, 최대 4.32) | Gmail 시각이 초 단위라 각 지연 시간별 최대 -1초 보정 필요 |
| 2026-10-26 | 1단계 | Mailgun 수신 → Lambda 전달 | 1초 이내 | Mailgun Logs 기준 |
| 2026-10-26 | 1단계 | 웹훅 보안 테스트 (tools/test_webhook.py) | 7/7 통과 | 가짜 요청 403, 정상 요청 200 |
| 2026-12-01 | 2단계 | 중요도 판별 실제 메일 시험 (5건, AI 켜짐) | 정상 3건, 검토 필요 1건(3번), 재시험 필요 1건(9번) | 아래 "2단계 판별 시험" 참고 |
| 2026-12-01 | 2단계 | 판별 단위 테스트 (test_classifier, test_lambda_helpers) | 통과 | 실제 메일로 하지 않은 4·5·7·8·10번 대체 |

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
