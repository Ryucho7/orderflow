"""익명 분개와 실험 유형만 전달한다. 개인 지갑·명령 키와 결제 API에는 접근하지 않는다."""
import json
import time
from pathlib import Path
from agent import aws,key,TABLE

BASE='flow:batch:pay:'
root=Path('/opt/flow/paywork')


def save(name,body):
    temp=root/(name+'.part')
    temp.write_text(body)
    temp.chmod(0o644)
    temp.replace(root/name)


def poll():
    cursor=root/'pay-seq'
    seq=int(cursor.read_text()) if cursor.exists() else 0
    ids=['flow:lease',BASE+'race']+[BASE+str(seq+i) for i in range(1,13)]
    city=root/'city-seq'
    mark=int(city.read_text()) if city.exists() else 0
    names=['flow:batch:city:'+str(mark+i) for i in range(1,13)]
    req={TABLE:{'Keys':[key(x) for x in ids+names],'ConsistentRead':True}}
    rows=aws('batch-get-item','--request-items',json.dumps(req))['Responses'][TABLE]
    docs={v['id']['S']:v['doc']['S'] for v in rows}
    lease=json.loads(docs['flow:lease'])
    now=int(time.time()*1000)
    if min(lease['until'],lease['hard'])<=now:
        return False
    for i,name in enumerate(names,mark+1):
        if name not in docs:
            break
        save('city-'+str(i)+'.json',docs[name])
    for i,name in enumerate(ids[2:],seq+1):
        if name not in docs:
            break
        save('pay-'+str(i)+'.json',docs[name])
    if BASE+'race' in docs and json.loads(docs[BASE+'race'])['id']>=lease['start']:
        save('race.json',docs[BASE+'race'])
    path=root/'pay-report'
    if path.exists():
        value=path.read_text()
        if max(lease['start'],now-20000)<json.loads(value)['at']<=now+2000:
            aws('put-item','--table-name',TABLE,'--item',json.dumps(dict(key('flow:pay:stats'),doc={'S':value})))
    return True


if __name__=='__main__':
    for _ in range(630):
        try:
            if not poll():
                break
        except Exception:
            pass
        time.sleep(3)
