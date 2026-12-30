# OrderFlow

**POS가 주문을 받았는데 응답만 사라졌다면, 같은 주문을 다시 보내도 될까?**

카페의 주문 생성부터 모의 승인, POS 접수, 매장별 매출 집계까지 구현한 개인 백엔드 프로젝트입니다. 커피 두 잔을 주문하고 첫 응답을 유실시키면 서버는 두 번 전송하지만 모의 POS에는 주문 한 건만 남습니다.

**[주문 재전송 체험하기](https://ryucho7.github.io/orderflow/#order)** · [정산 보류 내역 조회](https://ryucho7.github.io/orderflow/#sales) · [SettlementFlow 소스](https://github.com/Ryucho7/settlementflow)

첫 응답이 사라진 뒤 같은 주문을 다시 보내 보세요. 전송 횟수와 POS에 저장된 건수를 비교할 수 있습니다. 공개 체험은 시드니의 별도 체험 장부에 수량과 임의 식별자를 저장합니다. 주문은 30분 뒤 만료되며 결제와 매장 전송은 없습니다.

[포트폴리오](docs/OrderFlow_백엔드_포트폴리오.html) · [소스로 보는 면접 문답 35개](docs/OrderFlow_면접_질문과_답변.html) · [학습 목차](docs/주문으로_배우는_백엔드/학습_시작.html) · [실행과 API 가이드](docs/실행과_API_가이드.md)

> HTML은 저장소를 내려받은 뒤 브라우저로 여세요. 본문과 코드 발췌는 오프라인에서도 읽을 수 있습니다. 행 번호 링크는 이 저장소의 소스로 연결됩니다.

## 한 주문의 세 가지 상태

| 관찰 시점 | 승인 | 전달 확인 | POS에 저장된 주문 |
| --- | --- | --- | ---: |
| 7,000원 모의 승인 직후 | PAID | PENDING | 0건 |
| 첫 전송 후 응답 유실 | PAID | PENDING | 1건 |
| 같은 주문 ID로 재전송 | PAID | ACKED | 1건 |

두 번째 행에서 서버가 아는 정보만으로는 미접수와 응답 유실을 구분할 수 없습니다. 수신 기록은 실험에서만 직접 관찰합니다. [모의 POS](src/main/java/io/github/ryucho7/orderflow/adapter/pos/SimulatedPos.java)는 주문 ID로 중복을 방지하고, [전송 워커](src/main/java/io/github/ryucho7/orderflow/delivery/application/DeliveryWorker.java)는 확인 응답을 받은 뒤 전달 상태를 갱신합니다. 마지막 대기 시간까지 5회 확인하지 못하면 자동 전송을 멈추고 검토 대상으로 남깁니다.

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

- **테스트 56개**가 통과했습니다. 주문 앱 54개, 집계 앱 2개입니다. [주문 통합 테스트](src/test/java/io/github/ryucho7/orderflow/OrderFlowTest.java)와 [집계 검증](ledger/src/test/java/io/github/ryucho7/ledger/ApprovalConsumerTest.java)은 Testcontainers로 독립 DB를 사용합니다.
- **매출 조회 p95는 5.37 ms에서 4.63 ms로 약 13.8% 줄었습니다.** 로컬 합성 주문 24만 건, 동시 요청 6개, 조건별 960회 측정입니다. 매장과 승인일 기준의 [부분 복합 인덱스](src/main/resources/db/migration/V8__tenant_sales.sql)를 [동일 데이터](scripts/load.mjs)에서 비교했습니다.
- **복구 실험**은 집계 서비스를 잠시 중지한 뒤 승인이 가능한지, 복구 후 이벤트 중복으로 금액이 늘지 않는지 확인합니다. [재현 스크립트](scripts/verify-lab.mjs) · [관측 검증](scripts/monitor.mjs)

## 직접 실행하기

Docker Compose와 PowerShell 7을 준비합니다. **기존 데모 DB를 처음 업그레이드한다면 먼저 백업하고 [이전 버전 전환 절차](docs/실행과_API_가이드.md)를 확인하세요.** 동일 DB에 구버전과 새 버전을 동시에 연결하지 않습니다.

```powershell
# 새 로컬 환경에서 모의 주문을 한 건 추가하고 응답 유실과 복구를 확인합니다.
./scripts/demo.ps1 -Start -Scenario LOSE_ACK_ONCE
# 새 주문을 만들지 않고 매출만 조회합니다.
./scripts/demo.ps1 -SalesOnly
```

기본 데모는 `127.0.0.1:18081`에서 실행됩니다. 로컬 키 파일은 커밋하지 않습니다. 확장 서비스 기동, 역할별 인증, 재시도, 데이터 보존과 종료 방법은 [상세 가이드](docs/실행과_API_가이드.md)에 있습니다.

### Gradle 전환 버전

JDK 21과 Docker를 준비합니다. 두 앱의 빌드를 통합했으며 이전 Maven POM은 비교용으로 보존했습니다. [전환 과정과 실제 컴파일 오류](docs/주문으로_배우는_백엔드/14_Maven에서_Gradle로_전환.html) · [빌드 비교 스크립트](scripts/compare-builds.ps1)

```powershell
.\gradlew.bat clean build
```

macOS와 Linux에서는 `./gradlew clean build`를 사용합니다.

## AWS 배포 실습

[포트폴리오 7단계 HTML](docs/주문으로_배우는_백엔드/AWS_인프라_구축과_배포_실습.html) · [CloudFormation 템플릿](infra/aws/lab.yaml) · [배포 스크립트](infra/aws/lab.py)

OrderFlow와 [SettlementFlow](https://github.com/Ryucho7/settlementflow)를 별도 Compose 프로젝트로 빌드합니다. 시드니 리전의 EC2 한 대에서 두 앱을 실행하고 Session Manager로 접속하는 실습입니다. HTML은 저장소를 내려받아 브라우저로 열어 보세요. 로컬 리허설과 과금되는 실제 생성 명령을 구분했습니다. 서버는 자동 종료되지 않습니다.

실제 EC2에서 컨테이너 6개를 구동했습니다. 합성 데이터로 마감 전 집계 503, 마감 후 200을 확인했고, 대사 101만 건 중 5만 건을 보류했습니다. 매장·날짜·사유를 지정한 화면과 엑셀의 108건도 대조했습니다. 두 앱은 별도 DB를 쓰며 주문 데이터가 정산 앱으로 자동 전달되지는 않습니다.

### Spring Boot 자동 배포

[12-2단계 HTML](docs/주문으로_배우는_백엔드/12-2_GitHub_Actions와_Spring_Boot_AWS_자동_배포.html) · [테스트와 배포 조건](.github/workflows/verify.yml) · [EC2 교체 절차](infra/aws/deploy.sh)

`feature/14-gradle`의 앱 코드와 빌드 설정을 변경해 푸시하면 테스트에 통과한 JAR만 배포합니다. OIDC 임시 권한과 전용 SSM 문서를 사용하며, 컨테이너 안에서 실행 중인 파일과 두 앱의 조회를 확인합니다. 실제 [주문 배포](https://github.com/Ryucho7/orderflow/actions/runs/52662855842)와 [정산 배포](https://github.com/Ryucho7/settlementflow/actions/runs/52662733401)를 확인했습니다. 단일 서버 교체 중에는 응답이 잠시 끊길 수 있습니다.

### 공개 체험과 모니터링

[12-3 실제 API](docs/주문으로_배우는_백엔드/12-3_실제_API_연결.html) · [12-4 방문자 분리](docs/주문으로_배우는_백엔드/12-4_방문자_분리와_자동_삭제.html) · [13 CloudWatch](docs/주문으로_배우는_백엔드/13_AWS_모니터링과_장애_대응.html) · [13-1 무중단 전환 실습](docs/주문으로_배우는_백엔드/13-1_무중단_전환과_복구.html)

공개 API는 HTTP API Gateway와 VPC Lambda가 주문 생성·합계, 합성 정산 집계·보류 내역과 방문자별 체험 정산·마감·환불만 중계합니다. 기존 주문 API의 인증 키는 브라우저에서 사용하지 않습니다. 대시보드는 요청, 응답 시간, Lambda, EC2 지표를 표시합니다. 경보는 콘솔에서 확인합니다.

이후 [주문](https://github.com/Ryucho7/orderflow/actions/runs/52664996245)과 [정산](https://github.com/Ryucho7/settlementflow/actions/runs/52665099800) 배포에서는 같은 EC2에 후보를 먼저 띄우고 공개 체험 요청을 넘긴 뒤 기본 앱을 교체했습니다. 전환 구간 공개 조회 표본 72건이 모두 정상 응답했습니다. 서버 한 대 전체가 중단되는 장애는 이 구조로 감당할 수 없습니다.

서버 구성 순서는 기존 7단계 서버와 12-2 배포 연결 → 체험 코드가 든 JAR 확인 → [별도 스키마](src/main/resources/playground.sql)와 [사설 중계](infra/aws/install-relay.sh) 설치 → [체험 스택](infra/aws/public_demo.py)과 [배포 문서](infra/aws/delivery.py) 검증입니다. 설치 스크립트는 12-2의 배포가 완료된 서버에서만 사용하며 서버에 설치한 문서 버전과 Git 버전을 대조합니다. API와 Lambda의 사용량, 로그 및 경보에 요금이 발생할 수 있습니다.

## 검증 범위와 한계

가상 매장과 모의 승인을 사용했습니다. POS는 같은 PostgreSQL에 별도 트랜잭션으로 접수 기록을 저장합니다. 실기기 출력, 외부 결제 승인, 환불·정산 및 다중 Kafka 브로커 장애 대응은 이 프로젝트의 검증 범위 밖입니다. 실제 POS에는 수신 측 중복 방지와 거래 대조 절차가 먼저 필요합니다. 집계는 이벤트 발행을 활성화한 이후의 승인만 반영하므로 원본 매출과 시차가 있을 수 있습니다.

## 마감 자료 조회와 운영 실습

[13-2 정산 조회 부하 테스트와 성능 개선](docs/주문으로_배우는_백엔드/13-2_정산_조회_부하_테스트와_성능_개선.html) · [13-3 AWS 비용 분석과 조회 최적화](docs/주문으로_배우는_백엔드/13-3_AWS_비용_분석과_조회_최적화.html) · [13-4 장애와 복구 이메일 알림](docs/주문으로_배우는_백엔드/13-4_장애와_복구_이메일_알림.html) · [13-5 전체 아키텍처와 면접 연습](docs/주문으로_배우는_백엔드/13-5_전체_아키텍처와_면접_연습.html)

[정산 체험](https://ryucho7.github.io/orderflow/#sales)은 고정된 1월 마감 자료를 읽습니다. [SettlementFlow 측정](https://github.com/Ryucho7/settlementflow#마감-목록을-여는-시간)에서 서버 내부 첫 페이지의 p95는 212.13ms에서 12.59ms로 줄었습니다. 공개 화면에서 60초 이내에 1쪽부터 3쪽까지 갔다 돌아올 때 정산 GET은 11회에서 3회로 줄었습니다. 주문은 별도 임시 장부에 기록합니다. CloudWatch 경보 네 개의 장애와 정상 복귀를 SNS 주제에 연결하고 이메일 구독은 코드 밖에서 관리합니다.

## 커피 한 잔의 정산 과정

[두 잔 주문하기](https://ryucho7.github.io/orderflow/#order) → 같은 페이지의 **내 정산** → 마감하기 → 한 잔 환불 → 재정산 순서로 체험합니다. 예상액은 6,790원에서 3,395원으로 바뀌고 마감 이력에는 −3,395원만 추가됩니다. 3%는 실습용 고정 수수료율입니다. 실제 결제와 송금은 없습니다.

[14-1 주문과 정산 연결](docs/주문으로_배우는_백엔드/14-1_주문과_정산_연결.html) · [14-2 일별·월별 자동 정산](docs/주문으로_배우는_백엔드/14-2_일별·월별_자동_정산.html) · [14-3 취소·부분 환불과 수수료](docs/주문으로_배우는_백엔드/14-3_취소·부분_환불과_수수료.html) · [14-4 마감과 차액 재정산](docs/주문으로_배우는_백엔드/14-4_마감과_차액_재정산.html) · [14-5 매출·정산 대시보드](docs/주문으로_배우는_백엔드/14-5_매출·정산_대시보드.html)

### 시드니 실습 환경에 적용한 순서

1. 기존 13단계 서버에서 [주문 스키마](src/main/resources/playground.sql)와 [정산 스키마](https://github.com/Ryucho7/settlementflow/blob/main/src/main/resources/sql/cafe.sql)를 각각 /opt/flow/cafe-orders.sql과 cafe-settlement.sql로 준비합니다. 기존 Flyway 이력은 유지합니다.
2. [준비 스크립트](infra/aws/prepare-cafe.sh)로 앱 전용 내부 Docker 네트워크와 서버 안의 공유 인증 설정을 준비합니다. DB 컨테이너는 기존 네트워크에 둡니다. 두 앱을 차례로 배포하고 서버 내부에서 권한 없는 전체 조회가 거절되는지 확인합니다.
3. [중계 설정](infra/aws/enable-cafe.sh)을 적용하고 기존 개인 스택과 리소스 변경 범위를 대조한 뒤 [체험 스택](infra/aws/public_demo.py)의 Lambda와 허용 경로를 갱신합니다. 기존 서버에는 이미 적용했습니다. 공개 경로 목록에 내부 feed를 추가하지 않습니다.
4. 주기 실행은 한국시간 매분 0초입니다. 주문은 30분 후 집계에서 제외하고 정리 작업에서 마감 이력도 지웁니다. 재방문, 장기 매출 분석이나 지급에 사용하는 원장이 아닙니다.
