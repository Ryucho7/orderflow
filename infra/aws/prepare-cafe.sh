#!/usr/bin/env bash
# 시드니 단일 실습 서버에서 앱 배포 전에 한 번 실행한다. DB 네트워크는 서로 연결하지 않는다.
set -euo pipefail
cd /opt/flow
umask 077
exec 9>.delivery.lock
flock -w 120 9
test -f ready && test ! -e .delivery-pending
if [[ -e /etc/systemd/system/flow-secrets.service || -L cafe.env ]]; then
    [[ -L cafe.env && -s cafe.env ]] || exit 1
fi
# 같은 환경파일을 두 앱에만 주입한다. 키를 터미널이나 Git에 출력하지 않는다.
if [[ ! -f cafe.env ]]; then
    (set -C; printf 'CAFE_LINK_TOKEN=%s\n' "$(openssl rand -hex 32)" > cafe.env)
fi
grep -Eq '^CAFE_LINK_TOKEN=[0-9a-f]{64}$' cafe.env
if ! docker network inspect flow-cafe >/dev/null 2>&1; then
    docker network create --internal flow-cafe >/dev/null
fi
test "$(docker network inspect -f '{{.Internal}}' flow-cafe)" = true
# Compose 원본은 별도 보관하고 문법과 서비스 구성이 맞을 때만 교체한다.
for group in orders settlement; do
    file=$group/compose.yaml
    if grep -q '^  cafe:$' "$file"; then continue; fi
    test ! -e "$file.pre-cafe"
    python3 - "$file" "$group" <<'PY'
import pathlib,sys
p=pathlib.Path(sys.argv[1])
service='api' if sys.argv[2]=='orders' else 'app'
s=p.read_text()
marker='\n  '+service+':\n'
assert s.count(marker)==1 and 'networks:' not in s and 'env_file:' not in s
extra="""    env_file: ../cafe.env
    networks:
      default: {}
      cafe:
        aliases: [cafe-"""+sys.argv[2]+"""]
"""
p.with_suffix('.next').write_text(s.replace(marker,marker+extra)+"""
networks:
  cafe:
    external: true
    name: flow-cafe
""")
PY
    docker compose --project-directory "$group" -f "$group/compose.next" -f "$group/compose.override.yaml" config --quiet
    cp -p "$file" "$file.pre-cafe"
    mv "$group/compose.next" "$file"
done
# 아래 SQL은 두 앱의 소스에서 복사한 체험용 추가 테이블과 열만 포함한다.
for group in orders settlement; do
    user=settlement
    if [[ "$group" == orders ]]; then user=orderflow; fi
    docker compose --project-directory "$group" -p "ryu07-$group" exec -T db \
        psql -X -v ON_ERROR_STOP=1 -1 -U "$user" -d "$user" -f - < "cafe-$group.sql" >/dev/null
done
echo CAFE_READY
