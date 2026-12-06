# 메일 알리미(Mail Flag) 프로젝트 설계 문서

> 창의공학기초설계 팀 프로젝트 — Claude 프로젝트 컨텍스트 참조용
> 최종 수정: 2026-12-06 — 2단계(중요도 4등급·Gemini AI 판정)와 3단계(DynamoDB·Firebase 저장 구조, 대시보드 API) 결과 반영
> 이전: 핵심 요구사항(신속 알림·본문 분석) 명시, 메일 게이트웨이 Mailgun + mail-notifier.me 확정, API Gateway HTTP API 채택

---

## 0. 문서 사용 안내

이 문서는 프로젝트의 최종 확정 설계를 담고 있습니다. 이후 대화에서 코드 작성, 회로 설계, 세부 구현 논의 시 이 문서의 내용을 기준으로 진행해주세요. 설계가 변경되면 이 문서를 업데이트해서 다시 첨부해주시면 됩니다.

---

## 1. 과제명

**메일 알리미(Mail Flag) — 이메일 수신을 아날로그 신호로 알려주는 스마트 알림 시스템**
(부제: 서버리스 아키텍처 기반 중요도 차등 이메일 IoT 노티파이어)

- **과목명**: 창의공학기초설계
- **팀명**: 매일매일
- **팀원**: 박강현, 김동현, 김용준 (역할 분담은 기입 필요)
- **지도교수**: (기입 필요)

---

## 2. 과제 개요

### 2.1 문제 정의
이메일은 실시간성이 낮은 통신 수단으로 인식되어, 수신자가 능동적으로 메일함을 열어보지 않는 한 중요한 메일이 도착해도 즉시 인지하기 어렵다. 특히 회의 중이거나 휴대폰을 소지하지 않은 실습·연구 환경에서는 이 문제가 더욱 두드러진다.

### 2.2 해결 방안
지정된 이메일 계정에 새 메일이 수신되면 이를 감지하여 **물리적(아날로그) 신호로 시각화**하는 IoT 디바이스를 개발한다. 단순 알림을 넘어 **발신자·키워드 기반 중요도 분류**를 통해 알림 강도를 차등화함으로써, 메일함을 열지 않고도 "지금 확인해야 할 메일인지"를 하드웨어 신호만으로 직관적으로 파악할 수 있도록 한다.

### 2.3 설계 특징 (창의성/차별점)
- 기존 "메일박스 플래그"류 메이커 프로젝트와 달리, **중요도별 차등 알림 패턴**(서보모터 깃발 동작 + 부저 + OLED 표시)을 설계에 반영
- 이메일 계정의 인증 정보를 시스템이 직접 저장하지 않는 **보안 중심 아키텍처**(메일 전달 + 웹훅 방식) 채택
- 서버 상시 운영 없이 이벤트 기반으로 동작하는 **서버리스(AWS Lambda) 구조**로 운영 효율성 확보
- 모바일 앱 없이도 **하드웨어(OLED + 물리적 알림) + 로컬 웹 대시보드**만으로 완결되는 경량 구조

### 2.4 핵심 요구사항
- **신속한 알림**: 메일 도착 후 수 초 안에 처리를 시작하는 이벤트 기반 수신 (주기적 확인 방식 배제)
- **본문 기반 분석**: 발신자·제목뿐 아니라 메일 본문을 분석해 중요도 판별. 본문은 분석에만 쓰고 로그·DB에 저장하지 않음
- **대상 메일**: 외부 자동 전달을 지원하는 메일 계정 (시연은 프로젝트용 Gmail 기준)

---

## 3. 시스템 아키텍처

```
[사용자 메일함(Gmail 등)]
   → 전달 규칙 설정 (1회)
   → Mailgun Routes (메일 수신 게이트웨이 — inbound@mg.mail-notifier.me)
   → API Gateway HTTP API  POST /inbound (URL 비밀키 + Mailgun 서명 검증)
   → AWS Lambda (Python) — 파싱, 중복 확인, 중요도 판별(규칙 + Gemini AI)
        ├─ DynamoDB Alerts (알림 이력) · Rules (VIP 목록)
        └─ Firebase Realtime DB  devices/flag01/latest (현재 알림 상태)
              └─ ESP32 (폴링 3~5초: 서보/부저/OLED 알림, ack 기록)
   로컬 웹 대시보드 → API Gateway  /dashboard/* (토큰 헤더)
        → 대시보드 Lambda → DynamoDB (이력 조회, VIP 추가·삭제)
```

**설계 원칙**:
- 공개 인터넷 접근이 필요한 부분(웹훅 수신)은 Lambda+API Gateway로 처리
- 로컬 구동으로 충분한 부분(대시보드)은 별도 클라이언트로 완전 분리
- 이메일 계정 비밀번호/OAuth 토큰을 시스템이 저장하지 않도록 전달(Forwarding) 방식 채택

### 3.1 데이터 저장 구조 (3단계 확정, 2026-12-06)

메일 본문과 원래 Message-Id는 어디에도 저장하지 않는다. 메일 키(`messageId`)는 Message-Id의 SHA-256 앞 16자다.

**DynamoDB Alerts** (파티션 키 `messageId`, 온디맨드, TTL `expiresAt` 90일)

| 속성 | 내용 |
|---|---|
| `status` | `processing` → `notify_pending` → `done`. 재전송 판단에 사용 |
| `level`, `reason`, `score` | 판별 결과 (`urgent`·`important`·`normal`·`ignore`) |
| `sender`, `senderName` | From 주소, 표시 이름(8자) |
| `subject` | 제목 앞 50자 (오탐·미탐 점검용) |
| `auth` | 발신자 인증 근거 (`dmarc`·`dkim`·`spf`·`fail`) |
| `receivedAt`, `startedAt`, `expiresAt` | 수신 시각(UTC), 처리 시작 시각, 자동 삭제 시각 |

**DynamoDB Rules** (파티션 키 `ruleType`, 정렬 키 `value`): `vip_sender`(메일 주소), `vip_domain`(도메인)만 둔다. 키워드·제외 표현·점수는 코드(`classifier.py`)에 두고 PR로 바꾼다. 웹훅 Lambda는 60초 캐시로 읽는다.

**Firebase Realtime Database** (싱가포르 asia-southeast1)

| 경로 | 내용 | 쓰는 쪽 | 읽는 쪽 |
|---|---|---|---|
| `devices/flag01/latest` | `messageId`, `sender`, `importance`, `displayText`, `receivedAt` | Lambda 전용 계정 | ESP32 계정 |
| `devices/flag01/ack` | `messageId`, `ackedAt` | ESP32 계정 | Lambda 전용 계정 |
| `devices/flag01/status` | 배터리 등 기기 상태 (4단계에서 정의) | ESP32 계정 | Lambda 전용 계정 |

로그인하지 않은 요청은 모두 거부한다. 규칙 원본은 `firebase/database.rules.json`이다.

**처리 순서**: 조건부 쓰기로 중복 확인 → 판별 → Alerts 저장 → (`ignore`가 아니면) Firebase `latest` 갱신. Firebase 쓰기가 실패하면 500을 돌려 Mailgun 재전송 때 알림만 다시 보내고, 30분이 지난 알림은 건너뛴다.

---

## 4. 수행방법 (단계별)

| 단계 | 작업 내용 | 상태 |
|---|---|---|
| 1단계 | 학생 팩 무료 도메인·Mailgun 수신 설정, API Gateway(HTTP API)+Lambda 배포, Mailgun 서명 검증, Gmail 전달 규칙 등록, 웹훅 수신 테스트 및 지연 실측 | 완료 (2026-10-26) |
| 2단계 | Lambda 내 발신자 화이트리스트/키워드 기반 중요도 판별 로직 구현 (+선택: AI API 연동 고도화) | 완료 (2026-12-01, Gemini AI 연동 포함) |
| 3단계 | DynamoDB 이력 저장 구조 설계, Firebase Realtime DB에 알림 상태 push 로직 구현 | 완료 (2026-12-06, 대시보드 조회 API 포함) |
| 4단계 | ESP32 Wi-Fi 연결 + Firebase 폴링(3~5초), 서보모터/OLED/부저 통합, 중요도별 알림 패턴 차등화, 리셋 버튼(ack 처리), 전원 분리 회로 설계 | |
| 5단계 | 로컬 웹 대시보드 개발 — 알림 이력 조회, 통계 시각화, 중요 인물/키워드 설정 UI | 조회 API 완료, 화면 남음 |
| 6단계 | 통합 테스트 — Wi-Fi 재연결, 중복 알림 방지, 오탐/미탐 점검, 보안 처리(환경변수 암호화, Firebase 규칙 최소 권한) | |

---

## 5. 기술 스택

| 영역 | 기술/도구 |
|---|---|
| 이메일 게이트웨이 | Mailgun Free 플랜 (Routes, 서명 검증) + 수신 도메인 mail-notifier.me |
| 클라우드 백엔드 | AWS Lambda(Python 3.14, arm64, 512MB), API Gateway (HTTP API), DynamoDB (온디맨드) — 리전 시드니(ap-southeast-2) |
| 실시간 동기화 | Firebase Realtime Database |
| 하드웨어 | ESP32, 서보모터(SG90), OLED(SSD1306), 피에조 부저, 택트 스위치 |
| 웹 대시보드 | React 또는 Django (로컬 구동) |
| AI 연동 | Google Gemini API (`gemini-3.1-flash-lite`, 무료 등급) — 규칙 점수 1~4점 메일만 판정, 표준 라이브러리 urllib로 호출 |
| 형상관리 | Git/GitHub |
| 개발 환경 | VS Code, Arduino IDE |

---

## 6. 하드웨어 설계 세부사항

### 6.1 부품 리스트

| 부품 | 역할 | 예상 비용 |
|---|---|---|
| ESP32 개발보드 | Wi-Fi 통신 + 전체 제어 | 8,000~12,000원 |
| 서보모터 SG90 | 깃발/바늘 구동 | 3,000~5,000원 |
| OLED SSD1306 (I2C, 0.96") | 발신자/제목 표시 | 4,000~6,000원 |
| 피에조 부저 | 긴급 알림음 | 500~1,000원 |
| 택트 스위치 | 알림 확인(ack) 처리 | 200~500원 |
| 브레드보드/점퍼선/저항 | 회로 구성 | 5,000원 내외 |
| 외부 5V 전원 모듈 | 서보모터 전원 분리 | 3,000~5,000원 |
| 하우징 재료 | 외형 제작(3D프린팅/아크릴/우드) | 10,000~20,000원 |
| **합계** | | **약 35,000~55,000원** |

### 6.2 회로 구성
```
ESP32
 ├─ GPIO 18 (PWM) → 서보모터 신호선 (전원은 외부 5V 별도 공급, GND 공유)
 ├─ GPIO 21(SDA)/22(SCL) → OLED (I2C)
 ├─ GPIO 4 → 부저
 ├─ GPIO (택트 스위치) → 알림 확인(ack) 입력
 └─ Wi-Fi (내장) → Firebase 통신
```

### 6.3 핵심 설계 주의사항
- **전원 분리 필수**: 서보모터는 순간 전류 소모가 커서 ESP32와 전원을 공유하면 리셋/Wi-Fi 끊김 발생 가능 → 반드시 별도 5V 전원 사용, GND만 공유
- **통신 방식**: ESP32는 Firebase를 3~5초 주기로 폴링(Stream 방식보다 안정성 우선)
- **중복 알림 방지**: 마지막 처리한 알림 ID를 ESP32 로컬 변수에 저장해 동일 알림 재동작 방지. 재부팅 직후에는 `devices/flag01/ack`의 `messageId`와 비교해 이미 확인한 알림을 다시 울리지 않음 (서버 쪽 중복은 Lambda가 DynamoDB 조건부 쓰기로 막음)
- **Wi-Fi 재연결 로직**: `WiFi.status() != WL_CONNECTED` 감지 시 자동 재연결 루틴 필수

### 6.4 알림 동작 로직 (중요도별)
중요도는 Lambda·DynamoDB·Firebase·ESP32가 같은 4개 값을 쓴다 (2단계 확정).
```
중요도 "urgent" (즉시 확인):
  - 서보: 0°→90°→0°→90° (반복 2회, 빠르게)
  - 부저: 짧게 3번
  - OLED: 발신자명 깜빡임 표시

중요도 "important" (오늘 안에 확인):
  - 서보: 0°→90° (한 번) — 깃발 유지
  - 부저: 짧게 1번
  - OLED: 발신자명 표시

중요도 "normal" (참고):
  - 서보: 0°→90° (한 번, 천천히) — 깃발 유지
  - OLED: 발신자명 조용히 표시
  - 부저 없음

중요도 "ignore": Firebase에 쓰지 않으므로 기기는 동작하지 않음 (이력만 저장)

리셋 버튼 입력 시:
  - 서보 원위치 복귀, Firebase devices/flag01/ack 에 {messageId, ackedAt} 기록
```

---

## 7. 수행효과

**기술적 성과**
- 클라우드(서버리스) - 하드웨어(임베디드) - 웹을 아우르는 융합형 시스템 설계·구현 역량 확보
- 이벤트 기반 아키텍처(웹훅), 실시간 데이터 동기화(Firebase), 임베디드 하드웨어 제어(ESP32) 통합 경험

**실용적/사회적 가치**
- 스마트폰 확인이 어려운 환경에서도 중요 메일을 물리적으로 즉시 인지 가능
- 중요도 차등 알림으로 알림 피로도 감소

**확장 가능성**
- 추후 Firebase 구독 기반으로 Android/iOS 앱 손쉽게 추가 가능 (현재 범위 제외)
- 메신저·캘린더 알림 등으로 확장 가능한 범용 "물리적 알림 허브" 플랫폼

---

## 8. 수행환경

### 하드웨어
ESP32, 서보모터(SG90), OLED(SSD1306), 피에조 부저, 택트 스위치, 브레드보드/점퍼선, 외부 5V 전원 모듈, 하우징 재료

### 소프트웨어
- Python (Lambda 로직), C++/Arduino IDE (ESP32 펌웨어)
- AWS (Lambda, API Gateway, DynamoDB), Firebase Realtime Database
- Git/GitHub, VS Code

### 외부 서비스
- Mailgun Free 플랜 (이메일 수신 게이트웨이 — Routes, 서명 검증)
- Namecheap mail-notifier.me 도메인 (GitHub Student Developer Pack, 1년 무료, Namecheap 기본 DNS)
- (선택) AI API — 중요도 판별 고도화

---

## 9. 비용 / 기간 요약

| 항목 | 내용 |
|---|---|
| 하드웨어 비용 | 약 35,000~55,000원 (1회성) |
| 클라우드·외부 서비스 비용 | 0원 — Lambda/API Gateway/DynamoDB/Firebase 무료 범위, Gemini API 무료 등급, Mailgun Free 플랜, 수신 도메인 mail-notifier.me는 GitHub 학생 팩 1년 무료(자동 갱신 해제) |
| 총 예상 비용 | 약 3.5~5.5만원 (하드웨어만 발생, 클라우드·외부 서비스 0원) |
| 개발 기간 | 5~6주 (환경설정 1주, 백엔드 구축 1주, 하드웨어 2주, 웹 대시보드 1주, 통합테스트 1주) |
| 난이도 | 중간 — 개별 기술 요소는 쉬우나 클라우드/하드웨어/웹 통합 관리가 핵심 난제 |

---

## 10. 검토된 대안 (설계 결정 배경 기록용)

| 검토 항목 | 검토한 대안 | 최종 선택 및 사유 |
|---|---|---|
| 메일 감지 방식 | IMAP 폴링 / Gmail API+Pub/Sub / **전달+웹훅** / Apps Script / IFTTT / 라즈베리파이 통합형 | 전달+웹훅 방식 채택 — 계정 비밀번호 미저장(보안), 수 초 내 실시간 수신, 본문 포함 수신. 단 외부 자동 전달을 지원하는 메일(Gmail 등)로 대상 한정 (네이버 등 자동 전달 미지원 서비스는 범위 외) |
| 백엔드 실행 환경 | Django+EC2(상시서버) / **API Gateway+Lambda(서버리스)** | 서버리스 채택 — 저빈도 이벤트에 적합, 인프라 관리 부담 최소화, 웹 대시보드 로컬 구동 조건과 자연스럽게 분리됨 |
| 클라이언트 | Android 앱 포함 / **웹 대시보드만(로컬 구동)** | Android 앱 제외 — 프로젝트 범위 축소 결정에 따름, 추후 확장 가능하도록 구조는 유지 |
| API Gateway 유형 | **HTTP API** / REST API / Lambda Function URL | HTTP API 채택 — 비용 저렴, 설정 단순, 스테이지 스로틀링 지원 |
| 메일 게이트웨이 | **Mailgun** / SendGrid / Gmail Apps Script(도메인 불필요) | Mailgun 채택 — 메일 도착 즉시 전달(Apps Script는 최소 1분 주기 확인), 인용문·서명을 제거한 본문(stripped-text) 제공으로 본문 분석에 유리, Free 플랜. 수신 도메인 mail-notifier.me는 GitHub 학생 팩으로 1년 무료 |
| 중요도 등급 | high/normal 2단계 / **urgent·important·normal·ignore 4단계** | 4단계 채택(2단계) — "오늘 안에 확인"할 메일을 따로 두어 알림 피로도 감소. 규칙 점수 5점 이상 urgent, 0점 normal, 1~4점은 AI 판정(실패 시 important) |
| AI 판정 | 모든 메일 AI / **애매한 구간(1~4점)만 AI** | 1~4점만 호출 — 무료 등급 호출 수와 지연을 줄임. 외부로 보내기 전 이메일·전화번호 가림. Lambda 메모리 128MB에서 호출 시간 초과가 나 512MB로 운영 |
| Firebase 쓰기 인증 | 서비스 계정 키(firebase-admin) / **Lambda 전용 이메일·비밀번호 계정 + REST API** | 전용 계정 채택(3단계) — 서비스 계정 키는 보안 규칙을 무시하는 관리자 권한이라 새면 DB 전체가 열림. 전용 계정은 규칙으로 latest 쓰기만 허용. 라이브러리·계층 없이 urllib로 배포 |
| 중복 메일 처리 | 먼저 읽고 없으면 쓰기 / **DynamoDB 조건부 쓰기 + status** | 조건부 쓰기 채택(3단계) — 동시에 두 요청이 와도 하나만 처리. status로 Firebase 실패 메일은 재전송 때 알림만 다시 보냄 |
| 이력 저장 범위 | acked·제목 전체 저장 / **acked 제외, 제목 50자, TTL 90일** | 확인 여부는 현재 상태라 Firebase ack에만 둠(ESP32는 AWS 키가 없음). 제목은 오탐 점검에 필요한 만큼만 보관 |
| 규칙 저장 위치 | 코드·환경변수 / **VIP만 DynamoDB Rules, 키워드는 코드** | 실제 메일 주소는 Git에 두지 않고 대시보드에서 바꿀 수 있게 함. 키워드·점수는 PR과 테스트를 거쳐 바꾸는 편이 안전. 규칙별 가중치(weight)는 판별 근거 설명이 어려워 제외 |
| 대시보드 API | 웹훅 함수에 경로 추가 / **같은 HTTP API, 별도 Lambda + 토큰 헤더** | 별도 함수 채택 — 웹훅 함수는 Rules 읽기만, 대시보드 함수만 Rules 쓰기. 한쪽 오류가 메일 수신을 막지 않음. 팀원별 토큰을 따로 두어 개별 폐기 가능 |

---

## 11. 다음 논의 필요 사항 (오픈 이슈)

- [ ] 팀원 역할 분담 확정 (팀명·팀원은 1장에 기입)
- [x] Mailgun 선택 — Free 플랜, 수신 주소 inbound@mg.mail-notifier.me (10장 참조)
- [x] AI API 확정 — Google Gemini `gemini-3.1-flash-lite`, 1~4점 메일만 판정 (10장 참조)
- [ ] 하우징 제작 방식(3D프린팅 vs 아크릴/우드 목업) 결정
- [ ] 웹 대시보드 프레임워크(React vs Django) 최종 결정 — 조회 API는 완료, CORS 허용 오리진은 localhost:5173
- [ ] `displayText` 필드 유지 여부 — 지금은 빈 문자열을 보냄. 쓰지 않으면 Lambda·ESP32에서 함께 제거
- [ ] 제목 보관 기준 — 앞 50자를 90일 보관하는 현재 설정을 유지할지
- [ ] VIP 단독 메일을 urgent로 둘지 — 2단계 시험 1번(VIP 발신자만으로 5점, urgent) 참고
- [ ] AI 과대 판정 대응 — 시한 없는 메일을 urgent로 판정한 2단계 시험 3번. 반복되면 프롬프트 수정
- [ ] Lambda 실행 역할 범위 — 현재 PowerUserRole(넓은 권한). 테이블별 최소 권한으로 줄일 수 있는지 확인, 어렵다면 보고서 한계에 기록
