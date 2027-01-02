#!/bin/bash
# 기존 서버의 남은 사용 시간에만 익명 자료를 처리하고 원본 서비스와 기동 예산을 건드리지 않는다.
set -eu
cd /opt/flow
# 상위 기동 스크립트가 지정한 파일만 사용한다.
test -s "${FLOW_PASSWORD_FILE:?}"
install -d -o streamapp -g streamapp paywork
cp pay.sql paywork/pay.sql
(
 cd paywork
 for attempt in 1 2 3 4; do
   runuser -u streamapp -- java -XX:ActiveProcessorCount=1 -Xmx480m --add-opens=java.base/java.util=ALL-UNNAMED --add-opens=java.base/java.lang=ALL-UNNAMED -cp '/opt/flow/classes:/opt/flow/lib/*' stream.PayPipe >pay.log 2>&1 || true
   sleep 8
 done
) &
python3 pay_agent.py
