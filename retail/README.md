# 스마트 대형마트

[3D 스마트 대형마트](https://ryucho7.github.io/?retail=live) · [장보기 예제](https://ryucho7.github.io/retail/) · [학습 60단계](https://ryucho7.github.io/retail/guide.html) · [면접 문답 120개](https://ryucho7.github.io/retail/guide.html?view=qa)

[마트 구현과 실행](https://github.com/Ryucho7/orderflow/tree/main/retail)에서 상품을 담아 행사 가격을 비교하고 결제와 부분 반품을 실습합니다. 금융센터 잔액, 스마트시티 주차 혜택, 공장 검사, 산업단지 입고와 본사 매대 수량을 같은 브라우저 장부에서 확인할 수 있습니다.

## 다섯 프로젝트

| 독립 저장소 | 주제 | 공개 자료 |
| --- | --- | --- |
| [ProductFlow](https://github.com/Ryucho7/productflow) | 마트 상품 검색, 옵션과 가격표 개정 이력 | [실습](https://ryucho7.github.io/retail/#product) · [학습](https://ryucho7.github.io/retail/guide.html#product) · [면접](https://ryucho7.github.io/retail/guide.html?view=qa#product) |
| [PricingFlow](https://github.com/Ryucho7/pricingflow) | 묶음·회원·마감 할인 비교와 최저가 계산 | [실습](https://ryucho7.github.io/retail/#pricing) · [학습](https://ryucho7.github.io/retail/guide.html#pricing) · [면접](https://ryucho7.github.io/retail/guide.html?view=qa#pricing) |
| [CheckoutFlow](https://github.com/Ryucho7/checkoutflow) | 가상 지갑과 계좌, 포인트 복합결제 및 부분 반품 | [실습](https://ryucho7.github.io/retail/#checkout) · [학습](https://ryucho7.github.io/retail/guide.html#checkout) · [면접](https://ryucho7.github.io/retail/guide.html?view=qa#checkout) |
| [ShelfFlow](https://github.com/Ryucho7/shelfflow) | 매대 재고, 전자가격표, 창고 보충과 발주 | [실습](https://ryucho7.github.io/retail/#shelf) · [학습](https://ryucho7.github.io/retail/guide.html#shelf) · [면접](https://ryucho7.github.io/retail/guide.html?view=qa#shelf) |
| [FreshFlow](https://github.com/Ryucho7/freshflow) | 기한별 출고, 폐기와 LOT 회수 이력 | [실습](https://ryucho7.github.io/retail/#fresh) · [학습](https://ryucho7.github.io/retail/guide.html#fresh) · [면접](https://ryucho7.github.io/retail/guide.html?view=qa#fresh) |

## 3D 체험 순서

1. 상품에서 **행사 상품 8개 담기**를 누릅니다. 흰우유 2개, 순한맛 라면 5봉, 도시락 1팩은 정상가 19,000원에서 1+1과 묶음가, 마감 할인을 거쳐 12,600원이 됩니다.
2. 할인 화면에서 가입하고 계산대에서 포인트 전액을 사용합니다. 새 장부에서는 2,000점과 지갑 10,600원이 쓰입니다. 배송지를 선택하면 영수증에서 DeliveryFlow 지도를 열어 DispatchFlow가 선택한 기사와 진행 단계를 확인할 수 있습니다.
3. **응답 유실 실습**은 승인이 기록된 뒤 화면에서 결과 확인을 보류합니다. 새 결제 대신 영수증을 조회합니다. 별도의 네트워크 오류로 브라우저에 기록하지 못한 요청은 자동 재전송하지 않습니다.
4. 금융센터 지갑과 본사 구매액을 확인합니다. 첫 우유 반품은 남은 한 개가 정상가가 되어 환불액이 0원입니다. 두 번째 반품 후 구매액이 9,600원으로 줄어 다음 출차의 마트 무료 주차 자격은 사라집니다. 기존 출차 금액은 그대로입니다.
5. 신선 구역에서 순한 라면의 2A, 2B를 격리합니다. 미입고 발주를 스마트팩토리에서 검사하고 산업단지에서 입고한 뒤 매대에서 창고 재고를 보충합니다. 같은 단계는 마트 매대 안에서도 실행할 수 있습니다.

## 장부와 실행 범위

- 3D 상점가의 같은 브라우저와 체험 장부에서 열린 창이 변경을 확인합니다. 별도 예제는 메모리만 사용하므로 새로고침하면 초기화됩니다. 실결제, GPS, 실제 배송, 실제 물류 장비 명령은 없습니다.
- AWS 시드니 리전의 전용 HTTP API와 Python 3.12 Lambda가 다섯 저장소의 계산 모듈을 한 번에 실행합니다. 전용 경로는 `POST /retail/v1`입니다. 기존 금융센터와 도시 API는 그대로 둡니다. 마트와 연결되는 경우에만 통합 경로를 사용합니다.
- 주문, 도시, 생산, 입고, 예매 수치는 기존 금융 장부의 숫자 형식으로 전달합니다. 마트 이력에는 금융 이력 길이, 동작, 두 숫자, 한국 요일과 공연 수요 여부만 담습니다. 방문 키와 바코드 검색 원문은 보내지 않습니다. 장부 하나에 금융 이력 1,600건과 마트 동작 300건까지 재생합니다. 브라우저 저장소는 실제 금전 원장용 신뢰 경계가 아닙니다.
- 하나의 잠금으로 금융 원장과 마트 이력의 직전 상태를 대조합니다. 결제 조건과 판매 당시 LOT, 단가, 행사, 회원 적용 여부를 보존합니다. 반품 때 남은 조합을 다시 계산하고 원결제를 역분개한 뒤 잔여 전표를 만듭니다. 정산 완료분도 조정하며 반품 때문에 추가 청구하지 않습니다.
- 매장 주문과 생산비는 기존 원장을 읽습니다. 마트 발주는 매장 원두나 면 재고를 전용하지 않고 마트 전용 LOT로 처리합니다. 기존 수요와 생산 모델을 포장 단위로 환산한 합성 시나리오입니다. 주차 혜택은 매장과 마트 중 큰 혜택 한 가지만 인정합니다. 본사의 추정 이익은 구매액에서 사용 포인트, 판매 원가, 폐기 원가, 수수료를 뺀 값입니다.
- 영업 시계는 18시부터 수동으로 진행합니다. 기한 경과에 따른 폐기량과 반품 폐기까지 포함하는 원장 누적량을 구분합니다.

## 로컬 재현

이 저장소를 서브모듈 포함으로 내려받고 `retail` 디렉터리에서 실행합니다. Python 3.12와 Git으로 배포 코드 및 교재를 검사할 수 있습니다.

```powershell
git submodule update --init --recursive
python package.py
python verify.py
python scenarios.py
python publish.py
```

Java 21, Docker Compose, PowerShell이 있는 환경에서는 `./실행.ps1`로 전체 통합 검사를 수행합니다. 필요한 경우 `DC_OUT` 환경 변수로 쓰기 가능한 빌드 경로를 지정합니다. 매번 별도 Compose 프로젝트와 임시 DB 암호를 만들고 실행한 컨테이너만 종료합니다. 별도 호스트 포트는 열지 않습니다.

| 로컬 어댑터 | 확인하는 결과 |
| --- | --- |
| Spring Boot · PostgreSQL · Elasticsearch | 동일 버전 두 요청 중 하나만 변경하고 뒤늦은 과거 색인 요청을 거절 |
| Redis | 상품 버전, 마감 할인, 회원 여부에 따른 견적 구분 |
| WebSocket · Redis Lua | 같은 전표 16건의 차감 1회, 유실 응답 조회 |
| MQTT · Kafka · PostgreSQL | 관측 순번 1, 3, 2, 3에서 3번의 최초 측정 유지 |
| Spring Batch | 1만 LOT 중 5천 행 폐기, 같은 기준 시간 재실행 0행 |

표의 인프라는 로컬 실습용이며 공개 AWS 경로에서 상시 운영하지 않습니다. 합성 시험 결과로 실제 매장의 처리량이나 가용성을 추정할 수 없습니다.

## 공개판 재현과 확인

- Node.js 22 이상에서 `node live.cjs`로 배포 API의 복합결제와 정산, 부분 반품 및 출차 시점의 할인을 대조합니다. 테스트는 요청마다 합성 이력을 전달하며 기존 사용자의 브라우저 장부에는 접근하지 않습니다.
- [공개 화면 검증](https://github.com/Ryucho7/ryucho7.github.io/tree/main/cafe-3d/tests)은 Chrome과 `playwright-core`를 사용합니다. 사이트 저장소에서 `node cafe-3d/tests/retail.cjs --live`, `node cafe-3d/tests/retail-cross.cjs --live`, `node cafe-3d/tests/retail-study.cjs --live` 순서로 실행합니다.
- `package.py`는 다섯 서브모듈과 상위 프로젝트의 필요한 Python 파일만 모아 ZIP을 만듭니다. `deploy.py --zip 경로`는 후보 해시만 표시합니다. 기존 실습 AWS 프로필과 리소스 소유권을 확인한 뒤 명시적으로 적용할 때에만 배포가 진행됩니다.
