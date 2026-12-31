#!/bin/bash
# 최초 설치 중에도 종료 시간이 보장되도록 서비스와 별개로 타이머를 설정한다.
set -eu
trap 'echo FLOW-install-failed-$LINENO; systemctl --no-block poweroff' ERR
systemd-run --unit=flow-install-limit --on-active=31m /usr/bin/systemctl poweroff
echo 'FLOW packages'
dnf install -q -y docker java-21-amazon-corretto-headless
systemctl enable --now docker
curl --retry 2 -fsSL --max-time 90 https://github.com/docker/compose/releases/download/v2.39.4/docker-compose-linux-x86_64 -o /usr/local/bin/compose
echo '7af95166a730b87e172d4fc9aefea8725d3c6c7327d59149267b452114ddb7d4  /usr/local/bin/compose' | sha256sum -c -
chmod 755 /usr/local/bin/compose
mkdir -p /opt/flow
cat >/etc/systemd/system/flow.service <<'UNIT'
[Unit]
Description=Flow stream worker
Wants=network-online.target docker.service
After=network-online.target docker.service
[Service]
Environment=BUCKET=__BUCKET__
ExecStart=/bin/bash -ec 'aws s3 cp "s3://__BUCKET__/boot.sh" /opt/flow/boot.sh --region ap-southeast-2 --only-show-errors && exec bash /opt/flow/boot.sh'
RuntimeMaxSec=1840
TimeoutStopSec=12
ExecStopPost=/usr/bin/systemctl --no-block poweroff
StandardOutput=journal+console
StandardError=journal+console
[Install]
WantedBy=multi-user.target
UNIT
systemctl daemon-reload
systemctl enable --now flow
echo 'FLOW service ready'
