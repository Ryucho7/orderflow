"""합성 입고, 동시 출고, 발주 보상, 배차, 재현 학습과 그래프 탐색을 실제 서비스에서 대조한다."""
from pathlib import Path as SecretPath
import os,time,json,uuid,socket
from concurrent.futures import ThreadPoolExecutor
from urllib.request import Request,urlopen
from urllib.error import HTTPError
import psycopg
from solver import solve
from graph import verify
from forecast import model
from train import train


def local_secret(name):
    """Compose에서는 전용 파일을 읽고 기존 단독 실행만 환경 변수를 사용한다."""
    path=SecretPath('/run/secrets') / name
    return path.read_text(encoding='utf-8') if path.is_file() else os.environ[name]


password=local_secret("IND_PASS")
db=psycopg.connect(host="db",user="postgres",password=password,autocommit=True)
one=lambda sql: db.execute(sql).fetchone()[0]


def wait_ready(test):
    for _ in range(60):
        try:
            if test():
                return
        except OSError:
            pass
        time.sleep(1)
    raise RuntimeError("실습 서비스 상태 확인")


def post(path,data):
    """미확정 쓰기 요청은 자동 반복하지 않는다."""
    req=Request("http://warehouse:8080/"+path,json.dumps(data).encode(),{"Content-Type":"application/json"})
    try:
        with urlopen(req,timeout=12) as res:
            return json.load(res)["created"]
    except HTTPError as e:
        if e.code!=409:
            raise
        return "conflict"


def port(host,n):
    with socket.create_connection((host,n),timeout=2):
        return True


wait_ready(lambda:port("warehouse",8080))
wait_ready(lambda:one("select state from demand where id='daily'")=="CONFIRMED")
assert one("select qty from supplier_order where id='daily'")==1000
assert one("select state from demand where id='zero'")=="SKIP"
assert one("select state from demand where id='lost'")=="PENDING"
assert one("select count(*) from supplier_order where id='lost'")==1
db.execute("update demand set reply='CANCEL_ACK' where id='lost'")
wait_ready(lambda:one("select state from demand where id='lost'")=="REPLACED")
assert db.execute("select vendor,status from supplier_order where id='lost' order by vendor").fetchall()==[("backup","CONFIRMED"),("primary","CANCELLED")]
print("Quartz와 Spring Batch 미확정 보류, 취소 확인, 대체 발주 통과",flush=True)
for code,day in [("EXPIRED","2001-01-01"),("SOON","2090-01-01"),("LAST","2091-01-01")]:
    item=dict(barcode=code,expiry=day,qty=500)
    assert post("inbound",item) and post("inbound",item) is False
def order():
    return dict(key=str(uuid.uuid4()),qty=750,scans=["SOON","LAST"])
assert post("ship",{**order(),"scans":["LAST"]})=="conflict"
assert one("select count(*) from outbound")==0
jobs=[order() for _ in range(24)]
with ThreadPoolExecutor(12) as pool:
    results=list(pool.map(lambda body:post("ship",body),jobs))
assert results.count(True)==1 and results.count("conflict")==23
assert post("ship",jobs[results.index(True)]) is False
assert one("select sum(qty) from picks")==750 and one("select remaining from lots where barcode='EXPIRED'")==500
print("오스캔 롤백, 경쟁 24건 중 출고 1건, 재확인 중복 0건 통과",flush=True)
loads=[0,4,3,5,2]
paths,cost=solve(db,loads,8)
assert sorted(x for path in paths for x in path if x)==[1,2,3,4]
assert all(sum(loads[x] for x in p)<=8 for p in paths)
assert solve(db,loads,5) is None
print("PostGIS와 OR-Tools 검증",paths,cost,"m",flush=True)
assert train()==model()
wait_ready(lambda:port("graph",7687))
verify(password)
