# OrderFlow

**결제는 승인됐는데 POS가 응답하지 않았다. 주문을 다시 보내도 될까?**

가상의 카페 한 곳에서 이 상황을 재현하는 Java 21 백엔드 프로젝트다. 매장이 주문을 받기 전에 연결이 끊긴 경우와 접수를 마친 후 응답만 유실된 경우를 같은 API로 실험한다. 모든 주문과 승인은 모의 데이터다.

| 시점 | 결제 | 전달 확인 | POS 접수 건수 |
| --- | --- | --- | ---: |
| 모의 승인 직후 | PAID | PENDING | 0 |
| POS 저장 직후 응답 유실 | PAID | PENDING | 1 |
| 같은 주문 ID로 재전송 후 응답 수신 | PAID | ACKED | 1 |

## 직접 실행하기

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

기존 데모를 업그레이드할 때는 DB를 백업하고 기존 앱을 중지한 뒤 같은 `.env`와 볼륨으로 `docker compose up -d --build --wait`를 실행한다. Nginx 설정을 다시 읽도록 기존 게이트웨이도 재시작한다. Flyway V4가 이전 주문에 `demo` 소유자를 지정하고 요청 키 유일성을 주문자별로 바꾼다. V3 앱과 혼용할 수 없다.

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

JDK 21, Maven 3.9, Docker 환경에서 `mvn -B -ntp clean verify`를 실행한다. [통합 테스트](src/test/java/io/github/ryucho7/orderflow/OrderFlowTest.java)는 Testcontainers로 독립된 PostgreSQL과 Redis를 띄운다. GitHub Actions에서도 같은 명령을 실행한다.

실험 범위는 단일 매장, 단일 통화, 모의 승인과 모의 POS 접수다. POS는 같은 PostgreSQL에 별도 트랜잭션으로 주문 ID를 저장한다. `posReceived`는 실험을 위한 관측값이다. 실제 기기 출력, 네트워크 단절, 외부 결제 승인, 취소와 정산은 검증 범위에 포함되지 않는다. 실서비스에서 재전송하려면 수신 측 중복 방지와 접수 대조 방법을 먼저 확정해야 한다.

[직접 실험할 과제와 다음 개발 순서](docs/실습과제.md)
