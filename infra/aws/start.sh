#!/usr/bin/env bash
# AWS와 로컬 리허설은 동일한 Compose 설정으로 시작한다. 키는 실행 호스트에서만 만든다.
set -euo pipefail
cd "$(dirname "$0")"
umask 077
# 이전한 서버는 부팅 시 복원한 값만 사용한다. 부러진 링크에 새 키를 쓰지 않는다.
if [[ -e /etc/systemd/system/flow-secrets.service || -L orders/.env || -L settlement/.env ]]; then
    for file in orders/.env settlement/.env cafe.env; do
        [[ -L "$file" && -s "$file" ]] || exit 1
    done
fi
key() { openssl rand -hex 32; }
if [[ ! -e orders/.env ]]; then
    { printf 'DB_PASSWORD=%s\nDEMO_KEY=%s\n' "$(key)" "$(key)"; } > orders/.env
fi
if [[ ! -e settlement/.env ]]; then
    printf 'SF_PASSWORD=%s\n' "$(key)" > settlement/.env
fi
# 프로젝트 이름으로 네트워크와 DB 볼륨을 분리한다. 내려받은 이미지만 사용한다.
for service in orders settlement; do
    docker compose --project-directory "$service" -p "ryu07-$service" up -d --no-build --pull never --wait --wait-timeout 600
done
bash verify.sh
