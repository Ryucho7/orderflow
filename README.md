# OrderFlow

**결제는 승인됐는데 POS가 응답하지 않았다. 주문을 다시 보내도 될까?**

가상의 카페 한 곳에서 이 상황을 재현하는 Java 21 백엔드 프로젝트다. 매장이 주문을 받기 전에 연결이 끊긴 경우와 접수를 마친 후 응답만 유실된 경우를 같은 API로 실험한다. 모든 주문과 승인은 모의 데이터다.

| 시점 | 결제 | 전달 확인 | POS 접수 건수 |
| --- | --- | --- | ---: |
| 모의 승인 직후 | PAID | PENDING | 0 |
| POS 저장 직후 응답 유실 | PAID | PENDING | 1 |
| 같은 주문 ID로 재전송 후 응답 수신 | PAID | ACKED | 1 |

[백엔드 포트폴리오](docs/OrderFlow_백엔드_포트폴리오.html) · [14단계 Maven과 Gradle 비교](docs/주문으로_배우는_백엔드/14_Maven에서_Gradle로_전환.html)

## Gradle로 두 서비스 빌드하기

JDK 21과 실행 중인 Docker가 필요하다. IDE에서 저장소의 `settings.gradle`을 열고 Gradle JVM을 21로 선택한다. Windows PowerShell에서는 다음과 같이 실행한다. macOS와 Linux에서는 `./gradlew`를 쓴다.

```powershell
.\gradlew.bat projects
.\gradlew.bat clean build
# 주문 앱과 집계 앱을 각각 패키징할 때
.\gradlew.bat :bootJar
.\gradlew.bat :ledger:bootJar
```

루트가 주문 앱이고 `:ledger`가 독립 집계 앱이다. 실행 JAR은 `build/libs`와 `ledger/build/libs`에 생성된다. 기존 데모와 확장 실습 명령은 그대로 사용한다. 집계 이미지만 직접 빌드할 때는 루트에서 `docker build -f ledger/Dockerfile .`을 실행한다. 공용 Wrapper를 읽으므로 빌드 컨텍스트가 저장소 루트로 바뀌었다. 앱별 허용 목록으로 소스와 설정을 제한한다.

## 1~14단계 HTML 학습 노트

저장소를 받은 뒤 [학습 시작](docs/주문으로_배우는_백엔드/학습_시작.html)을 브라우저로 연다. 설명과 상황별 예제는 오프라인에서도 작동한다. 단계별로 설명한 파일은 로컬 소스로, 과거 코드 비교와 변경 내역은 비공개 GitHub로 연결된다. 첫 커밋에 포함된 실행 환경과 주문 기능을 1·2단계로 나누어 설명한다.

| 단계 | 확인할 내용 |
| --- | --- |
| [1. Spring Boot 프로젝트 시작](docs/주문으로_배우는_백엔드/01_Spring_Boot_프로젝트_시작.html) | Spring Boot와 Maven의 역할, [Gradle과의 비교](docs/주문으로_배우는_백엔드/01_Spring_Boot_프로젝트_시작.html#build-tools), 실행 환경 |
| [2. 주문 생성과 모의 승인](docs/주문으로_배우는_백엔드/02_주문_생성과_모의_승인.html) | 요청 키, 승인 트랜잭션, POS 응답 유실 |
| [3. 상품별 매출 조회](docs/주문으로_배우는_백엔드/03_상품별_매출_조회.html) | 한국시간 승인일, 상품 필터, 주문 수와 매출액 |
| [4. 상품과 주문에 DDD 적용](docs/주문으로_배우는_백엔드/04_상품과_주문에_DDD_적용.html) | 상품 가격과 주문 당시 금액, 승인 규칙 |
| [5. 여러 상품을 한 번에 주문하기](docs/주문으로_배우는_백엔드/05_여러_상품을_한_번에_주문하기.html) | V1과 V2 호환, 품목별 합계와 중복 주문 방지 |
| [6. 클린 코드와 클린 아키텍처](docs/주문으로_배우는_백엔드/06_클린_코드와_클린_아키텍처.html) | 주문 서비스, 저장소 인터페이스, HTTP 오류 변환 |
| [7. 시큐어 코딩과 Spring Security](docs/주문으로_배우는_백엔드/07_시큐어_코딩과_Spring_Security.html) | 인증·역할·주문 소유권과 감사 로그 |
| [8. JWT 인증](docs/주문으로_배우는_백엔드/08_JWT_인증과_권한_관리.html) | Maven과 Spring Boot의 차이, BCrypt, 로그인과 갱신 키 회전 |
| [9. 멀티테넌트](docs/주문으로_배우는_백엔드/09_SaaS_멀티테넌트_구조.html) | 매장별 주문·승인·캐시와 매출 범위 |
| [10. MSA](docs/주문으로_배우는_백엔드/10_MSA_서비스_분리.html) | 별도 Spring Boot 앱과 DB, 장애 시 503과 정상 0원 구분 |
| [11. Kafka](docs/주문으로_배우는_백엔드/11_Kafka_이벤트_처리.html) | 승인 이벤트 보관, 소비 중단과 복구, 중복 방지 |
| [12. APM](docs/주문으로_배우는_백엔드/12_APM과_서비스_모니터링.html) | OpenTelemetry, Jaeger와 Prometheus |
| [13. 부하 테스트](docs/주문으로_배우는_백엔드/13_부하_테스트와_성능_개선.html) | 24만 건 합성 데이터의 인덱스 적용 전후 비교 |
| [14. Gradle 전환](docs/주문으로_배우는_백엔드/14_Maven에서_Gradle로_전환.html) | Android 모듈과 비교, QueryDSL 생성, 의존성 범위, Docker·CI 및 빌드 실측 |

### 확장 실습 실행

Node.js 22.12 이상과 Docker Compose를 사용한다. 최초 실행 때 이미지 다운로드가 필요하다. 기존 데모와 별도인 `orderflow-lab` 프로젝트에 전용 DB와 키 파일 `.env.lab`을 만든다. 키 파일은 Git에 올리지 않고 볼륨을 다시 사용할 때 보관한다.

```powershell
node scripts/lab.mjs up
node scripts/lab.mjs ps
# 실습 계정과 주문을 추가하고 ledger를 잠시 멈춘 뒤 재기동한다.
node scripts/verify-lab.mjs
# 읽기 요청 하나를 생성하고 두 서비스에 걸친 트레이스와 지표를 확인한다.
node scripts/monitor.mjs
# 실습 DB 볼륨과 키 파일을 유지한 채 확장 서버를 종료한다.
node scripts/lab.mjs down
# 임시 DB에서만 테스트한다. 실행 후 해당 프로젝트와 볼륨을 정리한다.
node scripts/load.mjs
```

확장 API는 127.0.0.1:18108, [Jaeger](http://127.0.0.1:18109)는 18109, [Prometheus](http://127.0.0.1:18110)는 18110을 쓴다. 부하 실습은 18113을 사용한다. 관측 화면에는 인증이 없으므로 외부에 공개하지 않는다. 부하 실험의 [측정값](docs/주문으로_배우는_백엔드/매출조회_측정결과.json)은 단일 PC에서 측정한 조회 사례다.

### 인증과 매장 범위

기본 데모의 기존 키는 `demo`에 귀속된다. 확장 실습에서는 주문 API에 `X-Demo-Key` 또는 `Authorization: Bearer <accessToken>` 중 하나를 보낸다. 계정 패스워드는 12자 이상, UTF-8 기준 최대 72바이트다. 등록 계정 예제는 [실습 스크립트](scripts/verify-lab.mjs)를 참고한다.

| 경로 | 입력과 결과 |
| --- | --- |
| POST /api/v1/auth/register | 운영자 전용. account 안에 tenant, username, password를 넣고 별도로 role을 지정한다. 성공 201, 중복 또는 매장 없음 409 |
| POST /api/v1/auth/login | tenant, username, password로 접근 JWT 10분과 갱신 키를 발급한다. 로그인 세션은 최초 발급 후 7일 |
| POST /api/v1/auth/refresh | refreshToken을 한 번 교환한다. 사용한 키가 다시 들어오면 해당 세션을 폐기하고 401 |
| POST /api/v1/auth/logout | 접근 JWT를 보낸 세션을 폐기한다. 성공 204 |
| GET /api/v2/ledger?date=2026-12-30 | REPORT 권한으로 해당 매장의 한국시간 승인일별 주문 건수와 총액을 조회한다. 집계 서비스에 연결할 수 없으면 503 |

역할은 BUYER, CASHIER, REPORT 중 하나이며 매장은 demo, east, west로 준비했다. 기존 데모 키는 계정 등록 권한도 가진 실습용 운영자 키다. 키가 없는 환경에서는 JWT 발급 기능이 꺼진다. 서명 키가 있는 실습 환경에서 토큰을 회전하며 인증된 매장은 API 파라미터로 변경할 수 없다.

기존 상품별 매출은 주문 DB를 조회한다. 확장 실습의 ledger는 Kafka를 활성화한 뒤 최초 승인된 주문만 별도로 모은다. 집계에는 지연이 있을 수 있고 이전 주문은 소급하지 않는다. 발행 대기 행과 브로커의 소비 지연, 검토 대상과 원본을 대조한다. 결제나 POS 전송을 다시 호출하지 않는다. 단일 Kafka 노드와 모의 승인을 쓰는 환경이며 실서비스 정산 시스템의 가용성과 성능을 보장하지 않는다.

## 기본 데모 직접 실행하기

Docker Compose와 PowerShell 7로 검증했다. 저장소 루트에서 실행한다.

[주문 생성부터 상품별 매출까지 코드 따라가기](docs/주문생성부터_상품별매출까지.md)

[상품과 주문으로 배우는 DDD](docs/상품과_주문으로_배우는_DDD.md)에서 가격이 바뀐 뒤 같은 주문을 재시도했을 때 최초 금액이 보존되는 과정을 확인할 수 있다.

[여러 상품을 한 번에 주문하기](docs/여러_상품을_한_번에_주문하기.md)에서 주문 마스터와 상세의 JPA 관계, 중복 방지, 상품별 매출 계산을 따라갈 수 있다.

[주문 코드로 배우는 클린 아키텍처](docs/주문_코드로_배우는_클린_아키텍처.md)에서 기존 코드와 새 코드를 비교하고 DB 없이 주문 규칙을 검증하는 방법을 익힐 수 있다.

[주문으로 배우는 Spring Security](docs/주문으로_배우는_스프링_시큐리티.md)에서 기존 공유 키 방식과 현재의 인증, 역할, 주문 소유자 검사를 비교한다.

```powershell
./scripts/demo.ps1 -Start
```

처음 실행하면 로컬용 임의 키를 `.env`에 생성하고, PostgreSQL · Redis · API · Nginx를 기동한다. Nginx는 `127.0.0.1:18081`에서만 요청을 받는다. 다른 포트가 필요하면 실행 전에 `$env:ORDERFLOW_PORT = '18082'`를 설정한다.

기본 실험은 커피 두 잔을 주문하고 7,000원을 모의 승인한다. `attempts=1`에서 POS 접수 여부가 참인데도 응답이 없어서 상태는 `PENDING`이다. 약 5초 뒤 두 번째 시도에서 `ACKED`로 바뀐다. 실행할 때마다 새 주문이 생기므로 마지막에 표시하는 일 매출은 누적된다.

```powershell
./scripts/demo.ps1 -Scenario OFFLINE_ONCE
./scripts/demo.ps1 -Scenario ALWAYS_OFFLINE
./scripts/demo.ps1 -Scenario NORMAL
docker compose down
```

`OFFLINE_ONCE`는 첫 시도에 접수 기록이 없다. `ALWAYS_OFFLINE`은 5회 시도 후 약 25초에 `REVIEW`로 남는다. 종료해도 데이터 볼륨은 유지된다. 기존 볼륨을 다시 사용하려면 처음 생성한 `.env`를 보관한다.

## 여러 상품을 한 번에 주문하기

다음 예제는 커피 두 잔과 차 한 잔을 주문하고 총 10,000원을 한 번 모의 승인한다. 실행할 때마다 새 주문이 생긴다.

```powershell
$items = @(@{sku='COFFEE'; quantity=2}, @{sku='TEA'; quantity=1})
./scripts/demo.ps1 -Start -Items $items -Scenario LOSE_ACK_ONCE
```

기존 환경에서 처음 업그레이드할 때는 `docker compose down`으로 이전 앱과 프록시를 종료한 뒤 위 명령을 실행한다. 기존 볼륨과 `.env`를 유지한다. Flyway V3가 기존 주문을 품목 한 줄씩으로 옮긴다. 이전 버전 앱과 새 앱의 동시 쓰기는 지원하지 않는다.

## 상품별 매출 조회

아래 명령은 한국시간 오늘의 전체 상품과 차 매출을 차례로 조회한다. `-SalesOnly`를 붙이면 모의 주문을 추가하지 않는다. 과거 매출은 `-Date 2026-12-30`처럼 승인일을 지정한다.

```powershell
./scripts/demo.ps1 -Start -SalesOnly
./scripts/demo.ps1 -SalesOnly -Sku TEA
```

차 두 잔을 새로 주문하고 모의 승인하려면 `./scripts/demo.ps1 -Sku TEA -Quantity 2 -Scenario NORMAL`을 실행한다. 차 매출은 1건, 6,000원 증가한다.

## 인증과 권한 실습

PowerShell 7.2 이상과 Docker Compose로 아래 명령을 실행한다. 기존 데모와 별개로 임시 매장을 만들고 종료할 때 실습용 컨테이너와 데이터 볼륨을 정리한다. 기본 포트 18083이 사용 중이면 `-Port 18084`를 붙인다.

```powershell
./scripts/security-demo.ps1
```

기존 `DEMO_KEY`는 주문 생성·본인 주문 조회·매장 모의 승인·매장 매출 조회 권한을 유지한다. 구매자 전용 키는 자기 주문만 생성·조회하고, 승인 담당자와 매출 담당자는 각자의 업무만 할 수 있다. 키 설정과 제한은 [실습 가이드](docs/주문으로_배우는_스프링_시큐리티.md)를 참고한다.

기존 데모를 업그레이드할 때는 DB를 백업하고 기존 앱을 중지한 뒤 같은 `.env`와 볼륨으로 `docker compose up -d --build --wait`를 실행한다. Nginx 설정을 다시 읽도록 기존 게이트웨이도 재시작한다. V4가 기존 주문의 소유자를, V6가 매장을 `demo`로 지정한다. V5는 계정과 로그인 세션을, V7은 승인 이벤트를, V8은 매장별 승인일 인덱스를 추가한다. 이전 앱은 새 유일 제약과 호환되지 않으므로 동시에 쓰지 않는다.

## 처리 흐름

```mermaid
sequenceDiagram
    participant C as Client
    participant A as Spring Boot
    participant D as PostgreSQL
    participant W as Worker
    participant P as Simulated POS
    C->>A: 주문 생성 (Idempotency-Key)
    A->>D: 주문 키 유일성 확인 및 저장
    C->>A: 모의 승인
    A->>D: 결제 시각 변경 + 전송할 주문 기록 (한 트랜잭션)
    W->>D: 전송할 주문을 5초간 선점
    W->>P: 동일한 주문 ID로 접수 요청
    P->>P: 접수 기록을 별도 트랜잭션으로 저장
    P--xW: 첫 응답 유실
    W->>P: 선점 만료 후 같은 ID 재전송
    P-->>W: 기존 접수 확인
    W->>D: 전송 확인 시각 기록
```

- **주문 중복 방지** — Redis가 최근 요청 키를 기억한다. 캐시 적중 시 먼저 주문을 조회하고, 키가 사라졌거나 Redis가 응답하지 않아도 PostgreSQL 유일 제약으로 중복 생성을 막는다. [주문 처리](src/main/java/io/github/ryucho7/orderflow/order/application/OrderService.java)
- **결제 승인** — JPA로 대상 행을 잠근다. 결제 시각과 전송 대기 행을 함께 커밋해 승인만 기록되고 전달할 작업이 사라지는 경우를 막는다. [테이블 정의](src/main/resources/db/migration/V1__order_flow.sql)
- **전달 복구** — 워커가 PostgreSQL의 `SKIP LOCKED`로 전송할 행을 선점한다. POS는 주문 ID에 유일 제약을 두고 재요청에도 기존 접수를 인정한다. 오래된 시도의 응답은 현재 상태를 덮어쓸 수 없다. [워커 선점 및 확인](src/main/java/io/github/ryucho7/orderflow/adapter/persistence/Outbox.java)
- **매출 조회** — QueryDSL로 한국시간 승인일의 자정부터 다음 날 자정 직전까지 상품별 건수와 금액을 집계한다. 미승인 주문은 제외하고 전달 대기 중인 승인 주문은 포함한다. [조회 코드](src/main/java/io/github/ryucho7/orderflow/adapter/persistence/JpaOrderViews.java)

## API

공통 헤더는 `X-Demo-Key`이며 값은 로컬 `.env`의 `DEMO_KEY`다. JSON 요청에는 `Content-Type: application/json`을 사용한다.

| 요청 | 입력 | 결과 |
| --- | --- | --- |
| `POST /api/v1/orders` | `Idempotency-Key` 헤더와 `{"sku":"COFFEE","quantity":2}` | 200 · 주문 ID, 원화 금액 |
| `POST /api/v1/orders/{id}/mock-approval` | `{"amount":7000,"scenario":"LOSE_ACK_ONCE"}` | 204 · 모의 승인 반영 |
| `GET /api/v1/orders/{id}` | 주문 ID | 200 · 결제 상태, 전달 상태, 시도 횟수, 모의 POS 접수 여부 |
| `GET /api/v1/sales?date=2026-12-30` | 한국시간 승인일 | 200 · 상품별 승인 주문 수, 금액 합계 |
| `GET /api/v1/sales?date=2026-12-30&sku=TEA` | 한국시간 승인일과 상품 코드 | 200 · 선택한 상품의 매출 배열 |
| `POST /api/v2/orders` | `Idempotency-Key` 헤더와 `{"items":[{"sku":"COFFEE","quantity":2},{"sku":"TEA","quantity":1}]}` | 200 · 주문 ID, 전체 금액 |
| `GET /api/v2/orders/{id}` | V1 또는 V2 주문 ID | 200 · 품목별 수량·단가·소계, 총액, 승인과 전달 상태 |
| `POST /api/v2/orders/{id}/mock-approval` | `{"amount":10000,"scenario":"NORMAL"}` | 204 · 주문 전체 모의 승인 |
| `GET /api/v2/sales?date=2026-12-30` | 승인일과 선택 항목 `sku` | 200 · V1과 동일한 상품별 매출 |

같은 주문자의 V1과 V2는 요청 키와 승인 처리를 공유한다. 같은 상품은 수량을 합쳐 1~100개로 제한하며 순서가 달라도 합산 수량이 같으면 같은 요청이다. 빈 배열이나 잘못된 품목은 400으로 거절한다. V1 상세는 상품 한 종류만 표현할 수 있어 복수 상품 주문 ID를 주면 409를 반환한다. V2 상세는 상품 코드순으로 정렬한다.

매출 API의 `date`는 필수다. `sku`를 생략하거나 빈 값 또는 공백으로 보내면 전체 상품을 조회한다. 값이 있으면 상품 코드와 대소문자까지 일치하는 주문을 집계한다. 매출이 없으면 `[]`를 반환한다. `paidOrders`는 해당 상품을 포함한 승인 주문 건수이며 `amount`는 해당 상품 소계의 합이다. 한 주문에 커피와 차가 포함되면 각 상품에 한 건씩 집계되므로 전체 주문 건수를 구할 때 두 건수를 더하면 안 된다.

주문 키는 영문, 숫자, 밑줄, 하이픈으로 1~80자다. 상품은 COFFEE 3,500원, TEA 3,000원이며 수량은 1~100개다. 같은 키와 동일한 주문은 같은 ID를 반환한다. 상품·수량 충돌, 승인 금액 불일치, 승인 후 시나리오 변경은 409다. 중복 JSON 필드 등 잘못된 입력은 400, 인증 실패는 401, 역할 부족은 403, 없는 주문이나 타인의 주문 상세는 404다.

## 검증과 한계

GitHub Actions와 로컬에서 Gradle Wrapper로 주문과 집계 앱을 함께 검증한다. [통합 테스트](src/test/java/io/github/ryucho7/orderflow/OrderFlowTest.java)는 Testcontainers로 PostgreSQL과 Redis를 띄운다. 두 Maven POM은 13단계 재현용으로 유지한다. Maven 3.9가 있으면 Windows PowerShell에서 `./scripts/compare-builds.ps1`로 두 앱의 전체 빌드를 비교할 수 있다. 준비 회차를 제외하고 각 도구를 세 번 실행한다.

기본 데모의 실험 범위는 단일 매장, 단일 통화, 모의 승인과 모의 POS 접수다. POS는 같은 PostgreSQL에 별도 트랜잭션으로 주문 ID를 저장한다. `posReceived`는 실험을 위한 관측값이다. 실제 기기 출력, 네트워크 단절, 외부 결제 승인, 취소와 정산은 검증 범위에 포함되지 않는다. 실서비스에서 재전송하려면 수신 측 중복 방지와 접수 대조 방법을 먼저 확정해야 한다.

[직접 실험할 과제와 다음 개발 순서](docs/실습과제.md)
