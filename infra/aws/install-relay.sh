#!/usr/bin/env bash
# 07 실습 서버에 최초 한 번만 설치한다. 외부 공개 주소는 API Gateway가 관리한다.
set -euo pipefail
umask 077
cd /opt/flow
exec 9>.delivery.lock
flock -w 420 9
test -f ready && test ! -e .delivery-pending || exit 2
test ! -e relay
# 별도 스키마만 만든다. 기존 Flyway 이력이나 과거 주문 데이터는 변경하지 않는다.
docker compose --project-directory orders -p ryu07-orders exec -T db psql -v ON_ERROR_STOP=1 -U orderflow -d orderflow < playground.sql >/dev/null
mkdir -m 755 relay
cat > relay/nginx.conf <<'EOF'
# 요청 본문과 방문 키, URL은 기록하지 않는다. 허용한 사설 경로만 중계한다.
worker_processes 1;
pid /tmp/flow.pid;
error_log /dev/stderr crit;
events { worker_connections 256; }
http {
    access_log off;
    client_body_temp_path /tmp/body;
    proxy_temp_path /tmp/proxy;
    fastcgi_temp_path /tmp/fastcgi;
    uwsgi_temp_path /tmp/uwsgi;
    scgi_temp_path /tmp/scgi;
    limit_req_zone $server_name zone=flow:1m rate=12r/s;
    server {
        listen PRIVATE_IP:18090;
        server_name flow-demo;
        client_max_body_size 512;
        proxy_connect_timeout 1s;
        proxy_read_timeout 4s;
        proxy_next_upstream off;
        limit_req zone=flow burst=12 nodelay;
        limit_req_status 429;
        location = /order { include /etc/nginx/flow/orders.conf; }
        location = /summary { limit_except GET { deny all; } include /etc/nginx/flow/settlement.conf; }
        location = /issues { limit_except GET { deny all; } include /etc/nginx/flow/settlement.conf; }
        location / { return 404; }
    }
}
EOF
[[ $1 =~ ^10\.72\.0\.[0-9]+$ ]]
echo "$1" > relay/address
sed -i "s/PRIVATE_IP/$1/" relay/nginx.conf
echo 'proxy_pass http://127.0.0.1:18081/api/v1/playground;' > relay/orders.conf
echo 'proxy_pass http://127.0.0.1:18160/api$uri$is_args$args;' > relay/settlement.conf
chmod 644 relay/*.conf
# 체험 기능은 기존 서비스의 실습용 배포에서만 명시적으로 활성화한다.
grep -q '^# flow-ci-managed' orders/compose.override.yaml
sed -i '/^  api:$/a\    environment:\n      ORDERFLOW_PLAYGROUND: "true"' orders/compose.override.yaml
docker compose --project-directory orders -p ryu07-orders up -d --no-deps --no-build --pull never --wait --wait-timeout 180 api >/dev/null 2>&1
docker run -d --name flow-relay --restart unless-stopped --network host --user 101:101 --cap-drop ALL \
    --security-opt no-new-privileges --read-only --tmpfs /tmp:rw,noexec,nosuid,size=12m \
    -v /opt/flow/relay:/etc/nginx/flow:ro --entrypoint nginx nginx:alpine \
    -c /etc/nginx/flow/nginx.conf -g 'daemon off;' >/dev/null
sleep 6
bash verify.sh
curl -fsS -H "X-Visit: $(openssl rand -hex 32)" "http://$1:18090/order" >/dev/null
curl -fsS "http://$1:18090/summary" >/dev/null
echo RELAY_READY
