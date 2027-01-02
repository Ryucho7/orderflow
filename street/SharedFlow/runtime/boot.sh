#!/bin/bash
# 전용 EC2의 매 부팅에서 실행한다. 실패해도 systemd가 정지하므로 무인 과금을 방지한다.
set -eu
cd /opt/flow
echo 'FLOW downloading'
aws s3 cp "s3://$BUCKET/runtime.zip" runtime.zip --region ap-southeast-2 --only-show-errors
python3 -m zipfile -e runtime.zip .
if ! test -e lib/.done; then
  aws s3 cp "s3://$BUCKET/libs.zip" libs.zip --region ap-southeast-2 --only-show-errors
  sha256sum -c libs.sha256
  python3 -m zipfile -e libs.zip lib
  touch lib/.done
fi
if ! id streamapp >/dev/null 2>&1; then useradd --system --shell /sbin/nologin streamapp; fi
install -d -o streamapp -g streamapp work
# 이전한 노드에서 복원이 실패하면 새 비밀번호로 기존 DB를 열지 않는다.
if test -e /etc/systemd/system/flow-secrets.service || test -L .env; then
  test -L .env && test -s .env || exit 1
  systemctl is-active --quiet flow-secrets.service
elif ! test -f .env; then
  (umask 077; echo "FLOW_PASSWORD=$(openssl rand -hex 32)" > .env)
fi
# 셸로 설정 파일을 실행하지 않는다. 서버의 JVM 두 개는 같은 전용 읽기 파일만 사용한다.
install -d -m 0710 -o root -g streamapp /run/flow-worker
export FLOW_PASSWORD_FILE=/run/flow-worker/db
grep -Eq '^FLOW_PASSWORD=[a-f0-9]{64}$' .env
test "$(wc -l < .env)" -eq 1
(umask 077; cut -d= -f2 .env > "$FLOW_PASSWORD_FILE")
chown streamapp:streamapp "$FLOW_PASSWORD_FILE"
chmod 0400 "$FLOW_PASSWORD_FILE"
cp schema.sql work/schema.sql
echo 'FLOW containers'
files=(-f compose.yaml)
if ! docker volume inspect stream_data >/dev/null 2>&1; then
  # 이전한 서버에서 볼륨이 사라졌다면 새 장부를 자동 생성하지 않는다.
  test ! -L .env || exit 1
  install -m 0444 /run/flow-worker/db /run/flow-worker/initial
  cat >/run/flow-worker/init.yaml <<'YAML'
services:
  db:
    environment:
      POSTGRES_PASSWORD_FILE: /run/initial-password
    volumes:
      - /run/flow-worker/initial:/run/initial-password:ro
YAML
  files+=(-f /run/flow-worker/init.yaml)
fi
/usr/local/bin/compose -p stream "${files[@]}" up -d --pull missing broker db temporal
# 독립 프로세스로 운영하여 PayFlow 오류가 기존 주문 분석에 전파되지 않게 한다.
/usr/local/bin/compose -p stream -f compose.yaml up -d --no-deps --pull missing mutex || echo 'FLOW Redis unavailable'
bash pay.sh &
# 원문과 비교하되 콘솔에는 검사 개수만 남긴다. 중지된 컨테이너도 검사한다.
python3 - <<'PY'
import subprocess as s, pathlib
key=pathlib.Path('/run/flow-worker/db').read_bytes().strip()
ids=s.check_output(['docker','ps','-aq']).split()
if not key or key in s.check_output(['docker','inspect',*ids]):
    raise RuntimeError('Docker configuration check failed')
print('FLOW_INSPECT_CLEAN',len(ids))
PY
echo 'FLOW JVM'
(
  cd work
  while true; do
    # 로그는 장부나 자격 증명을 전송하지 않고 클래스·오류 종류만 점검한다.
    runuser -u streamapp -- java -XX:ActiveProcessorCount=2 -Xmx1152m --add-opens=java.base/java.util=ALL-UNNAMED \
      --add-opens=java.base/java.lang=ALL-UNNAMED -cp '/opt/flow/classes:/opt/flow/lib/*' stream.StreamLab >java.log 2>&1 || true
    grep -E '^(Caused by: |Exception in thread |[a-zA-Z0-9.]+Exception:)' java.log | cut -d: -f1,2 | head -4 || true
    echo 'FLOW JVM retry'
    sleep 5
  done
) &
python3 -u agent.py
/usr/local/bin/compose -p stream -f compose.yaml stop -t 6 || true
