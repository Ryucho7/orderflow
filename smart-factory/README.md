# 스마트팩토리와 3D 상점가

[생산실 입장](https://ryucho7.github.io/?factory=live) · [독립 예제](https://ryucho7.github.io/smart-factory/) · [60단계 학습](https://ryucho7.github.io/smart-factory/guide.html) · [면접 문답 120개](https://ryucho7.github.io/smart-factory/guide.html?view=qa)

## 주문부터 입고까지

1. 같은 브라우저의 탭에서 [본사](https://ryucho7.github.io/?hq=live)와 [매장](https://ryucho7.github.io/)을 열고 모의 주문을 넣습니다. 본사의 생산실 입장이나 산업단지 입구의 스마트팩토리를 선택합니다.
2. 기본 또는 행사 수요와 전력 탭의 시작 시각을 선택합니다. 원두·면을 함께 지시하며 선택한 라인에서 검사와 고장을 실습합니다. 발주량이 없으면 예제로 시작합니다.
3. 생산 시작 후 다른 탭의 주문을 바꿔 봅니다. 지시량은 고정되고 매장 잔량과 발주 제안은 갱신됩니다. 새로 시작할 때 이미 기록된 과거 주문은 중복 반영하지 않습니다.
4. 센서 끊김 → 누락 복구, 과열·진동 발생 → 정비 수행 → 재가동을 시험합니다. 예비 설비는 모의 전력을 20% 더 사용합니다.
5. 검사로 이동 → 불량 표본 투입 후 물류센터의 보류와 본사 격리량을 확인합니다. 격리 후 재생산 → 검사 통과·포장 → 물류센터에서 출고를 선택합니다.
6. 바코드 검수·포장 후 트럭 배송과 입고 확인까지 마쳐야 매장 재고가 늘어납니다. 입고 차수의 B 또는 P LOT를 산업단지의 추적 탭에서 확인합니다. 입고 이전 판매에 미래 LOT를 소급 배정하지 않습니다.

## 구현 범위

|독립 저장소|공개 AWS 계산|격리된 로컬 통합 검증|
|---|---|---|
|[FactoryFlow](https://github.com/Ryucho7/factoryflow)|상태 전이, 투입·격리·감량·양품 수지|Spring Boot, PostgreSQL 행 잠금과 버전 충돌, 동시 지시 12건|
|[SensorFlow](https://github.com/Ryucho7/sensorflow)|온도·진동·습도·압력 합성 구간과 재전송|MQTT QoS 1 → Kafka → TimescaleDB, 고유 순번 3000개와 중복 1개|
|[QualityFlow](https://github.com/Ryucho7/qualityflow)|24×24 원두·면 영상과 학습된 선형 분류기 추론|OpenCV 전처리, PyTorch 학습, 별도 합성 영상 64개|
|[MaintenanceFlow](https://github.com/Ryucho7/maintenanceflow)|격리 트리 32개 순회와 정비 판단|scikit-learn Isolation Forest와 기준 점수 대조|
|[EnergyFlow](https://github.com/Ryucho7/energyflow)|15분 모의 전력량, 시간대별 비용과 예상 목표 단가|Spring Boot, Redis Lua, PostgreSQL 복사와 Grafana 패널 2개 질의|

AWS 시드니의 전용 HTTP API와 Python Lambda 한 개에 다섯 프로젝트의 계산 코드와 모델을 함께 배포합니다. POST /smart-factory/v1은 기존 산업단지 계산을 동일한 커밋에서 가져와 실행합니다. 외부 주문·설비·결제 시스템에 쓰지 않습니다. 고장 위험 점수는 고장 확률이 아니며 모든 데이터와 전력 단가는 실습용입니다. 합성 검증을 현장 품질이나 처리량 보장으로 해석할 수 없습니다.

공장과 물류센터는 같은 숫자 원장과 장부 버전을 대조합니다. 주문 표본은 매장 구분, 주문 번호, 대상 메뉴 수량만 포함합니다. 생산 작업과 입고 내역은 Web Locks와 사이트 저장이 허용된 같은 브라우저의 같은 체험 장부에서만 실시간으로 공유됩니다. 별도 기기에는 전파되지 않습니다. 기존 입고 배열의 의미와 발주 경로를 유지하며 현재 차수에 생산을 시작한 경우에만 공장 경로로 출하합니다. 장부당 최대 주문 500건, 입고 40회입니다.

## 직접 검증

저장소 루트에서 `git submodule update --init -- industry smart-factory`를 실행한 뒤 이 폴더로 이동합니다. 각 저장소의 README에는 독립 Python 예제와 실제 코드 구간이 있습니다.

```powershell
# Python 3.12 이상에서 배포 ZIP, 공정 회귀와 문답을 확인한다.
python package.py
python verify.py
python publish.py
# PowerShell 7, Java 21, Docker Compose에서 별도 네트워크로 통합 검증한다.
./실행.ps1
# Node.js 22 이상에서 공개 계산 경로에 합성 입력만 전송한다.
node live.cjs
```

실행 스크립트는 전용 프로젝트 이름과 임시 비밀번호를 사용합니다. 빌드 위치는 DC_OUT으로 조정합니다. 검증 후 해당 실습 컨테이너와 네트워크를 종료합니다. Docker의 내부 서버와 Grafana는 호스트 포트를 열지 않습니다. 재현용 원고는 `python publish.py 출력경로`로 생성합니다. 배포 도구의 --zip 옵션은 후보 해시를 표시하며 --apply는 소유 태그를 확인한 개인 AWS 실습 환경에서만 사용합니다.

[3D 페이지 검증](https://github.com/Ryucho7/ryucho7.github.io/tree/main/cafe-3d/tests)의 factory.cjs와 factory-study.cjs를 --live로 실행하면 실제 공개 화면과 문답을 확인합니다.
