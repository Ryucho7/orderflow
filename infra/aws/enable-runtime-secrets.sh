#!/bin/bash
# 기존 Docker 프로세스는 유지하고 다음 부팅부터 설정 복원이 끝나면 Docker를 시작한다.
set -euo pipefail
case "$1" in order|ticket|six|stream) ;; *) exit 2 ;; esac
umask 022
unit=/etc/systemd/system/flow-secrets.service
drop=/etc/systemd/system/docker.service.d/flow-secrets.conf
test ! -e "$unit" && test ! -e "$drop" || exit 3
install -d -m 755 /etc/systemd/system/docker.service.d
cat > "$unit" <<EOF
[Unit]
Description=Load Flow configuration into volatile storage
Wants=network-online.target
After=network-online.target
Before=docker.service

[Service]
Type=oneshot
RemainAfterExit=yes
UMask=0077
TimeoutStartSec=160
ExecStart=/usr/bin/python3 /usr/local/sbin/flow-secrets $1 load
EOF
cat > "$drop" <<'EOF'
[Unit]
Requires=flow-secrets.service
After=flow-secrets.service
EOF
# Docker 전환 도구가 설치된 기존 앱 서버는 재부팅할 때 전용 파일도 복원한다.
if [[ "$1" != stream && -f /usr/local/sbin/flow-docker-files ]]; then
    install -d -m 755 /etc/systemd/system/flow-secrets.service.d
    printf '[Service]\nExecStartPost=/usr/bin/python3 /usr/local/sbin/flow-docker-files %s files\n' "$1" > /etc/systemd/system/flow-secrets.service.d/docker.conf
fi
systemctl daemon-reload
systemctl start flow-secrets.service
systemctl is-active --quiet flow-secrets.service
systemctl show docker -p Requires --value | grep -qw flow-secrets.service
python3 /usr/local/sbin/flow-secrets "$1" link
python3 /usr/local/sbin/flow-secrets "$1" check
