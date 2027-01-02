"""매번 비어 있는 테스트망에서 원장의 이중 기록과 장애 복구, 대사를 확인한다."""
from pathlib import Path as SecretPath
from concurrent.futures import ThreadPoolExecutor
import json,time,os,uuid,urllib.request,urllib.error
import redis,psycopg
from atomic import verify
from relay import replay
from risk import classify
from clearing import fee


def local_secret(name):
    """Compose에서는 전용 파일을 읽고 기존 단독 실행만 환경 변수를 사용한다."""
    path=SecretPath('/run/secrets') / name
    return path.read_text(encoding='utf-8') if path.is_file() else os.environ[name]


def api(body=None):
    """연결 오류를 승인이나 거절로 바꾸지 않는다."""
    url="http://bank:8080/"+("move" if body else "balances")
    req=urllib.request.Request(url,data=json.dumps(body).encode() if body else None,
                               headers={"Content-Type":"application/json"})
    try:
        with urllib.request.urlopen(req,timeout=12) as r:
            return json.load(r)
    except urllib.error.HTTPError as e:
        if e.code==409:
            return "conflict"
        raise


def tx(src,dst,amount):
    return dict(id=str(uuid.uuid4()),src=src,dst=dst,amount=amount)


db=psycopg.connect(host="db",user="postgres",password=local_secret("FIN_PASS"),autocommit=True)
for _ in range(50):
    try:
        before=api()
        break
    except (OSError,urllib.error.URLError):
        time.sleep(1)
else:
    raise RuntimeError("은행 기동 확인 필요")
assert before==[10000,0,50000,50000]
with ThreadPoolExecutor(8) as pool:
    contenders=[tx(1,2,10000) for i in range(16)]
    results=list(pool.map(api,contenders))
    assert results.count("conflict")==15
    winner=next(body for body,res in zip(contenders,results) if res!="conflict")
    assert api({**winner,"amount":9000})=="conflict"
    same=tx(2,1,5000)
    receipts=list(pool.map(api,[same]*24))
    assert sum(r["created"] for r in receipts)==1
    assert all(r["after"]==5000 for r in receipts)
    opposite=[tx(3,4,1000) if i%2 else tx(4,3,1000) for i in range(20)]
    assert all(r["created"] for r in pool.map(api,opposite))
assert api()==[5000,5000,50000,50000]
assert db.execute("select count(*) from journal").fetchone()==(22,)
assert not db.execute("select id from entry group by id having sum(delta)<>0 or count(*)<>2").fetchall()
print("출금 경쟁 16건 중 1건 · 같은 키 24건 중 1건 · 역방향 이체 20건과 전표 확인")
print("Redis QR 32건 중 승인",verify(redis.Redis(host="redis")))
print("Kafka 전송과 위험 분류 결과",replay(db,classify))
# Spring Batch 재실행과 청구 불일치 후 기존 전표가 보존되어야 한다.
rows=db.execute("select count(*),sum(net),sum(fee) from payout").fetchone()
gross=[3500+n%100 for n in range(1,10001)]
total=sum(map(fee,gross))
assert rows==(10000,sum(gross)-total,total)
assert not db.execute("select id from payout where id=10001").fetchall()
assert db.execute("select count(*) from batch_job_execution where status='FAILED'").fetchone()==(1,)
print("정산 1만 건 재실행과 100원 대사 차이 지급 보류 통과",rows[0],int(rows[1]),int(rows[2]))
