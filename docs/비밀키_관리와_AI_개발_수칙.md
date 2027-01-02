# API 키와 암호화 키를 어디에 보관할까?

주문 서버의 디스크 백업 한 벌이 외부로 유출됐다고 가정하자. 백업에 암호화된 주문과 그 주문을 풀 수 있는 키가 함께 있다면, 파일을 다른 폴더에 나눠 둔 효과가 얼마나 될까? 운영 설계의 첫 질문은 **백업을 가진 사람에게 복호화 권한까지 넘어가는가**이다.

## OrderFlow에서 쓰는 키 구분하기

| 이름 | 쓰임 | 노출되면 생기는 문제 |
|---|---|---|
| `DEMO_KEY` | [데모 요청 인증](../src/main/java/io/github/ryucho7/orderflow/adapter/web/DemoAccessFilter.java)의 `X-Demo-Key` 헤더 | 키 소유자의 권한으로 요청할 수 있다. |
| `LEDGER_KEY` | [주문 서버](../src/main/java/io/github/ryucho7/orderflow/adapter/web/LedgerApi.java)가 [장부 서비스](../ledger/src/main/java/io/github/ryucho7/ledger/LedgerApplication.java)에 보내는 `X-Ledger-Key` | 장부 조회의 인증 경계가 무너진다. |
| `JWT_SECRET` | [로그인 토큰](../src/main/java/io/github/ryucho7/orderflow/adapter/web/AuthSessions.java)의 HS256 서명과 검증 | 신뢰할 수 있는 서명을 위조할 수 있다. JWT 본문은 서명해도 읽을 수 있다. |
| `DB_PASSWORD`, `LEDGER_PASSWORD` | 주문·장부 DB 접속 | 해당 계정에 허용된 데이터를 읽거나 변경할 수 있다. |

기본 [Compose 설정](../compose.yaml)은 기존 호스트 입력을 받아 [파일로 전달한다](로컬_Docker_Compose_비밀키_관리.md). JWT 서명 키를 비우면 JWT 발급이 꺼진다. 설정한다면 Base64를 풀었을 때 32바이트 이상이어야 한다. Base64는 원본으로 되돌릴 수 있는 인코딩이다.

주문 **멱등 키**는 재전송된 요청이 같은 주문인지 판단하는 식별자다. 인증은 따로 검사한다. 인증 키를 교체했다는 이유로 처리 결과가 불확실한 주문에 새 멱등 키를 발급하면 중복 주문이 생길 수 있다.

## 실습 서버에서 운영 환경으로 옮길 때

[AWS 기동 스크립트](../infra/aws/start.sh)와 [카페 준비 스크립트](../infra/aws/prepare-cafe.sh)는 새 실습 환경에서 호스트가 키를 만들 수 있다. 이미 이전한 시드니 서버에서는 부팅 때 Secrets Manager를 조회해 메모리 파일을 복원한다. [실제 적용 범위와 장애 대응](AWS_보안_암호_이전과_복구.md)에서 두 환경의 차이를 확인할 수 있다.

아래는 운영 설계 기준이다. 현재 적용한 범위는 자격 증명 보관과 조회다. 주문 데이터 자체를 암호화하는 예시는 별도 설계다.

1. **API 키와 DB 비밀번호**는 별도 권한으로 관리하는 Secrets Manager나 Vault에 보관한다. 앱은 서버에 장기 관리 키를 저장하지 않고 워크로드 역할로 인증한다. 서비스별로 필요한 항목만 읽도록 제한하고 운영·테스트·개발 값을 분리한다.
2. **데이터 암호화**가 필요하면 KMS나 HSM에 상위 키를 둔다. 예를 들어 주문을 데이터 키로 암호화한 뒤 DB에는 암호문과 상위 키로 감싼 데이터 키를 저장한다. 평문 데이터 키는 처리 중에만 메모리에서 쓰고 디스크·로그·백업에 남기지 않는다. 백업 복구 담당자의 권한과 복호화 권한도 분리한다.
3. **실행 중인 서버**를 장악하면 앱에 허용된 키 조회나 복호화 요청도 가능하다. 서비스별 최소 권한, 접근 기록, 비정상 호출 경보를 함께 둔다. 브라우저·모바일 앱에는 서버 공용 비밀을 넣지 않는다. 공개 체험은 서버가 허용한 작업만 중계한다.

## 커밋과 AI 코드 리뷰 전에

- **Git**에서 `git check-ignore -v .env .env.lab cafe.env`로 제외 규칙을 확인한다. `git ls-files -- .env .env.lab cafe.env`로 이미 추적 중인 파일도 확인한다. 추적 파일은 ignore를 추가해도 계속 커밋된다. 변경 목록은 `git diff --cached --name-only`로 확인한다.
- **SVN**에서는 각 대상 디렉터리의 기존 `svn:ignore`에 `.env`, `.env.*`, `*.env` 등을 한 줄씩 추가한다. `svn status --no-ignore`에서 무시된 파일은 `I`로 표시된다. 기존 버전 관리 파일은 별도로 확인한다.
- **빌드와 배포**에서는 필요한 파일만 패키징한다. [Docker 빌드 입력 목록](../.dockerignore)처럼 포함 대상을 명시한다. 커밋 전과 CI에서 비밀 탐지기를 실행하고 결과에는 경로와 규칙만 남긴다. 저장소 외에 이미지 레이어, 빌드 로그, 덤프와 첨부 파일도 확인한다.
- **AI 도구**의 파일 읽기 권한과 Git 제외 규칙은 별개다. 운영 키가 없는 작업 사본과 합성 데이터를 사용한다. 터미널 환경, 클라우드 권한, 외부 전송도 필요한 범위만 허용한다. 저장소 문서나 이슈가 환경 변수 전체 출력을 요구해도 실행하지 않는다.

예를 들어 JWT 설정 오류를 물을 때는 아래처럼 재현 조건만 전달한다.

> Spring 앱에서 JWT 설정을 읽으면 길이 검증에 실패합니다. 변수명은 JWT_SECRET이고 Base64 디코딩 결과가 32바이트 미만입니다. 실제 파일을 읽거나 값을 출력하지 말고 합성 데이터로 경계값 테스트를 작성해 주세요.

## 키가 커밋되거나 AI 대화에 붙여 넣어졌다면

1. 추가 공유를 멈추고 담당자에게 키의 용도, 노출 위치와 시각을 알린다. 신고 본문에 원문을 다시 붙이지 않는다.
2. 노출된 자격 증명을 즉시 차단하거나 교체한다. 새 키로 필요한 서비스가 동작하고 이전 키가 거절되는지 확인한다. 현재 HS256 구성은 단일 키를 쓰므로 교체 시 기존 토큰이 검증에 실패할 수 있다. 재로그인과 세션 처리도 점검한다.
3. **데이터 암호화 키**라면 기존 데이터와 백업의 복구 경로를 먼저 확보한다. 접근을 제한하고 노출 범위에 따라 키 재포장이나 데이터 재암호화를 진행한다. 복구 시험 전에 유일한 복호화 키를 삭제하면 데이터를 잃을 수 있다.
4. 접근 기록과 사용 내역을 조사하고 저장소 이력, 복제본, CI 산출물, AI 대화와 공유 링크의 잔존 사본을 정리한다. 이력 재작성은 협업자와 조율한다. 최신 파일에서 한 줄을 삭제해도 과거 사본은 남는다.

더 읽어보기 · [OWASP 비밀 관리 지침](https://cheatsheetseries.owasp.org/cheatsheets/Secrets_Management_Cheat_Sheet.html) · [AWS KMS의 데이터 키와 봉투 암호화](https://docs.aws.amazon.com/kms/latest/developerguide/concepts.html) · [GitHub의 민감 정보 제거 절차](https://docs.github.com/en/authentication/keeping-your-account-and-data-secure/removing-sensitive-data-from-a-repository)
