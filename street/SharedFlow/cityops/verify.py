"""합성 POS 2건의 스냅숏에서 CDC로 이행하고 실제 OTLP 추적을 Tempo에서 재조회한다."""
import json
import os
import time
import urllib.request
import urllib.error
from datetime import datetime,timedelta,timezone
import psycopg
from kafka import KafkaConsumer
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import SimpleSpanProcessor
from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter

password=os.environ['JUNE_TEST_PASSWORD']
server='http://127.0.0.1:25486/connectors'
provider=TracerProvider()
provider.add_span_processor(SimpleSpanProcessor(OTLPSpanExporter(endpoint='http://127.0.0.1:25487/v1/traces')))
tracer=provider.get_tracer('june.migration')


def call(url,data=None):
    req=urllib.request.Request(url,json.dumps(data).encode() if data else None,
                               headers={'Content-Type':'application/json','Accept':'application/json'})
    with urllib.request.urlopen(req,timeout=6) as res:
        return json.load(res)


def equal():
    # 양방향 차집합으로 누락·금액 차이를 잡는다.
    return not conn.execute('(TABLE old_sales EXCEPT SELECT id,won FROM new_sales) UNION ALL '
                            '(SELECT id,won FROM new_sales EXCEPT TABLE old_sales)').fetchall()


def drain(total):
    end=time.monotonic()+80
    seen=set()
    while time.monotonic()<end:
        for records in consumer.poll(1000).values():
            for record in records:
                if not record.value:
                    continue
                data=json.loads(record.value)
                event=data.get('payload',data)
                row=event.get('after')
                if not row:
                    continue
                conn.execute('INSERT INTO new_sales VALUES (%s,%s,%s) ON CONFLICT(id) DO UPDATE SET '
                             'won=EXCLUDED.won WHERE new_sales.won<>EXCLUDED.won',(row['id'],row['price'],'KRW'))
                seen.add(row['id'])
        if len(seen)>=total and equal():
            return
    raise RuntimeError('CDC 검증 시간 초과')


with psycopg.connect(host='127.0.0.1',port=25484,user='postgres',dbname='postgres',password=password,autocommit=True) as conn:
    with tracer.start_as_current_span('migration') as root:
        trace_id=format(root.get_span_context().trace_id,'032x')
        conn.execute('CREATE TABLE old_sales(id int PRIMARY KEY,price int);'
                     'INSERT INTO old_sales VALUES(1,4000),(2,8000);'
                     'CREATE TABLE new_sales(id int PRIMARY KEY,won int,currency text);'
                     'CREATE VIEW live AS SELECT * FROM old_sales')
        call(server,{'name':'city84','config':{'connector.class':'io.debezium.connector.postgresql.PostgresConnector',
             'database.hostname':'source','database.port':'5432','database.user':'postgres','database.password':password,
             'database.dbname':'postgres','table.include.list':'public.old_sales','plugin.name':'pgoutput',
             'topic.prefix':'j84','slot.name':'june84','publication.autocreate.mode':'filtered'}})
        with KafkaConsumer('j84.public.old_sales',bootstrap_servers=['127.0.0.1:25485'],group_id=None,
                           auto_offset_reset='earliest',enable_auto_commit=False) as consumer:
            with tracer.start_as_current_span('snapshot'):
                drain(2)
            with tracer.start_as_current_span('catchup'):
                conn.execute('UPDATE old_sales SET price=5000 WHERE id=1; INSERT INTO old_sales VALUES(3,1000)')
                assert not equal()
                drain(2)
            with tracer.start_as_current_span('switch'):
                conn.execute('CREATE OR REPLACE VIEW live AS SELECT id,won AS price FROM new_sales')
                assert conn.execute('SELECT sum(price) FROM live').fetchone()[0]==14000
                conn.execute('CREATE OR REPLACE VIEW live AS SELECT * FROM old_sales')
                assert equal()
                print('snapshot=2 update=1 insert=1 sum=14000 diff=0 cutover=ok rollback=ok',flush=True)
for i in range(20):
    try:
        r=call('http://127.0.0.1:25489/api/traces/'+trace_id)
        if all(k in json.dumps(r) for k in ['migration','snapshot','catchup','switch']):
            print('OTLP 확인',trace_id,call('http://127.0.0.1:25488/api/health')['database'],
                  datetime.now(timezone(timedelta(hours=9))).isoformat(timespec='seconds'))
            break
    except urllib.error.HTTPError:
        pass
    time.sleep(2)
else:
    raise RuntimeError('추적 조회 시간 초과')
