# 로컬 Docker Compose 비밀키 관리

기존 실행 명령과 .env, .env.lab, --env-file의 변수 이름을 유지한다. 호스트에서 읽는 설정과 컨테이너에 기록되는 환경을 분리했다. Docker Compose v5.6.0과 Linux 컨테이너에서 확인했다.

## 기존 데모에 적용하기

1. 기존 설정 파일을 보관하고 중요한 DB를 백업한다. 이전 앱과 새 앱을 같은 DB에 동시에 연결하지 않는다.
2. 기본 데모는 기존 프로젝트 디렉터리에서 아래 명령으로 교체한다. 확장 실습은 기존 프로젝트 이름과 두 Compose 파일을 모두 사용한다. 두 예시 중 사용하는 구성만 실행한다.

```powershell
# 기본 데모
docker compose up -d --build --force-recreate --wait --wait-timeout 120

# 독립된 확장 실습
docker compose -p orderflow-lab --env-file .env.lab -f compose.yaml -f compose.lab.yaml up -d --build --force-recreate --wait --wait-timeout 240
```

3. 기본 데모는 기존 매출 조회로 확인한다. 다른 프로젝트는 각 프로젝트의 실행 가이드를 따른다. 서브모듈을 쓰는 구성은 배포한 커밋에 맞춘 뒤 연동 앱도 다시 빌드한다.
4. 기존 키가 들어 있는 컨테이너는 중지한 상태에도 설정이 남는다. 위 명령은 지정한 프로젝트 서비스만 교체한다. 복구용 컨테이너와 별도 프로젝트의 삭제는 데이터와 복구 경로를 검토한 뒤 결정한다. 볼륨 삭제 옵션은 사용하지 않는다. tmpfs를 쓰는 일회용 실습 DB는 컨테이너 종료 시 초기화된다.

일상적인 실행은 기존 명령을 사용한다. **키 원문만 바꾸면 Compose가 설정 변경을 감지하지 못할 수 있다.** 키를 교체할 때는 해당 소비자를 다시 생성한다. DB의 초기 암호 파일을 바꿔도 이미 만든 DB 계정의 암호가 바뀌지 않는다. DB와 클라이언트의 변경 시점, 이전 키 거절, 기존 데이터 조회를 함께 점검한다.

## 컨테이너에 전달하는 내용

- PostgreSQL은 POSTGRES_PASSWORD_FILE로 초기 암호를 받는다. Spring Boot는 configtree에서 필요한 파일만 읽는다. JWT와 역할 키 미설정 시 기존 비활성 동작을 유지한다.
- 상점가 Java 앱은 읽기 전용 루트 파일 시스템을 유지한다. 네트워크가 없는 도우미가 앱별 tmpfs에 필요한 파일을 나눠 쓰고 각 앱이 읽기 전용으로 연결한다. 도우미도 키를 읽으므로 접근을 제한한다.
- Python과 별도 JVM 소비자는 파일을 읽는다. 기존에 직접 프로세스를 실행하던 사용자를 위해 파일이 없을 때 기존 환경 변수 입력 경로를 유지한다.
- Grafana는 파일 제공자를 사용한다. RabbitMQ와 Neo4j는 기동 시 이미지가 읽는 설정을 tmpfs에 작성한다. ClickHouse는 암호 파일 경로를 받는다.

## 무엇을 확인했나

```powershell
# Docker Compose로 합성 설정만 검사한다. 컨테이너를 기동하지 않는다.
python scripts/test_compose_secrets.py
```

필수값 누락, 선택 키 생략, 기본과 확장 설정의 병합, 장부 권한 분리와 렌더링 결과에 합성 키가 포함되는지 검사한다. 기본 데모의 역할별 401·403·404 응답과 주문 재시도, 확장 실습의 집계 중지와 복구, 상점가의 두 매장과 운영 실습 조회도 격리 환경에서 확인했다.

**보호 범위는 Docker 컨테이너 설정의 환경 변수에서 원문을 제거하는 것**이다. 로컬 Compose의 환경 원본 시크릿은 엔진과 버전에 따라 컨테이너 쓰기 계층에 파일로 남는다. 실제로 이 PC의 검사에서 파일 생성이 관찰됐다. 호스트 .env, Docker 제어 권한, 프로세스 메모리, 백업과 내보내기 파일을 계속 보호한다. 비밀값이 포함될 수 있는 환경 전체 출력이나 파일 원문을 AI·이슈·CI 로그에 붙이지 않는다. 로컬에는 합성 키만 사용한다.

[Docker Compose 시크릿](https://docs.docker.com/reference/compose-file/secrets/) · [Spring Boot 외부 설정](https://docs.spring.io/spring-boot/reference/features/external-config.html) · [AWS 적용 범위](AWS_보안_암호_이전과_복구.md)
