"""실제 내부 어댑터의 동시성, 권한, 메시지 중복 및 위치 순서를 일회용 DB로 검증한다."""
from pathlib import Path as SecretPath
import base64,json,asyncio,time,uuid,os,socket
import redis,psycopg
from urllib.request import Request,urlopen
from urllib.error import HTTPError
from concurrent.futures import ThreadPoolExecutor
from protocol import validate
from geo import verify_geo
from walk import walk


def local_secret(name):
    """Compose에서는 전용 파일을 읽고 기존 단독 실행만 환경 변수를 사용한다."""
    path=SecretPath('/run/secrets') / name
    return path.read_text(encoding='utf-8') if path.is_file() else os.environ[name]


def api(path,payload=None,role=None):
    headers={"Content-Type":"application/json"}
    if role:
        secret=local_secret("ISSUE_PASS" if role=="issuer" else "GATE_PASS")
        headers["Authorization"]="Basic "+base64.b64encode((role+":"+secret).encode()).decode()
    req=Request("http://"+path,None if payload is None else json.dumps(payload).encode(),headers)
    try:
        with urlopen(req,timeout=18) as response:
            return json.load(response)
    except HTTPError as e:
        if e.code in (401,403,409):
            return e.code
        raise


for host in ("parking","access"):
    for _ in range(80):
        try:
            socket.create_connection((host,8080),timeout=1).close()
            break
        except OSError:
            time.sleep(1)
    else:
        raise RuntimeError(host)
db=psycopg.connect(host="db",user="postgres",password=local_secret("SMART_PASS"),autocommit=True)
r=redis.Redis(host="redis")
assert api("parking:8080/free")==1
cars=[dict(id=str(uuid.uuid4()),minute=0,receipts=0) for _ in range(16)]
with ThreadPoolExecutor(8) as pool:
    results=list(pool.map(lambda c:api("parking:8080/enter",c),cars))
assert results.count(409)==15 and api("parking:8080/free")==0
winner=cars[next(i for i,v in enumerate(results) if v!=409)]
assert not api("parking:8080/enter",winner)["created"]
leave=dict(winner,minute=45,receipts=1)
assert api("parking:8080/leave",leave)=={"created":True,"won":500}
assert api("parking:8080/leave",leave)=={"created":False,"won":500}
assert api("parking:8080/free")==1
print("주차 16건 경쟁, 할인과 재정산 방지 통과")
ticket=dict(key=str(uuid.uuid4()))
issue=lambda:api("access:8080/issue",ticket,"issuer")
scan=lambda _:api("access:8080/scan",ticket,"gate")
assert api("access:8080/issue",ticket)==401
assert api("access:8080/issue",ticket,"gate")==403
assert issue() is True and scan(0)==1 and issue() is False
ticket=dict(key=str(uuid.uuid4()))
assert issue() is True
with ThreadPoolExecutor(8) as pool:
    results=list(pool.map(scan,range(24)))
assert results.count(1)==1 and results.count(0)==23
ticket=dict(key=str(uuid.uuid4()))
assert issue() and api("access:8080/cancel",ticket,"issuer")==1 and scan(0)==0
assert 0<r.ttl("ticket:"+ticket["key"])<=900
print("검표 권한, 24건 중 최초 입장 1건, 취소와 만료 유지 통과")
print("OCPP 재접속과 추가 전력량",asyncio.run(validate()))
print("Kafka·PostGIS·Redis GEO 최종 순번과 정류장",verify_geo(db,r))
a,b=walk(180,False),walk(180,True)
assert len(a)>len(b) and a[-1]["passed"]==b[-1]["passed"]==180
print("합성 보행자 180명 직행·분산 이동 단계",len(a),len(b))
