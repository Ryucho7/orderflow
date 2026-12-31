# 3D 상점가 배달센터

[3D 배달센터 입장](https://ryucho7.github.io/?delivery=live) · [예제 실습](https://ryucho7.github.io/delivery-lab/) · [학습 60단계](https://ryucho7.github.io/delivery-lab/guide.html) · [면접 문답 120개](https://ryucho7.github.io/delivery-lab/guide.html?view=qa)

[IdentityFlow](https://github.com/Ryucho7/identityflow) · [RecommendFlow](https://github.com/Ryucho7/recommendflow) · [FraudFlow](https://github.com/Ryucho7/fraudflow) · [KitchenFlow](https://github.com/Ryucho7/kitchenflow) · [DispatchFlow](https://github.com/Ryucho7/dispatchflow)

## 먼저 해 볼 실습

1. 3D 배달센터에 들어가 **예제 사용**을 선택합니다. 회원을 만료시키면 개인 추천은 인기 순위로 바뀌고 배송 조회는 401로 제한됩니다. 회원 로그인으로 복구합니다.
2. **심사**에서 고액 주문을 추가합니다. 첫 60초 안에 세 건이 있는 카페에 55,000원을 추가하면 금액과 빈도 두 가지 사유가 모두 표시됩니다. 보류된 주문은 조리하지 않습니다.
3. **주방**에서 두 조리대와 한 대 고장 모드를 비교합니다. **배달**에서 응답 만료를 누르면 첫 기사에게 주어진 15초 뒤 다음 후보에게 제안합니다.
4. 103동과 묶음 배송을 선택합니다. 카페의 세 목적지를 101동부터 방문하면 입력 순서보다 1,080m 줄어듭니다. **배송 시작**으로 기사가 매장에서 픽업한 뒤 도착하는 과정을 봅니다. 동작 줄이기 설정에서는 위치 버튼으로 단계별 이동합니다.
5. **내 주문 보기**로 전환합니다. 주문 창에서 직접 주문하거나 추천 탭의 메뉴 담기를 사용합니다. 기존 장바구니가 비어 있을 때만 한 개를 담으며 제출은 원래 화면에서 직접 합니다. 상점가에서 주문한 뒤 센터로 다시 들어가도 됩니다.

## 공개판과 로컬의 차이

공개판은 5개 독립 저장소의 계산 코드를 AWS 시드니의 Python 3.12 Lambda 하나에 묶습니다. HTTP API의 POST /delivery/v1에서 입력마다 독립적으로 다시 계산합니다. 호출 한도는 초당 3회와 순간 12회입니다. 실제 배달 대행, 신원 확인, 실결제 판정, 외부 알림은 수행하지 않습니다. 상점가의 기존 주문 경로와 본사·데이터센터의 계산을 변경하지 않습니다.

선택한 장부의 최근 24건까지 매장 번호, 주문 번호, 발생 밀리초, 금액, 메뉴별 수량 여섯 개만 읽습니다. 수신자, 장부 키, 주소나 실제 GPS는 받지 않습니다. 공개판의 계정과 장애 버튼은 실습용이며 관리 권한을 부여하지 않습니다. 같은 매장 번호에서 가장 최근에 심사를 통과한 주문을 선택하며 묶음은 최대 세 건입니다. 기사는 합성 좌표에서 이동합니다.

| 프로젝트 | 공개 계산 | 로컬 실습 |
|---|---|---|
| IdentityFlow | 체험 역할과 401·403, 만료 시각 | Keycloak 가입과 OIDC 인가 코드, PKCE, 가상 인증기 패스키 등록, 앱 로그아웃 |
| RecommendFlow | 15개 합성 장바구니의 동시 구매 벡터와 최근 열 건의 가중치 | FastAPI와 pgvector 코사인 거리로 매장 메뉴 12개 순위 대조 |
| FraudFlow | 매장별 금액·시간 창·중복 판정 | Java 21 Kafka Streams 상태 저장소와 커밋된 결과 검증 |
| KitchenFlow | 도착·대기·조리대별 힙, 세 가지 정책과 조리대 고장 | 동일 Python 알고리즘의 단위 검사와 실행 예제 |
| DispatchFlow | 기사 신선도와 접근 시간, 재배차, 최대 3곳의 경로 비교 | Redis GEO 후보 검색, PostGIS 반경 검산, Redis 최초 수락 및 가상 GPS WebSocket |

## 로컬에서 재현

Python 3.12 이상과 PowerShell 7, JDK 21, Docker Compose를 준비합니다. Windows 기본 빌드 위치는 D 드라이브입니다. 다른 환경은 Docker에서 공유할 수 있는 절대 경로로 DC_OUT을 지정합니다. 저장소 루트의 새 PowerShell 창에서 실행합니다.

```powershell
git submodule update --init -- delivery-lab
Set-Location delivery-lab
./실행.ps1
```

애플리케이션은 127.0.0.1의 4450 포트, 인증 제공자는 4451 포트에만 바인딩합니다. 브라우저에서는 등록 주소와 같은 http://localhost:4450/ 을 사용합니다. 합성 실습 계정만 사용하세요. 세션 키와 실습 DB 비밀번호는 실행 셸에서 생성합니다. 로컬용 HTTP와 개발 서버 설정을 공개 환경에 그대로 사용하지 마세요.

- `GET /similar/0/0`에서 추천 탐색 결과를 확인합니다. `ws://localhost:4450/positions`는 가상 기사 위치를 12회 전송합니다.
- `docker compose exec -T api python integration.py`는 1만 명 중 500m 후보를 구한 뒤 200건이 같은 제안을 수락할 때 한 명만 확정되는지 검사합니다. 같은 실행에서 Kafka 통과·중복·충돌·보류·지연도 확인합니다. 단일 브로커의 합성 실험이며 운영 처리량 수치로 사용하지 않습니다.
- Chrome과 Node.js, playwright-core가 설치된 환경에서 `node auth.cjs`는 일회성 계정을 만들고 가상 인증기의 패스키 등록과 로그아웃 후 401을 검사합니다. 물리 기기 패스키 로그인은 검사 범위 밖입니다.
- `node live.cjs`는 AWS의 8개 입력·장애 시나리오를 확인합니다. `python package.py`와 `python verify.py`는 실제 배포 ZIP을 대상으로 통합 검증합니다.
- 완료 후 같은 창에서 `docker compose down`으로 종료합니다. 위치와 계정은 실습 중에만 쓰며 새 실습은 새 터미널에서 시작합니다.

## 통합 버전과 배포

서브모듈은 각 저장소의 커밋을 고정합니다. `python publish.py <출력 경로>`는 고정한 Git 원본에서 코드 60구간을 읽어 단계와 문답을 검증하고 홈페이지의 delivery-lab/lessons.json을 생성합니다. 강의 원본은 각 저장소의 학습자료.json입니다.

`python deploy.py --zip <파일>`은 기본으로 해시만 계산합니다. 배포에는 boto3와 소유자의 AWS 실습 프로필이 필요합니다. 명시적인 --apply 시 전용 태그를 검사하고 Lambda, 실행 역할과 HTTP API만 연결합니다. 배포된 함수에는 원장·발송·DB 접근 정책을 추가하지 않습니다. 브라우저 Origin 제한은 로그인 수단이 아닙니다.
