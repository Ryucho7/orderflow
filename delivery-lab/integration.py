"""전용 실습망 안에서만 합성 좌표, 추천 유사도, 중복 차단을 검증한다."""
import json, uuid, time
from concurrent.futures import ThreadPoolExecutor
from confluent_kafka import Consumer, Producer, TopicPartition, OFFSET_BEGINNING
from fastapi.testclient import TestClient
from geo import cache, nearby, accept
from lab import app

key=uuid.uuid4().hex
api=TestClient(app)
assert api.post("/simulate",json={}).status_code==401
for shop in range(2):
    for i in range(6):
        result=api.get(f"/similar/{shop}/{i}").json()
        assert result["neighbors"]==result["expected"], result
print("회원 제한과 12개 메뉴 벡터 순위 대조 통과",flush=True)
with api.websocket_connect("/positions") as ws:
    meters=[ws.receive_json()["near"][0][1] for _ in range(12)]
    assert meters[-1]<meters[0]
print("WebSocket 위치 12회",meters[0],meters[-1],flush=True)
try:
    start=time.monotonic()
    for batch in range(10):
        cache.geoadd(key,[item for i in range(1000) for item in
                           (127+(i%100)*.0001,37.5+(i//100+batch*10)*.0001,str(batch*1000+i))])
    hits=nearby(key,127,37.5,500)
    assert 0<len(hits)<10000
    with ThreadPoolExecutor(32) as pool:
        assert sum(pool.map(lambda n: accept(key,str(n)),range(200)))==1
    print("가상 기사 10000명, 500m 후보",len(hits),"동시 수락 요청 200건 중 1명",round(time.monotonic()-start,2),"초",flush=True)
finally:
    cache.delete(key,"accepted:"+key)
# 워커가 커밋한 출력만 소비한다. 과거 테스트와 현재 실행은 임의의 매장 키로 구분한다.
cfg={"bootstrap.servers":"broker:9092"}
consumer=Consumer({**cfg,"group.id":key,"isolation.level":"read_committed","enable.auto.commit":False})
consumer.assign([TopicPartition("decisions",0,OFFSET_BEGINNING)])
producer=Producer(cfg)
for row in ["1,0,10","1,0,10","1,0,20","2,5,10","3,10,10","4,15,10","5,60020,55000","6,25,10"]:
    producer.produce("orders",key=key,value=row)
assert producer.flush(10)==0
result=[]
deadline=time.monotonic()+50
while len(result)<8 and time.monotonic()<deadline:
    msg=consumer.poll(1)
    if msg is not None and not msg.error() and msg.key().decode()==key:
        result.append(msg.value().decode())
consumer.close()
assert result==["PASS","DUPLICATE","CONFLICT","PASS","PASS","REVIEW","REVIEW","LATE_REVIEW"],result
print("Kafka Streams 검토 결과",result)
