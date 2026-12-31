# 합성 자료를 고정 ID로 색인해 반복 실험 시 중복을 방지한다.
import json, urllib.request

def call(path, data=None, method="POST"):
    body = data if isinstance(data,bytes) else json.dumps(data).encode() if data else None
    req=urllib.request.Request("http://search:9200/bench_sku"+path,body,{"Content-Type":"application/json"},method=method)
    with urllib.request.urlopen(req,timeout=90) as res:
        return json.load(res)

try:
    call("",method="GET")
except urllib.error.HTTPError as err:
    if err.code!=404: raise
    call("",{"settings":{"number_of_replicas":0},"mappings":{"properties":{"name":{"type":"keyword"}}}},"PUT")

for start in range(1,1000001,5000):
    batch=''.join('{"index":{"_id":"%d"}}\n{"name":"라떼%07d"}\n'%(i,i) for i in range(start,start+5000))
    if call("/_bulk",batch.encode())["errors"]: raise RuntimeError(start)
call("/_refresh")
assert call("/_count",method="GET")["count"]==1000000
for _ in range(5):
    result=call("/_search?request_cache=false",{"size":0,"track_total_hits":True,"query":{"prefix":{"name":"라떼012"}}})
    assert result["hits"]["total"]["value"]==10000
    print("ES", result["took"], "ms",result["hits"]["total"])
