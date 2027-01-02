# 한 테이블의 커밋만 전달한다. HTTP 응답에 포함될 수 있는 설정 원문을 기록하지 않는다.
from pathlib import Path as SecretPath
import json, os, time, urllib.request


def local_secret(name):
    """Compose에서는 전용 파일을 읽고 기존 단독 실행만 환경 변수를 사용한다."""
    path=SecretPath('/run/secrets') / name
    return path.read_text(encoding='utf-8') if path.is_file() else os.environ[name]


url='http://connect:8083/connectors/orders'
config={'connector.class':'io.debezium.connector.postgresql.PostgresConnector',
        'database.hostname':'db','database.port':'5432','database.user':'postgres',
        'database.password':local_secret('DC_PASS'),'database.dbname':'postgres','plugin.name':'pgoutput',
        'topic.prefix':'center','table.include.list':'public.outbox','publication.autocreate.mode':'filtered',
        'transforms':'unwrap','transforms.unwrap.type':'io.debezium.transforms.ExtractNewRecordState'}
for kind in ['key','value']:
    config[kind+'.converter']='org.apache.kafka.connect.json.JsonConverter'
    config[kind+'.converter.schemas.enable']='false'
for attempt in range(90):
    try:
        urllib.request.urlopen('http://connect:8083/',timeout=3).close()
        break
    except OSError:
        time.sleep(2)
req=urllib.request.Request(url+'/config',data=json.dumps(config).encode(),method='PUT',headers={'Content-Type':'application/json'})
urllib.request.urlopen(req,timeout=50).close()
for attempt in range(40):
    time.sleep(2)
    status=json.load(urllib.request.urlopen(url+'/status',timeout=5))
    if status['tasks'] and status['tasks'][0]['state']=='RUNNING':
        print('CDC RUNNING')
        break
else:
    raise SystemExit('CDC 연결 확인 필요')
