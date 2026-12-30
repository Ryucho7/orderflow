#!/usr/bin/env bash
# SSM 전용 배포 본문. 서비스와 버킷은 CloudFormation을 만들 때 고정한다.
# GitHub에서는 임의 명령, 디렉터리, 포트, 컨테이너 이름을 전달할 수 없다.
set -euo pipefail
umask 077
cd /opt/flow
case "$flow" in
    orders) app=api ;;
    settlement) app=app ;;
    *) exit 2 ;;
esac
[[ $SSM_Digest =~ ^[a-f0-9]{64}$ && $SSM_Commit =~ ^[a-f0-9]{40}$ ]]
[[ $SSM_Sequence =~ ^[1-9][0-9]{0,9}$ && $SSM_Attempt =~ ^[1-9][0-9]{0,5}$ ]]
key="$flow/$SSM_Sequence-$SSM_Attempt-$SSM_Commit"
export AWS_DEFAULT_REGION=ap-southeast-2 AWS_PAGER=''
tmp=$(mktemp -d /opt/flow/.delivery.XXXXXX)
outcome=REJECTED
# 전체 명령 출력이나 앱 비밀번호 대신 짧은 판정만 돌려준다.
finish() {
    rc=$?
    trap - EXIT
    printf '%s %s\n' "$outcome" "$SSM_Digest" > "$tmp/result"
    aws s3api put-object --bucket "$bucket" --key "results/$key" --body "$tmp/result" >/dev/null || rc=1
    if [[ $outcome == MANUAL_CHECK ]]; then exit "$rc"; fi
    rm -f "$tmp"/{result,new.jar,old.jar,override,before.jar}
    rmdir "$tmp" || true
    exit "$rc"
}
trap finish EXIT
# 두 저장소가 동시에 배포되어도 공유 검증과 재시작은 한 번에 하나만 진행한다.
exec 9>/opt/flow/.delivery.lock
flock -w 720 9
test -f ready
test ! -e .delivery-pending
test -f "$flow/.env"
test ! -L "$flow/compose.override.yaml"
project() {
    docker compose --project-directory "/opt/flow/$flow" -p "ryu07-$flow" "$@"
}
verify() {
    # nginx가 이전 컨테이너 주소를 최대 5초 캐시한다. 재시도는 읽기 전용 조회에 한한다.
    for delay in 0 3 5; do
        sleep "$delay"
        if timeout 25 bash verify.sh >/dev/null 2>&1; then return 0; fi
    done
    return 1
}
activate() {
    project up -d --no-deps --no-build --pull never --force-recreate --wait --wait-timeout 210 "$app" >/dev/null 2>&1
}
jar="$flow/ci.jar"
override="$flow/compose.override.yaml"
if [[ -e "$flow/ci.sequence" ]]; then
    read -r last attempt < "$flow/ci.sequence"
    # 대기 중 이전 실행이 늦게 도착하더라도 새 버전을 되돌리지 않는다.
    (( SSM_Sequence > last || (SSM_Sequence == last && SSM_Attempt > attempt) ))
fi
if [[ -e "$override" || -e "$jar" ]]; then
    grep -qx '# flow-ci-managed' "$override"
    test -f "$jar"
    cp "$override" "$tmp/override"
    ln "$jar" "$tmp/old.jar"
fi
verify
aws s3api get-object --bucket "$bucket" --key "apps/$key.jar" "$tmp/new.jar" >/dev/null
printf '%s  %s\n' "$SSM_Digest" "$tmp/new.jar" | sha256sum --check --status
old=$(project ps -q "$app")
test -n "$old"
# 기존 DB에 새 마이그레이션을 실행하면 JAR만 복구할 수 없다. 변경 시 수동 검토로 분기한다.
docker cp "$old:/app/app.jar" "$tmp/before.jar"
python3 - "$tmp/before.jar" "$tmp/new.jar" <<'PY'
import sys, zipfile
def migrations(path):
    with zipfile.ZipFile(path) as z:
        if z.testzip() or 'META-INF/MANIFEST.MF' not in z.namelist():
            raise ValueError('invalid jar')
        return {n:z.read(n) for n in z.namelist()
                if n.startswith('BOOT-INF/classes/db/migration/') and not n.endswith('/')}
a, b = map(migrations, sys.argv[1:])
if not a or a != b:
    sys.exit('schema review required')
PY
rm -f "$tmp/before.jar"
# 교체 도중 중단되면 다음 자동 실행을 막고, 기존 파일은 서버 안에 남겨 복구한다.
printf '%s %s\n' "$flow" "$tmp" > .delivery-pending
outcome=MANUAL_CHECK
chmod 644 "$tmp/new.jar"
mv "$tmp/new.jar" "$jar"
printf '# flow-ci-managed\nservices:\n  %s:\n    volumes:\n      - ./ci.jar:/app/app.jar:ro\n    labels:\n      io.ryucho7.commit: "%s"\n' "$app" "$SSM_Commit" > "$override"
# 공개 체험 트래픽만 전환한다. 기존 SSM 로컬 포트·DB·Redis는 재배치하지 않는다.
# 새 JAR은 기존 바인드 마운트와 다른 inode라 현재 앱은 전환 전까지 이전 파일을 읽는다.
if [[ $flow == orders ]]; then
    printf '    environment:\n      ORDERFLOW_PLAYGROUND: "true"\n' >> "$override"
    blue=18081; green=19081; internal=8080; probe=/api/v1/playground
else
    blue=18160; green=19160; internal=18160; probe=/api/summary
fi

probe_port() {
    local port=$1
    if [[ $flow == orders ]]; then
        curl --max-time 4 -fsS -H "X-Visit: $(openssl rand -hex 32)" "http://127.0.0.1:$port$probe" |
            python3 -c 'import json,sys;assert json.load(sys.stdin)["orders"]==0'
    else
        curl --max-time 4 -fsS "http://127.0.0.1:$port$probe" |
            python3 -c 'import json,sys;assert sum(r["net"] for r in json.load(sys.stdin))==9470000000'
    fi
}

route() {
    # nginx는 설정 검사 후 새 연결만 넘긴다. 기존 요청이 끝날 때까지 이전 앱을 유지한다.
    local port=$1 tail
    if [[ $flow == orders ]]; then tail=/api/v1/playground; else tail='/api$uri$is_args$args'; fi
    printf 'proxy_pass http://127.0.0.1:%s%s;\n' "$port" "$tail" > "relay/$flow.next" || return 1
    chmod 644 "relay/$flow.next" || return 1
    mv "relay/$flow.next" "relay/$flow.conf" || return 1
    docker exec flow-relay nginx -t -c /etc/nginx/flow/nginx.conf >/dev/null 2>&1 || return 1
    docker exec flow-relay nginx -s reload -c /etc/nginx/flow/nginx.conf || return 1
    sleep 6
}

candidate="flow-$flow-preview"
prepare_green() {
    # 후보의 백그라운드 전송과 배치 실행은 끈다. 주 앱과 동일한 DB를 조회한다.
    project run -d --no-deps --name "$candidate" --publish "127.0.0.1:$green:$internal" \
        -e ORDERFLOW_WORKER_ENABLED=false -e SF_AUTO=false "$app" >/dev/null 2>&1 || return 1
    for step in $(seq 1 65); do
        if probe_port "$green" 2>/dev/null; then
            docker exec "$candidate" sha256sum /app/app.jar | grep -q "^$SSM_Digest " || return 1
            return 0
        fi
        sleep 2
    done
    return 1
}

restore() {
    # DB를 건드리지 않고 직전 파일과 설정만 복구한다.
    if [[ -f "$tmp/old.jar" ]]; then
        mv "$tmp/old.jar" "$jar"
        mv "$tmp/override" "$override"
    else
        rm -f "$jar" "$override"
    fi
}

routed=false
if [[ -e relay/address ]]; then
    if ! prepare_green; then
        # 준비가 안 된 후보에 요청을 보내지 않는다.
        restore
        docker rm -f "$candidate" >/dev/null 2>&1 || true
        if verify; then rm .delivery-pending; outcome=ROLLED_BACK; fi
        exit 1
    fi
    route "$green"
    routed=true
fi
return_to_blue() {
    if [[ $routed == true ]]; then
        probe_port "$blue"
        route "$blue"
        docker rm -f "$candidate" >/dev/null
    fi
}
# 실제 실행 중인 바이트까지 검증한다. 이전 이미지로 기동했을 때의 오판을 방지한다.
running() {
    local id
    id=$(project ps -q "$app") || return 1
    docker exec "$id" sha256sum /app/app.jar | grep -q "^$SSM_Digest "
}
# 후보가 요청을 처리하는 사이 기본 슬롯을 교체한다. 실패하면 복구가 끝날 때까지 후보를 유지한다.
if activate && running && verify && { [[ $routed == false ]] || probe_port "$blue"; }; then
    return_to_blue
    printf '%s %s\n' "$SSM_Sequence" "$SSM_Attempt" > "$flow/ci.sequence"
    rm .delivery-pending
    outcome=VERIFIED
    exit 0
fi
restore
if activate && verify; then
    return_to_blue
    rm .delivery-pending
    outcome=ROLLED_BACK
fi
exit 1
