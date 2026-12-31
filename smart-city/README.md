# 스마트시티 · 공연장으로 가는 길

[3D 스마트시티](https://ryucho7.github.io/?city=live) · [도시 실습](https://ryucho7.github.io/smart-city/) · [학습 60단계](https://ryucho7.github.io/smart-city/guide.html) · [면접 문답 120개](https://ryucho7.github.io/smart-city/guide.html?view=qa)

## 체험 순서

1. 3D 스마트시티에서 차량 입차를 누르고 15분을 경과시킵니다. 500원으로 표시되는 견적을 확인합니다.
2. 주문 창에서 카페나 식당의 모의 주문을 완료하면 30분 추가 공제를 적용해 견적이 0원으로 바뀝니다. 출차 이후의 주문으로 과거 금액을 다시 계산하지 않습니다.
3. 충전을 시작하고 통신을 끊은 채 15분을 보냅니다. 미확인 1,800Wh가 남고 종료와 출차가 보류됩니다. 누적값을 복구하면 540원이 확정됩니다. 종료 후 출차합니다.
4. 공연 시작을 누르고 입장 탭에서 예제를 선택해 QR을 발급합니다. 단절 실습과 재검표를 차례로 실행한 다음 같은 QR을 다시 검표합니다. 한 건만 승인됩니다.
5. 내 장부로 돌아와 광장에서 공연 종료를 선택합니다. 검표 인원이 0명일 때 세 갈래 분산으로 중앙광장은 99명에서 43명으로, 정류장은 45명에서 60명으로 변합니다. 버스 두 대를 배차해 잔여 수요를 비교합니다.

## 독립 프로젝트

- [ParkingFlow](https://github.com/Ryucho7/parkingflow) · [주차 관제 학습과 코드](https://ryucho7.github.io/smart-city/guide.html#parking) · 차량 입출차, 매장 이용 할인과 재정산 방지
- [ChargeFlow](https://github.com/Ryucho7/chargeflow) · [전기차 충전 학습과 코드](https://ryucho7.github.io/smart-city/guide.html#charge) · 충전기 연결, 누적 계량과 통신 복구
- [TransitFlow](https://github.com/Ryucho7/transitflow) · [도시 순환버스 학습과 코드](https://ryucho7.github.io/smart-city/guide.html#transit) · 정류장 도착 예측, 정체와 우회, 증차
- [AccessFlow](https://github.com/Ryucho7/accessflow) · [공연장 입장 학습과 코드](https://ryucho7.github.io/smart-city/guide.html#access) · TicketFlow 예매 확인, 좌석 QR과 중복 입장 방지
- [CrowdFlow](https://github.com/Ryucho7/crowdflow) · [광장 혼잡도 학습과 코드](https://ryucho7.github.io/smart-city/guide.html#crowd) · 관람객 흐름과 매장 주문, 분산 동선 비교

## 연결 범위

- 공개 3D 체험은 기존 주문 장부의 매장, 주문 순번, 금액, 수량과 공장 전력비를 읽습니다. 같은 브라우저의 같은 장부에서만 도시 이력을 공유합니다. 도시 이벤트는 240건, 주문은 500건까지 재생합니다. 동시 쓰기는 Web Locks에서 직전 이력과 버전을 대조합니다. 충돌 시 최신 화면에서 처리 여부부터 확인합니다.
- [본사](https://ryucho7.github.io/?hq=live)는 주차·충전, 입장, 관람객과 배차 상태를 보여 줍니다. 도시 요금은 매장 매출에 더하지 않습니다. 공연 중에는 데이터센터의 정상 게이트웨이에 요청 폭주 예제가 적용됩니다. 산업단지와 공장의 새 수요 제안은 행사 조건으로 전환되며 시작한 생산 지시는 유지됩니다.
- 입장 탭에서 기존 TicketFlow를 열어 같은 탭에서 모의 결제를 완료하면 좌석별 실습 QR을 받을 수 있습니다. 검표 시 TicketFlow의 /api/mine에서 상태와 기한을 다시 조회합니다. 조회에 실패하면 확인 대기로 남기고 사용자가 재검표합니다. 쿠폰 실습창은 TrafficFlow의 접수·발급 건수만 돌려줍니다.
- 시드니의 전용 HTTP API와 Lambda는 이벤트와 숫자 표본을 매 요청마다 재생합니다. 브라우저에서 할당한 좌석 순번만 계산에 쓰고 예매 키, 방문 키, 좌석 원문은 도시 API에 보내지 않습니다. 과거 입력의 영속 보관이나 여러 기기에서의 통합 검표는 제공하지 않습니다.
- 화면의 차량, 인원, 전력과 금액은 모두 합성 실습입니다. 실제 장비 제어, 실제 과금, 현장 안전 판단에 사용하지 않습니다. 3D 인파는 대표 개체를 표시하며 수치는 구역별 계산 결과에서 읽습니다.

## 재현

저장소 루트에서 다음 명령으로 고정 커밋을 준비합니다. Windows PowerShell, Python 3.12 이상, JDK 21, Docker Compose가 필요합니다. D 드라이브를 사용하지 않으면 실행 전 DC_OUT을 쓰기 가능한 절대 경로로 지정합니다.

```powershell
git submodule update --init -- industry smart-factory smart-city
Set-Location smart-city
python publish.py
./실행.ps1
```

스크립트는 배포 ZIP을 만들고 Python 검사를 실행한 뒤 두 Spring Boot 서비스를 빌드합니다. 외부 포트를 열지 않는 일회용 Docker 환경에서 다음 결과를 검사합니다.

| 실습 | 검사 기준 |
| --- | --- |
| Spring Boot · PostgreSQL · Redis | 마지막 자리 16건 경쟁 중 한 건 승인, 같은 출차의 재정산 차단 |
| OCPP 1.6J · WebSocket | 로컬 충전기 재접속 후 같은 계량 두 번에 증가분 1,800Wh와 0Wh |
| Kafka · PostGIS · Redis GEO | 1, 3, 2, 3 순번을 수신해 최신 3 유지, 두 공간 검색 모두 hall |
| Spring Security · Redis | 발권과 검표 권한 분리, 동시 검표 24건 중 한 건 통과 |
| 보행자 격자 이동 | 180명 전원 통과까지 단일 경로 189회, 분산 경로 69회 |

이 서비스들은 로컬 통합 검사용입니다. 공개 AWS의 Python 계산은 다섯 저장소의 규칙과 기존 ForecastFlow 및 EnergyFlow의 계산을 사용합니다. Node.js 22에서 `node live.cjs`로 공개 API의 허용 출처, 성공 결과와 잘못된 입력 거부를 검사할 수 있습니다. 배포 도구는 기본 실행 시 후보 해시만 출력합니다.
