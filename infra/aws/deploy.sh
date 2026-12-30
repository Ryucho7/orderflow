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
# 실제 실행 중인 바이트까지 검증한다. 이전 이미지로 기동했을 때의 오판을 방지한다.
running() {
    local id
    id=$(project ps -q "$app") || return 1
    docker exec "$id" sha256sum /app/app.jar | grep -q "^$SSM_Digest "
}
if activate && running && verify; then
    printf '%s %s\n' "$SSM_Sequence" "$SSM_Attempt" > "$flow/ci.sequence"
    rm .delivery-pending
    outcome=VERIFIED
    exit 0
fi
# 첫 배포 실패 시 초기 이미지로, 이후 실패 시 직전 마운트로 돌린다. DB·볼륨은 유지한다.
if [[ -f "$tmp/old.jar" ]]; then
    mv "$tmp/old.jar" "$jar"
    mv "$tmp/override" "$override"
else
    rm -f "$jar" "$override"
fi
if activate && verify; then
    rm .delivery-pending
    outcome=ROLLED_BACK
fi
exit 1
