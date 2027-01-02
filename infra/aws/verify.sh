#!/usr/bin/env bash
# 조회만 수행한다. 주문 생성과 승인은 재기동이나 상태 점검에 포함하지 않는다.
set -euo pipefail
cd "$(dirname "$0")"
# 키를 명령행 인수나 점검 로그에 남기지 않고 curl 표준 입력으로 전달한다.
sed -n 's/^DEMO_KEY=\(.*\)$/header = "X-Demo-Key: \1"/p' orders/.env |
  curl -fsS -K - "http://127.0.0.1:${ORDERFLOW_PORT:-18081}/api/v1/sales?date=2000-01-01" |
  python3 -c 'import sys,json; assert json.load(sys.stdin)==[]'
curl -fsS "http://127.0.0.1:${SF_PORT:-18160}/api/summary" |
  python3 -c 'import sys,json; rows=json.load(sys.stdin); assert sum(r["net"] for r in rows)==9470000000 and sum(r["line_count"] for r in rows)==1010000'
echo 'ORDERS_OK SETTLEMENT_OK'
