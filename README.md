# OrderFlow

**POS가 주문을 받았는데 응답만 사라졌다면, 같은 주문을 다시 보내도 될까?**

카페의 주문 생성부터 모의 승인, POS 접수, 매장별 매출 집계까지 구현한 개인 백엔드 프로젝트입니다. 커피 두 잔을 주문하고 첫 응답을 유실시키면 서버는 두 번 전송하지만 모의 POS에는 주문 한 건만 남습니다.

**[주문 재전송 체험하기](https://ryucho7.github.io/orderflow/#order)** · [정산 보류 내역 조회](https://ryucho7.github.io/orderflow/#sales) · [SettlementFlow 소스](https://github.com/Ryucho7/settlementflow)

[결제 승인과 주문 누락 사례](https://ryucho7.github.io/blog/approval/) · [전송 중복 방지 테스트](src/test/java/io/github/ryucho7/orderflow/OrderFlowTest.java#L550-L562) · [포트폴리오](https://ryucho7.github.io/) · [실습과 학습 자료](#learning)

## AWS에서 DB 비밀번호를 컨테이너 밖으로 옮기기

시드니 EC2 4대의 설정 파일 19개를 Secrets Manager에 옮기고 AWS 관리형 KMS 키로 암호화했습니다. 앱에는 읽기 전용 파일을 연결했습니다. 재부팅 뒤 중지된 이전 버전까지 포함한 컨테이너 41개의 Docker 설정에서 이전 대상 키와 일치하는 값은 0개였습니다.

[전환 과정과 검증 기록](docs/AWS_보안_암호_이전과_복구.md) · [Git·SVN과 AI 개발 시 비밀키 관리](docs/비밀키_관리와_AI_개발_수칙.md) · [기술 블로그](https://ryucho7.github.io/blog/docker-secrets/)

## 한 주문의 세 가지 상태

| 관찰 시점 | 승인 | 전달 확인 | POS에 저장된 주문 |
| --- | --- | --- | ---: |
| 7,000원 모의 승인 직후 | PAID | PENDING | 0건 |
| 첫 전송 후 응답 유실 | PAID | PENDING | 1건 |
| 같은 주문 ID로 재전송 | PAID | ACKED | 1건 |

두 번째 행에서 서버가 아는 정보만으로는 미접수와 응답 유실을 구분할 수 없습니다. 수신 기록은 실험에서만 직접 관찰합니다. [모의 POS](src/main/java/io/github/ryucho7/orderflow/adapter/pos/SimulatedPos.java)는 주문 ID로 중복을 방지하고, [전송 워커](src/main/java/io/github/ryucho7/orderflow/delivery/application/DeliveryWorker.java)는 확인 응답을 받은 뒤 전달 상태를 갱신합니다. 마지막 대기 시간까지 5회 확인하지 못하면 자동 전송을 멈추고 검토 대상으로 남깁니다.

<details>
<summary>정산 체험 방법과 공개 장부의 범위</summary>

[커피 두 잔을 주문](https://ryucho7.github.io/orderflow/#order)한 다음 같은 화면에서 **내 정산**을 누르세요. 수수료 3%를 뺀 6,790원을 마감하고 한 잔을 환불하면 재정산에서 차액 −3,395원을 확인할 수 있습니다. 방문별 30분 장부와 1월 마감본은 분리했습니다. [연동 소스](https://github.com/Ryucho7/settlementflow/tree/main/src/main/java/io/github/ryucho7/settlement)

첫 응답이 사라진 뒤 같은 주문을 다시 보내 보세요. 전송 횟수와 POS에 저장된 건수를 비교할 수 있습니다. 공개 체험은 서버의 별도 장부에 임시 주문을 기록합니다. 30분 후 만료되며 실주문·결제는 없습니다. 로컬 HTML은 오프라인 예시입니다.

</details>

## 서비스 구조

```mermaid
flowchart LR
  Client[주문 단말] --> Gateway[Nginx] --> Orders[주문 API]
  Orders --> DB[(주문 PostgreSQL)]
  Orders -. 요청 키 힌트 .-> Redis[(Redis)]
  DB --> Worker[전송 워커] --> POS[모의 POS]
  DB --> Pub[승인 이벤트 발행기] --> Kafka --> Ledger[집계 서비스]
  Orders -. 일별 집계 조회 .-> Ledger
  Ledger --> LD[(집계 PostgreSQL)]
```

주문 서비스는 **Java 21 · Spring Boot · PostgreSQL · Redis**로 동작합니다. 확장 환경에서는 Kafka로 최초 승인 이벤트를 전달하고 별도 집계 DB에 저장합니다. OpenTelemetry와 Jaeger로 요청 경로를, Prometheus로 서비스 지표를 확인합니다.

## 설계 판단과 검증 근거

| 문제 | 선택한 방식 | 직접 확인할 코드 |
| --- | --- | --- |
| 같은 키로 동시 주문 | 매장·구매자·요청 키의 DB 유일 제약으로 중복 생성을 막고 기존 주문과 품목을 대조 | [주문 서비스](src/main/java/io/github/ryucho7/orderflow/order/application/OrderService.java) |
| 기존 단말과 장바구니 호환 | 단일 상품 V1과 복수 상품 V2를 공통 유스케이스로 변환 | [요청 처리](src/main/java/io/github/ryucho7/orderflow/adapter/web/OrderApi.java) |
| 승인과 전달 작업 사이의 누락 | 승인 시각과 전송 대기 행을 한 트랜잭션에 저장하고 시도 번호로 늦은 응답을 차단 | [전송 대기열](src/main/java/io/github/ryucho7/orderflow/adapter/persistence/Outbox.java) |
| 다른 매장·구매자 데이터 노출 | Spring Security에서 인증한 주체의 매장과 소유자를 조회 조건에 반영 | [조회 조건](src/main/java/io/github/ryucho7/orderflow/adapter/persistence/JpaOrderViews.java) |
| 집계 지연과 중복 이벤트 | 집계 서버 장애는 503으로 구분하고 같은 주문의 금액·승인 시각 충돌을 격리 | [집계 소비자](ledger/src/main/java/io/github/ryucho7/ledger/ApprovalConsumer.java) |

## 실험 결과

- **테스트 64개**가 통과했습니다. 주문 앱 62개(결제 권한 만료 실험 7개와 Redis 쓰기 거절 실험 포함), 집계 앱 2개입니다. [주문 통합 테스트](src/test/java/io/github/ryucho7/orderflow/OrderFlowTest.java)와 [집계 검증](ledger/src/test/java/io/github/ryucho7/ledger/ApprovalConsumerTest.java)은 Testcontainers로 독립 DB를 사용합니다.
- **매출 조회 p95는 5.37 ms에서 4.63 ms로 약 13.8% 줄었습니다.** 로컬 합성 주문 24만 건, 동시 요청 6개, 조건별 960회 측정입니다. 매장과 승인일 기준의 [부분 복합 인덱스](src/main/resources/db/migration/V8__tenant_sales.sql)를 [동일 데이터](scripts/load.mjs)에서 비교했습니다.
- **복구 실험**은 집계 서비스를 잠시 중지한 뒤 승인이 가능한지, 복구 후 이벤트 중복으로 금액이 늘지 않는지 확인합니다. [재현 스크립트](scripts/verify-lab.mjs) · [관측 검증](scripts/monitor.mjs)

## 직접 실행하기

기존 환경 파일과 실행 명령을 유지합니다. Docker에 키 원문을 환경 변수로 전달하지 않도록 변경했습니다. [기존 컨테이너 전환 및 키 교체 방법](docs/로컬_Docker_Compose_비밀키_관리.md)을 먼저 확인하세요.

Docker Compose와 PowerShell 7을 준비합니다. **기존 데모 DB를 처음 업그레이드한다면 먼저 백업하고 [이전 버전 전환 절차](docs/실행과_API_가이드.md)를 확인하세요.** 동일 DB에 구버전과 새 버전을 동시에 연결하지 않습니다.

```powershell
# 새 로컬 환경에서 모의 주문을 한 건 추가하고 응답 유실과 복구를 확인합니다.
./scripts/demo.ps1 -Start -Scenario LOSE_ACK_ONCE
# 새 주문을 만들지 않고 매출만 조회합니다.
./scripts/demo.ps1 -SalesOnly
```

기본 데모는 `127.0.0.1:18081`에서 실행됩니다. 로컬 키 파일은 커밋하지 않습니다. 확장 서비스 기동, 역할별 인증, 재시도, 데이터 보존과 종료 방법은 [상세 가이드](docs/실행과_API_가이드.md)에 있습니다.

### Maven 기준 버전

이 브랜치는 기존 Maven 빌드와 1~13단계 자료를 보존합니다. JDK 21, Maven 3.9와 Docker를 준비하세요. [14단계 Gradle 전환 버전](https://github.com/Ryucho7/orderflow/tree/feature/14-gradle)은 두 앱을 Wrapper로 함께 빌드합니다.

```powershell
mvn -B -ntp clean verify
mvn -B -ntp -f ledger/pom.xml clean verify
```

## 검증 범위와 한계

가상 매장과 모의 승인을 사용했습니다. POS는 같은 PostgreSQL에 별도 트랜잭션으로 접수 기록을 저장합니다. 실기기 출력, 외부 결제 승인, 환불·정산 및 다중 Kafka 브로커 장애 대응은 이 프로젝트의 검증 범위 밖입니다. 실제 POS에는 수신 측 중복 방지와 거래 대조 절차가 먼저 필요합니다. 집계는 이벤트 발행을 활성화한 이후의 승인만 반영하므로 원본 매출과 시차가 있을 수 있습니다.

## 체험판 수정과 배포

[demo/index.html](demo/index.html)을 브라우저에서 열어 주문과 정산 화면을 확인할 수 있습니다. [app.js](demo/app.js)는 전송과 조회를 처리하고 [sample.js](demo/sample.js)는 합성 데이터만 담습니다. 실제 고객 자료나 인증 정보는 추가하지 마세요.

`main` 브랜치의 `demo/` 또는 [배포 설정](.github/workflows/pages.yml)을 수정해 푸시하면 GitHub Actions가 지정한 정적 파일 여덟 개를 Pages에 배포합니다. Spring Boot와 AWS 배포는 별도로 관리합니다.

<a id="learning"></a>

## 실습과 학습 자료

[포트폴리오](docs/OrderFlow_백엔드_포트폴리오.html) · [소스로 보는 면접 문답 27개](docs/OrderFlow_면접_질문과_답변.html) · [학습 목차](docs/주문으로_배우는_백엔드/학습_시작.html) · [실행과 API 가이드](docs/실행과_API_가이드.md)

> HTML은 저장소를 내려받은 뒤 브라우저로 여세요. 본문과 코드 발췌는 오프라인에서도 읽을 수 있습니다. 행 번호 링크는 이 저장소의 소스로 연결됩니다.

[기술 블로그에서 읽기](https://ryucho7.github.io/blog/)

## [운영에서 배운 백엔드 · 기술 글 8편](docs/운영에서_배운_백엔드/운영에서_배운_백엔드_목차.md)

[5시간을 기다린 배포가 28초 만에 끝났다](docs/운영에서_배운_백엔드/09_GitHub_Actions_배포가_5시간_대기한_이유.md)에서 GitHub Actions 대기 시간을 계산하고, 다른 사람이 배포한 최신 버전을 보호하는 복구 조건을 실험합니다.

[서버 13대 순차 배포와 AWS 후보 전환](docs/운영에서_배운_백엔드/05_서버_순차_배포에서_Docker와_AWS_전환까지.md)에서는 Docker로 전환 중인 요청과 원복을 직접 확인합니다. [복원 성능 실험](docs/운영에서_배운_백엔드/03_복원_저장_시간과_페이지_생성_비용.md)에서는 저장 시간이 짧아졌는데도 페이지 조립을 포함한 전체 시간이 더 길어진 이유를 분석합니다.

### 결제는 승인됐는데 매장에는 주문이 없다면?

[승인 5초 전에 만료된 주문 권한을 추적한 기술 글](docs/결제는_승인됐는데_주문은_왜_없을까.md)에서 실제 장애의 순서를 OrderFlow에 옮겼습니다. 만료된 브라우저 요청은 401로 유지하면서, 서버가 같은 승인 기록을 대조해 전송 작업을 한 건만 만드는 과정을 보여줍니다. 동시 통지와 SQL 오류도 [테스트 전용 실험](src/test/java/io/github/ryucho7/orderflow/adapter/web/PaymentExpiryTest.java)에서 재현할 수 있습니다.

<details>
<summary>업종별 3D 체험, 독립 저장소와 면접 문답</summary>

[3D 스마트 대형마트](https://ryucho7.github.io/?retail=live) · [장보기 예제](https://ryucho7.github.io/retail/) · [학습 60단계](https://ryucho7.github.io/retail/guide.html) · [면접 문답 120개](https://ryucho7.github.io/retail/guide.html?view=qa)

[마트 구현과 실행](https://github.com/Ryucho7/orderflow/tree/main/retail)에서 상품을 담아 행사 가격을 비교하고 결제와 부분 반품을 실습합니다. 금융센터 잔액, 스마트시티 주차 혜택, 공장 검사, 산업단지 입고와 본사 매대 수량을 같은 브라우저 장부에서 확인할 수 있습니다.

[3D 스마트 금융센터](https://ryucho7.github.io/?finance=live) · [금융 실습](https://ryucho7.github.io/finance/) · [학습 60단계](https://ryucho7.github.io/finance/guide.html) · [면접 문답 120개](https://ryucho7.github.io/finance/guide.html?view=qa)

[금융센터 구현과 실행](https://github.com/Ryucho7/orderflow/tree/main/finance)에서 가상 입출금과 송금, 지갑 결제, 정산 대사, 위험 심사를 체험합니다. 카페와 식당의 주문, 주차·충전 요금, 모의 예매 및 입고·공장 비용을 별도 금융 장부로 읽습니다. 금융 실습의 환불은 원본 매장과 예매를 변경하지 않습니다.

[3D 스마트시티](https://ryucho7.github.io/?city=live) · [도시 실습](https://ryucho7.github.io/smart-city/) · [학습 60단계](https://ryucho7.github.io/smart-city/guide.html) · [면접 문답 120개](https://ryucho7.github.io/smart-city/guide.html?view=qa)

[스마트시티 구현과 실행](https://github.com/Ryucho7/orderflow/tree/main/smart-city)에서 매장 주문을 주차 할인에 반영하고 충전, 공연장 입장과 귀가를 체험합니다. 같은 브라우저의 본사에서 현황을 보고, 공연 전후의 발주 수요와 버스 증차 효과를 비교할 수 있습니다.

[3D 스마트팩토리](https://ryucho7.github.io/?factory=live) · [생산 실습](https://ryucho7.github.io/smart-factory/) · [학습 60단계](https://ryucho7.github.io/smart-factory/guide.html) · [면접 문답 120개](https://ryucho7.github.io/smart-factory/guide.html?view=qa)

[스마트팩토리 구현과 실행](https://github.com/Ryucho7/orderflow/tree/main/smart-factory)에서는 생산 지시, 설비 고장과 정비, 불량 격리, 에너지 비용을 확인합니다. 검사에 합격한 생산분은 산업단지에서 검수한 뒤 배송하며, 같은 브라우저에서 입고를 확인하면 본사의 재고가 갱신됩니다.

[3D 산업단지 입장](https://ryucho7.github.io/?industry=live) · [예제 실습](https://ryucho7.github.io/industry/) · [학습 60단계](https://ryucho7.github.io/industry/guide.html) · [면접 문답 120개](https://ryucho7.github.io/industry/guide.html?view=qa)

[수요 예측부터 입고와 LOT 추적까지](https://github.com/Ryucho7/orderflow/tree/main/industry) 체험할 수 있습니다. 직접 확인한 원두와 파스타면 입고는 같은 브라우저의 해당 장부에서만 본사 재고에 더해집니다.

[3D 배달센터 입장](https://ryucho7.github.io/?delivery=live) · [예제 실습](https://ryucho7.github.io/delivery-lab/) · [학습 60단계](https://ryucho7.github.io/delivery-lab/guide.html) · [면접 문답 120개](https://ryucho7.github.io/delivery-lab/guide.html?view=qa)

[IdentityFlow](https://github.com/Ryucho7/identityflow) · [RecommendFlow](https://github.com/Ryucho7/recommendflow) · [FraudFlow](https://github.com/Ryucho7/fraudflow) · [KitchenFlow](https://github.com/Ryucho7/kitchenflow) · [DispatchFlow](https://github.com/Ryucho7/dispatchflow)

[배달센터 통합 소스와 실행 절차](delivery-lab/README.md)

[IT 데이터센터 입장](https://ryucho7.github.io/?dc=live) · [통합 실습과 검증](platform/README.md) · [60단계 학습](https://ryucho7.github.io/data-center/guide.html) · [면접 문답 120개](https://ryucho7.github.io/data-center/guide.html?view=qa)

데이터센터 독립 저장소 5개 · [GatewayFlow](https://github.com/Ryucho7/gatewayflow) · [EventFlow](https://github.com/Ryucho7/eventflow) · [NotifyFlow](https://github.com/Ryucho7/notifyflow) · [DataFlow](https://github.com/Ryucho7/dataflow) · [ObserveFlow](https://github.com/Ryucho7/observeflow)

[Flow City 가맹점 운영실](https://ryucho7.github.io/flow-city/) · [본사 통합과 검증 결과](franchise/README.md)

독립 저장소 5개 · [SyncFlow](https://github.com/Ryucho7/syncflow) · [StockFlow](https://github.com/Ryucho7/stockflow) · [TrafficFlow](https://github.com/Ryucho7/trafficflow) · [SearchFlow](https://github.com/Ryucho7/searchflow) · [DeployFlow](https://github.com/Ryucho7/deployflow)

</details>
