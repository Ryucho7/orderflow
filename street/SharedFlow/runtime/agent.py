"""전용 호스트는 익명 주문 묶음과 실행 기한만 읽는다. 명령 문자열과 셸 입력을 외부에서 받지 않는다."""
import json
import os
import pathlib
import subprocess
import time

TABLE='ryucho7-square-data'
DIR=pathlib.Path('/opt/flow/work')
LEASE='flow:lease'


def aws(*args):
    p=subprocess.run(['/usr/bin/aws','--region','ap-southeast-2','dynamodb',*args],
                     timeout=12,capture_output=True,check=True)
    return json.loads(p.stdout or b'{}')


def key(value):
    return {'id':{'S':value}}


def put(name,value):
    path=DIR/name
    tmp=path.with_suffix('.next')
    tmp.write_text(value)
    tmp.chmod(0o644)
    tmp.replace(path)


def number(name):
    path=DIR/name
    return int(path.read_text()) if path.exists() else 0


def cpu():
    fields=[int(n) for n in pathlib.Path('/proc/stat').read_text().splitlines()[0].split()[1:9]]
    return sum(fields),fields[3]+fields[4]


def sample(lease):
    global previous
    current=cpu()
    busy=round(100*(1-(current[1]-previous[1])/max(1,current[0]-previous[0])))
    previous=current
    memory={}
    for line in pathlib.Path('/proc/meminfo').read_text().splitlines():
        field,n,*_=line.split()
        memory[field]=int(n)
    report={}
    path=DIR/'report.json'
    if path.is_file():
        data=json.loads(path.read_text())
        if data['at']>=lease['start'] and abs(data['at']-int(time.time()*1000))<16000:
            report=data
    report.update(host=int(time.time()*1000),cpu=busy,mem=round(100*(1-memory['MemAvailable:']/memory['MemTotal:'])),
                  uptime=int(time.clock_gettime(time.CLOCK_BOOTTIME)))
    row=dict(key('flow:sample'),doc={'S':json.dumps(report,separators=(',',':'))})
    aws('put-item','--table-name',TABLE,'--item',json.dumps(row))


def poll():
    # 원본 이벤트는 연속 번호로만 소비한다. 누락된 번호를 건너뛰지 않고 다음에 다시 읽는다.
    seq=number('checkpoint')
    batch=[LEASE]+['flow:batch:'+str(seq+j) for j in range(1,9)]
    req={TABLE:{'Keys':[key(k) for k in batch],'ConsistentRead':True}}
    rows=aws('batch-get-item','--request-items',json.dumps(req))['Responses'][TABLE]
    data={row['id']['S']:row['doc']['S'] for row in rows}
    if LEASE not in data:
        raise RuntimeError('lease')
    lease=json.loads(data[LEASE])
    if min(lease['hard'],lease['until'])<=time.time()*1000:
        return False
    for j,k in enumerate(batch[1:],1):
        if k not in data:
            break
        name='in-'+str(seq+j)+'.json'
        if not (DIR/name).exists() and number('checkpoint')<seq+j:
            put(name,data[k])
    if lease.get('drill',0)>number('request'):
        put('request',str(lease['drill']))
    # 별도 실습은 서버가 검증한 선택값만 전달한다. 사용권을 연장하지 않는다.
    p=lease.get('practice',{})
    if p.get('id',0)>number('practice-fired') and p['id']>=lease['start']:
        put('practice.json',json.dumps(p))
    sample(lease)
    return True


if __name__=='__main__':
    previous=cpu()
    failures=0
    while time.clock_gettime(time.CLOCK_BOOTTIME)<1830:
        try:
            if not poll():
                break
            failures=0
        except Exception as e:
            print('FLOW agent',type(e).__name__,flush=True)
            failures+=1
            if failures>=4:
                break
        time.sleep(2)
    print('FLOW shutdown',flush=True)
