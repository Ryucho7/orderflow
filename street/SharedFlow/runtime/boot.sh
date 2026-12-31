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
if ! test -f .env; then
  (umask 077; echo "FLOW_PASSWORD=$(openssl rand -hex 32)" > .env)
fi
set -a
. ./.env
set +a
cp schema.sql work/schema.sql
echo 'FLOW containers'
/usr/local/bin/compose -p stream -f compose.yaml up -d --pull missing broker db temporal
# 독립 프로세스로 운영하여 PayFlow 오류가 기존 주문 분석에 전파되지 않게 한다.
(
  /usr/local/bin/compose -p stream -f compose.yaml up -d --no-deps --pull missing mutex || echo 'FLOW Redis unavailable'
  bash pay.sh
) &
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
