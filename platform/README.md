# 3D 상점가 IT 데이터센터

[3D 입장](https://ryucho7.github.io/?dc=live) · [예제로 실습](https://ryucho7.github.io/data-center/) · [학습 60단계](https://ryucho7.github.io/data-center/guide.html) · [면접 문답 120개](https://ryucho7.github.io/data-center/guide.html?view=qa)

[GatewayFlow](https://github.com/Ryucho7/gatewayflow) · [EventFlow](https://github.com/Ryucho7/eventflow) · [NotifyFlow](https://github.com/Ryucho7/notifyflow) · [DataFlow](https://github.com/Ryucho7/dataflow) · [ObserveFlow](https://github.com/Ryucho7/observeflow)

## 화면에서 확인하기

1. 카페에서 아메리카노를, 식당에서 토마토 파스타를 한 개씩 주문합니다. 데이터센터 안의 **주문 창**으로 같은 장부를 열어 추가 주문을 보낼 수도 있습니다.
2. 4층에서 15,000원을 확인합니다. 2층에서 **확인 유실**을 선택한 뒤 **재발행**으로 바꾸면 중복은 두 건이고 매출은 그대로입니다.
3. 3층에서 **3회 실패** 후 **실패 큐 복구**를 누릅니다. 두 주문의 세 채널을 합쳐 완료 여섯 건입니다. 5층의 DB 지연과 Kafka 지연은 별도의 20건 합성 추적에서 비교합니다.
4. **모든 층 정상화**를 누른 뒤 본사에서 원래 금액과 재고를 확인합니다.

공개판은 이 장부의 최근 100건까지 매장 구분·주문 번호·시각·금액·메뉴별 수량만 읽습니다. AWS 시드니 HTTP API가 독립 프로젝트의 Java 코드를 한 Lambda 요청 안에서 실행합니다. 장부 키와 수신자 정보는 받지 않으며 원장 쓰기나 발송 권한이 없습니다. 층별 버튼은 장애 상황을 처음부터 재현합니다. 실측 성능이나 실시간 Kafka 관제 결과로 해석하지 마세요. 별도 예제는 3건 22,700원입니다.

## 로컬 인프라 실습

JDK 21, Docker Compose v2 이상과 PowerShell 7을 준비합니다. Windows의 기본 빌드 위치는 D 드라이브입니다. 해당 드라이브가 없으면 실행 전에 환경 변수 `DC_OUT`을 Docker가 공유할 수 있는 절대 경로로 설정합니다. 루트에서 다음 순서로 실행합니다.

```powershell
git submodule update --init -- platform
Set-Location platform
./실행.ps1
./검증.ps1
```

스크립트가 새 터미널 세션에 임시 키와 별도 Compose 프로젝트 이름을 만듭니다. 같은 창에서 검증하고 종료하세요. 검증은 이 실습 DB의 SMS 장애 값을 잠시 바꾸므로 다른 실습과 섞지 마세요. 기존 네트워크와 컨테이너를 공유하지 않습니다. 게이트웨이와 Grafana는 각각 127.0.0.1의 4390, 4391 포트로 엽니다. 로컬 DB 관리자와 브로커는 실습 전용입니다.

| 구성 | 실습에서 확인할 근거 |
|---|---|
| GatewayFlow | Spring Cloud Gateway에서 두 버전의 경로를 받고 매장 키 검사와 Redis 1초 4건 제한을 적용합니다. 두 서버로 교대 전달하고 Resilience4j 회로를 매장·서버별로 구분합니다. 공개판의 한도는 논리 시각 기반 토큰 보충 방식입니다. |
| EventFlow | PostgreSQL의 receipts와 outbox를 함께 커밋합니다. Debezium이 WAL에서 읽어 Kafka 한 파티션에 기록합니다. 재고 소비자는 applied 행과 사용량을 함께 커밋합니다. |
| NotifyFlow | 별도 Kafka 그룹이 RabbitMQ로 채널별 작업을 보냅니다. SMS 실패는 1초, 2초 지연 큐를 거쳐 실패 큐로 갑니다. 모의 발송은 deliveries에 저장하며 외부 전화번호나 발송 API를 쓰지 않습니다. |
| DataFlow | Kafka Streams가 주문을 ClickHouse에 적재합니다. 매장당 대표 메뉴 하나를 사용합니다. 검증에서 FINAL로 중복을 제거하고 발생 시각을 Asia/Seoul로 변환해 매장·시간별 수량과 매출을 조회합니다. |
| ObserveFlow | Java 에이전트와 OTLP를 통해 Grafana의 Tempo·Loki에 연결합니다. Explore에서 서비스별 추적과 로그를 조회합니다. 별도 합성 워커가 20건의 경과 시간에서 p95와 p99, 500ms 초과 여부를 계산합니다. |

검증에서는 두 잔 7,000원과 하루 전 한 건 11,500원을 생성합니다. 같은 번호를 두 서버에 보내도 원두 사용량은 36g만 증가합니다. 승인된 요청, 다른 매장 키의 401, 내용 충돌 409, 한도 초과 429, 분석 합계 18,500원과 SMS 두 건의 격리 및 여섯 건의 최종 완료를 검사합니다. 지연 주입 경보는 터미널에서 확인합니다. 실습 인프라는 단일 브로커이며 외부 주문의 가용성을 보장하지 않습니다.

- 추가 장애 실습은 같은 PowerShell 창에서 `./회로차단_검증.ps1`로 실행합니다. 이 스크립트는 실습용 event-a만 잠시 중단한 뒤 다시 시작합니다. 수량 0인 입력은 정상 노드에서 400으로 거절되고 응답 없는 노드는 3초 뒤 504로 종료됩니다. 세 번 실패하면 같은 노드에 대한 요청을 503으로 막습니다. 연결이 즉시 거절되면 차단 전 오류 코드는 달라질 수 있습니다. 504는 주문 저장 실패를 뜻하지 않습니다. 원장을 대조하기 전 자동으로 쓰기를 반복하지 않습니다.
- 최초 기동 문제는 `docker compose ps -a`로 topics와 setup의 종료 코드, DB와 broker의 상태를 확인합니다. 두 준비 작업은 정상 종료 후 0으로 표시됩니다.
- 확인되지 않은 쓰기는 재전송하지 말고 원장과 outbox의 같은 키부터 대조합니다. 분석과 발송도 채널별 처리 이력과 비교합니다.
- 실습을 멈추려면 같은 창에서 `docker compose stop`을 실행합니다. 실습을 종료하고 컨테이너까지 정리하는 명령은 `docker compose down`입니다. 익명 볼륨은 재기동용 영속 저장소로 사용하지 않습니다.

## 빌드와 배포 검증

- 루트에서 `./gradlew -p platform lambda`로 통합 테스트와 재현 가능한 배포 ZIP을 만듭니다. 기본 위치는 platform/build/dist/center.zip입니다. 실행 스크립트에서는 DC_OUT 아래 center/dist/center.zip에 저장합니다.
- `node platform/publish.cjs <출력 경로>`는 고정된 서브모듈에서 60단계와 질문 120개, 커밋별 코드 구간을 검증한 뒤 홈페이지의 data-center/lessons.json을 생성합니다.
- `node platform/verify.cjs`는 공개 엔드포인트의 9개 시나리오를 검증합니다. 저장된 장부를 수정하지 않습니다.
- `deploy.py --zip <파일>`은 기본적으로 해시만 계산합니다. 소유자의 AWS 실습 프로필에서만 명시적인 `--apply`로 전용 실행 역할, Lambda와 HTTP API를 연결합니다. 전용 자원은 Project 태그로 구분하며 CloudFormation 관리 대상은 아닙니다. CORS는 홈페이지 출처로 한정하고 경로는 POST /center/v1, 요청 제한은 초당 3회와 버스트 12회로 설정합니다. Origin은 사용자 인증 수단이 아닙니다.
