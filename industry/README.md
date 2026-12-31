# 3D 산업단지와 상점가

[물류센터](https://ryucho7.github.io/?industry=live) · [독립 예제](https://ryucho7.github.io/industry/) · [학습 가이드](https://ryucho7.github.io/industry/guide.html) · [면접 문답](https://ryucho7.github.io/industry/guide.html?view=qa)

## 한 번 배송해 보기

1. [카페와 식당](https://ryucho7.github.io/)에서 모의 주문을 넣고 산업단지로 이동합니다. 내 주문과 예제는 분리됩니다.
2. 예측에서 매장과 행사 여부를 선택합니다. 내일의 요일은 한국시간 기준입니다. 주문은 잔량에 반영되며 학습 자료는 고정한 합성 데이터입니다.
3. 발주에서 이틀 목표량과 안전 재고를 확인합니다. 미확정이나 지연인 경우 대체 실습은 기존 업체의 취소가 확인된 시점을 가정합니다.
4. 물류센터에서 바코드를 검수하고 운송에서 트럭을 출발시킵니다. 동작 줄이기 설정을 켜면 정차지별로 넘깁니다. 복귀 후 입고를 확인합니다.
5. 본사에서 입고와 사용량을 확인하고 다음 주문 후 추적에서 LOT별 사용 주문을 살펴봅니다. 기초 재고를 먼저 소비합니다. 입고 전 초과 사용은 출처 미확인으로 남습니다.

## 구현과 실행 경계

|저장소|공개 AWS 실습|격리된 로컬 통합 실습|
|---|---|---|
|[ForecastFlow](https://github.com/Ryucho7/forecastflow)|매장·요일·행사 조합 28개의 XGBoost 결과 조회|합성 140일 학습, 이후 28일 MAE와 직전 주 기준 비교|
|[PurchaseFlow](https://github.com/Ryucho7/purchaseflow)|포장 단위와 공급사 응답별 가용량 계산|Quartz와 Spring Batch로 미확정 유지 및 취소 확인 후 대체|
|[WarehouseFlow](https://github.com/Ryucho7/warehouseflow)|FEFO와 가상 스캔 대조, 중복 출고 확인|Spring Boot와 PostgreSQL로 중복 입고, 동시 출고와 롤백|
|[RouteFlow](https://github.com/Ryucho7/routeflow)|고정 도로 두 매장, 회차별 용량과 경로 계산|PostGIS와 OR-Tools로 차량 두 대와 네 지점 배차|
|[TraceFlow](https://github.com/Ryucho7/traceflow)|입고·소비 재생, 회수 주문과 격리량 계산|Neo4j에 합성 관계를 두 번 반영하고 무관한 주문 제외|

시드니의 공용 Python Lambda 한 개가 다섯 저장소의 순수 계산을 실행합니다. HTTP API의 `POST /industry/v1`은 주문당 매장 구분·번호·대상 메뉴 수량, 입고별 두 매장 주문 경계·일자 일련번호·두 품목 중량·대체 여부, 실습 선택지만 받습니다. 주문은 최대 500행, 입고는 40회입니다. 외부 공급사 발주나 실물 배송, 판매 차단, 회수 통보를 수행하지 않습니다.

상점가 주문을 수정하지 않습니다. 확인한 입고는 Web Locks를 지원하고 사이트 저장이 허용된 같은 브라우저의 같은 장부에만 남습니다. 서로 다른 기기에는 입고가 전파되지 않습니다. 다른 탭이 먼저 기록하거나 주문이 달라지면 다시 계산합니다. 저장소를 지우면 입고도 사라집니다. 실제 재고 관리용이 아닙니다.

## 재현 방법

저장소 루트에서 `git submodule update --init -- industry`로 고정 커밋을 받은 뒤 이 폴더에서 실행합니다. Windows PowerShell 7, JDK 21, Python 3.12 이상과 Docker Compose가 필요합니다.

```powershell
# 공개 코드 ZIP과 테스트, 두 Java 앱 빌드, 외부 포트를 열지 않는 일회용 로컬 통합 검증
./실행.ps1
# 소스 구간과 60단계, 고유 질문 120개 검증
python publish.py
# 공개 AWS에 합성 계산만 요청하는 선택 검사. Node.js 22 이상
node live.cjs
```

기본 빌드 위치는 D 드라이브이며 DC_OUT으로 조정할 수 있습니다. Python만 쓸 때는 `python package.py`와 `python verify.py`를 실행합니다. `publish.py 출력경로`로 홈페이지의 industry/lessons.json을 생성합니다. [브라우저 회귀 테스트](https://github.com/Ryucho7/ryucho7.github.io/tree/main/cafe-3d/tests)에서 industry.cjs와 industry-study.cjs에 --live를 붙여 공개본을 검증합니다.

배포 스크립트는 boto3와 개인 실습 프로필을 사용합니다. `python deploy.py --zip 경로`는 후보 해시만 확인하며 실제 갱신은 소유 태그를 확인한 전용 환경의 명시적인 --apply 실행으로 제한합니다.
