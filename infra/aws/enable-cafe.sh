#!/usr/bin/env bash
# 정산 경로는 기존 슬롯 설정을 공유한다. 환불은 기본 주문 앱만 사용하고 실패 시 재전송하지 않는다.
set -euo pipefail
cd /opt/flow
exec 9>.delivery.lock
flock -w 120 9
test -f ready && test ! -e .delivery-pending
file=relay/nginx.conf
if ! grep -q 'location = /statement ' "$file"; then
    test ! -e relay/nginx.before-cafe
    cp -p "$file" relay/nginx.before-cafe
    python3 - <<'PY'
from pathlib import Path
f=Path("relay/nginx.conf")
s=f.read_text()
point='        location = /summary '
assert s.count(point)==1
f.write_text(s.replace(point,"""        # 방문 키는 앱에서 재검사한다. 내부 공급 경로는 열지 않는다.
        location = /statement { include /etc/nginx/flow/settlement.conf; }
        location = /refund {
            limit_except POST { deny all; }
            proxy_pass http://127.0.0.1:18081/api/v1/playground/refund;
        }
"""+point))
PY
    if ! docker exec flow-relay nginx -t -c /etc/nginx/flow/nginx.conf 2>/dev/null ||
       ! docker exec flow-relay nginx -s reload -c /etc/nginx/flow/nginx.conf; then
        cp -p relay/nginx.before-cafe "$file"
        exit 1
    fi
fi
echo CAFE_RELAY_READY
