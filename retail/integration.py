"""격리된 가상 마트에서 실제 저장소·메시지 전달과 재실행을 검사한다."""
from pathlib import Path as SecretPath
import os,asyncio,json,urllib.request as http,urllib.error,time
from concurrent.futures import ThreadPoolExecutor
import redis,psycopg
from product import Catalog
from cache import cached
import bridge,socket_lab


def local_secret(name):
    """Compose에서는 전용 파일을 읽고 기존 단독 실행만 환경 변수를 사용한다."""
    path=SecretPath('/run/secrets') / name
    return path.read_text(encoding='utf-8') if path.is_file() else os.environ[name]


def request(url,body=None,method=None):
    data=json.dumps(body).encode() if body is not None else None
    req=http.Request("http://"+url,data,{"Content-Type":"application/json"},method=method)
    try:
        with http.urlopen(req,timeout=15) as res:
            return json.load(res)
    except urllib.error.HTTPError as error:
        if error.code==409:
            return 409
        raise


with psycopg.connect(host="db",dbname="postgres",user="postgres",password=local_secret("MART_PASS")) as db:
    for item in Catalog().items:
        db.execute("insert into catalog values(%s,%s,%s,%s)",(item["code"],item["price"],1,item["option"]))
    db.commit()
    code=Catalog().items[0]["code"]
    url="product:8080/sku/"+code
    for i in range(20):
        try:
            old=request(url)
            break
        except urllib.error.URLError:
            if i==19:
                raise
            time.sleep(1)
    def index(row):
        return request(f"search:9200/skus/_doc/{code}?refresh=true&version_type=external&version={row['revision']}",row,"PUT")
    index(old)
    def revise(won):
        return request("product:8080/price",dict(code=code,won=won,expected=1))
    with ThreadPoolExecutor(2) as pool:
        assert list(pool.map(revise,[3100,3200])).count(409)==1
    new=request(url)
    assert db.execute("select * from price_history").fetchall()==[(code,2,new["won"])]
    assert index(new)["_version"]==2 and index(old)==409
    hits=request("search:9200/skus/_search",{"query":{"match":{"code":code}}})["hits"]["hits"]
    assert hits[0]["_source"]==new
    print("PostgreSQL → Spring → Elasticsearch 가격 역전 방지 통과")
    assert db.execute("select count(*),sum(qty) from discarded").fetchone()==(5000,15000)
    assert db.execute("select sum(qty) from lots").fetchone()[0]==15000
    print("Spring Batch 1만 LOT 재실행 수불 통과")
    client=redis.Redis(host="redis")
    def test(version,price,marks,member=False):
        return cached(client,0,version,price,marks,member)
    assert test(1,3000,[0,0])==({"amount":3000,"before":6000,"single":0,"offers":["1+1"]},False)
    assert test(1,3000,[0,0])[1] and not test(2,new["won"],[0,0])[1]
    assert not test(1,3000,[0,30])[1] and not test(1,3000,[0,0],True)[1]
    print("Redis 회원·기한·가격표 구분 통과")
    asyncio.run(socket_lab.exercise())
    print("WebSocket 동시 16건 · 응답 유실 후 조회 통과")
    bridge.exercise(db)
    print("MQTT → Kafka → PostgreSQL 순서와 중복 통과")
