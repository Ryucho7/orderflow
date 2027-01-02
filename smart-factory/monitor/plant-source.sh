#!/bin/sh
# Grafana 데이터 원본의 YAML 문자열과 달러 기호를 이스케이프한다. 결과는 tmpfs에만 둔다.
set -eu
umask 077
test -s /run/secrets/PLANT_PASS
awk '
NR==FNR { if (FNR>1) exit 2; pw=$0; gsub(/\047/, "\047\047", pw); gsub(/\$/, "$$", pw); next }
/^      password: / { print "      password: \047" pw "\047"; next }
{ print }
' /run/secrets/PLANT_PASS /plant-source.yaml > /etc/grafana/provisioning/datasources/source.yaml
exec /run.sh
