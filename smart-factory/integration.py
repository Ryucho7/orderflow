"""실제 어댑터를 네트워크 내부에서 대조한다. 응답 유실을 이유로 쓰기를 자동 반복하지 않는다."""
from pathlib import Path as SecretPath
import os,uuid,time,json,socket,base64
from urllib.request import Request,urlopen
from urllib.error import HTTPError
from concurrent.futures import ThreadPoolExecutor
import psycopg
from bridge import pump
from factory import material
from quality import inspect_lot
from maintenance import forest,anomaly
from energy import meter
from train import fit as vision_fit
from fit import fit as forest_fit


def local_secret(name):
    """Compose에서는 전용 파일을 읽고 기존 단독 실행만 환경 변수를 사용한다."""
    path=SecretPath('/run/secrets') / name
    return path.read_text(encoding='utf-8') if path.is_file() else os.environ[name]


pw=local_secret("PLANT_PASS")
db=psycopg.connect(host="db",user="postgres",password=pw,autocommit=True)
for host,port in [("factory",8080),("energy",8080),("grafana",3000),("mqtt",1883)]:
    for i in range(60):
        try:
            socket.create_connection((host,port),timeout=2).close()
            break
        except OSError:
            time.sleep(1)
    else:
        raise RuntimeError(host)


def call(path,payload=None):
    headers={"Content-Type":"application/json"}
    if path.startswith("grafana"):
        headers["Authorization"]="Basic "+base64.b64encode(("admin:"+pw).encode()).decode()
    body=json.dumps(payload).encode() if payload is not None else None
    try:
        with urlopen(Request("http://"+path,body,headers),timeout=15) as response:
            return json.load(response)
    except HTTPError as e:
        if e.code==409:
            return "conflict"
        raise


def key():
    return str(uuid.uuid4())


# 12개의 지시가 같은 버전으로 투입을 요청해도 자재는 한 번만 차감된다.
job=key()
cmd=lambda action,version:dict(key=key(),job=job,line=0,qty=850,version=version,action=action)
send=lambda c:call("factory:8080/command",c)
requests=[cmd("start",0) for _ in range(12)]
with ThreadPoolExecutor(8) as pool:
    responses=list(pool.map(send,requests))
assert responses.count("conflict")==11
winner=requests[next(i for i,r in enumerate(responses) if r!="conflict")]
assert not send(winner)["created"] and send(dict(winner,qty=851))=="conflict"
assert send(cmd("pass",1))=="conflict"
steps="start gap recover fault service resume inspect reject replace pass".split()
for i,act in enumerate(steps[1:],1):
    assert send(cmd(act,i))["created"]
m=material(0,850,steps)
assert db.execute("select phase,raw,scrap,good from work").fetchone()==("ready",m["raw"],m["waste"],m["good"])
assert db.execute("select grams from material where line=0").fetchone()[0]==46000
print("동시 생산 12건 중 1건 승인, 버전과 재생산 수량 일치")
slot=dict(job=job,index=0,hour=13,roast=4000,mill=2600)
put=lambda d:call("energy:8080/slot",d)
res=put(slot)
assert res["created"] and not put(slot)["created"] and put(dict(slot,mill=0))=="conflict"
wh,milli,peak=map(int,res["totals"])
assert (wh,milli,peak)==(1650,346500,6600)
assert meter([850,500],13)["wh"]==wh
db.execute("insert into power values(0,%s,%s,%s)",(wh,peak,milli))
print("Redis 계량 중복과 충돌, 전력 합계 일치")
print("센서 수신 건수와 전체 경과 초",pump(db))
panels=call("grafana:3000/api/dashboards/uid/plant-power")["dashboard"]["panels"]
for panel in panels:
    q=dict(panel["targets"][0],datasource=panel["datasource"])
    result=call("grafana:3000/api/ds/query",dict(queries=[q]))["results"]["A"]
    assert result["frames"][0]["data"]["values"][0]
print("Grafana DB 질의 두 건 확인")
assert vision_fit()["validation"]==64
for line in (0,1):
    for seed in range(100,116):
        assert inspect_lot(line,850,"normal",seed)["held"]==0
        assert inspect_lot(line,850,"defect",seed)["held"]==850
assert forest_fit()["threshold"]==forest()["threshold"]
for values,ref in zip([[62,2,.2],[64,1.9,0],[98,8,4],[97,9,5]],forest()["reference"]):
    assert abs(anomaly(values)-ref)<.00001
print("품질 64개 합성 표본 및 정비 모델 재현 완료")
