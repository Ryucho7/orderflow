# Flow City · 가맹점 운영실

[SyncFlow](https://github.com/Ryucho7/syncflow) · [StockFlow](https://github.com/Ryucho7/stockflow) · [TrafficFlow](https://github.com/Ryucho7/trafficflow) · [SearchFlow](https://github.com/Ryucho7/searchflow) · [DeployFlow](https://github.com/Ryucho7/deployflow)

각 라이브러리는 자체 Gradle 빌드와 테스트를 제공합니다. 본사와 공개판은 같은 Git 서브모듈 커밋을 사용합니다. [통합 빌드 방법](가맹점_운영실_실행과_실험.md) · [3D 상점가 매출과 재고](https://ryucho7.github.io/cafe-3d/?hq=live)

**본사가 가격을 바꿀 때 부산점의 인터넷이 끊겼다면, 매출은 얼마로 기록될까요?**

[3D 운영실 열기](https://ryucho7.github.io/flow-city/) · [재고와 발주](https://ryucho7.github.io/flow-city/#stock) · [선착순 쿠폰](https://ryucho7.github.io/flow-city/#traffic) · [상품 검색](https://ryucho7.github.io/flow-city/#search) · [배포 실험](https://ryucho7.github.io/flow-city/#deploy)

[다섯 프로젝트 60단계 학습 가이드](https://ryucho7.github.io/flow-city/guide.html) · [면접 질문과 답변 120개](https://ryucho7.github.io/flow-city/interview.html) · [학습 원고](학습/)

1. 부산점에서 **연결 끊기**를 누르고 본사 가격을 4,000원에서 4,500원으로 바꿉니다.
2. 아메리카노 한 잔을 판매한 뒤 **응답 유실**을 누릅니다. 본사 장부에 판매 한 건이 기록돼도 단말의 미확인 수량은 그대로 남습니다.
3. **다시 연결**을 누릅니다. 매출은 4,000원이고 원두는 18g만 줄어듭니다. 개발자 모드에서 장부와 해당 Java 코드를 열어 확인하세요.

## 공개 체험과 로컬 실험

| 기능 | GitHub Pages와 AWS | 로컬 환경 |
|---|---|---|
| [SyncFlow](https://github.com/Ryucho7/syncflow/blob/main/src/main/java/flow/SyncFlow.java) | 판매 당시 가격 보존, 미확인 판매 재처리, 가상 매장 수 집계 | SQLite 단말, PostgreSQL 본사, 가상 매장 1만 곳의 HTTP 수신 확인 |
| [StockFlow](https://github.com/Ryucho7/stockflow/blob/main/src/main/java/flow/StockFlow.java) | 원래 Java의 기한순 배정, 취소, 발주, 매장 이동 | PostgreSQL 트랜잭션과 잠금, 동시 예약 검증 |
| [TrafficFlow](https://github.com/Ryucho7/trafficflow/blob/main/src/main/java/flow/TrafficFlow.java) | 탭별 가상 행사에서 순번과 한정 수량 모의 발급 | Redis Lua, Kafka, PostgreSQL, k6 가상 참여자 10만 명 |
| [SearchFlow](https://github.com/Ryucho7/searchflow/blob/main/src/main/java/flow/SearchFlow.java) | 메뉴 8개의 초성·한 글자 차이 검색과 메뉴 분류 추천 | Elasticsearch, Kafka, Redis, 별도 합성 상품 100만 건 비교 |
| [DeployFlow](https://github.com/Ryucho7/deployflow/blob/main/src/main/java/flow/DeployFlow.java) | 20개 가상 경로의 상태 판정과 자동 복귀 | 격리된 HTTP 서버 두 대에서 503과 복귀 검증 |

공개 체험은 임의 식별자와 모의 판매·재고·검색한 메뉴 번호를 시드니 리전에서 처리합니다. 실제 거래 정보와 개인 정보를 입력하지 마세요. 탭의 임시 장부는 최대 180회 변경할 수 있습니다. 개설 2시간 뒤 접근이 만료되고 DynamoDB TTL이 비동기로 삭제합니다. 새 체험은 별도 장부를 엽니다. 기존 상점가 주문과 결제는 바뀌지 않습니다.

## 요청 하나의 저장 과정

GitHub Pages → API Gateway의 POST /city/v1 → [입구 함수](public/edge.py) → [Java 21 업무 함수](public/src/main/java/flow/CityHandler.java) → DynamoDB 조건부 저장

- 입구는 허용한 명령과 필드만 받고 장부 키를 URL에 넣지 않습니다. 공개 요청이 DB 이미지나 목적지를 지정할 수 없습니다.
- Java는 요청별 SQLite 메모리 DB에 장부를 복원합니다. [DB 어댑터](public/src/main/java/flow/CityDb.java)가 로컬 PostgreSQL 쿼리의 날짜와 잠금 문법을 처리합니다. Java 실행 역할에는 다른 서비스에 대한 접근 권한이 없습니다.
- 동일한 요청 번호를 다른 내용으로 보내면 거절합니다. 동시에 같은 장부를 바꾸면 기존 버전과 일치한 쓰기만 성공합니다. 결과가 불분명하면 같은 번호로 확인할 수 있습니다.
- 실제 AWS 배포는 관리자가 [배포 도구](public/deploy.py)로 수행합니다. 화면의 배포 실험은 서버나 AWS 구성을 바꿀 권한이 없습니다.

[로컬 실행과 재현 절차](가맹점_운영실_실행과_실험.md) · [부하와 장애 검증 기록](가맹점_운영실_검증기록.md) · [공개판 배포 절차](public/공개판_배포와_검증.md)
