"""분석기 전용 EC2. 외부 수신 포트 없이 제한된 DynamoDB 키로 표본을 읽고 지표만 저장한다."""
import json
import subprocess
import time
import os

TABLE='ryucho7-square-data'


def call(*args):
    result=subprocess.run(['/usr/bin/aws','--region','ap-southeast-2','dynamodb',*args],
                          capture_output=True,timeout=10,check=True)
    return json.loads(result.stdout or b'{}')


def check():
    """브라우저가 전달한 시각 대신 서버 임대 기한과 부팅 후 경과 시간을 대조한다."""
    row=call('get-item','--table-name',TABLE,'--key','{"id":{"S":"lease"}}','--consistent-read').get('Item')
    now=int(time.time()*1000)
    if not row:
        return False
    lease=json.loads(row['doc']['S'])
    if min(lease['until'],lease['hard'])<=now:
        return False
    data=lease['data']
    amounts=[n for _,n in data['amounts']]
    mem={}
    with open('/proc/meminfo') as f:
        for line in f:
            key,n,*_=line.split()
            mem[key.rstrip(':')]=int(n)
    sample=dict(at=now,rev=data['rev'],active=data['active'],people=data['count'],count=len(amounts),
                gross=sum(amounts),net=sum(n-n*3//100 for n in amounts),load=round(os.getloadavg()[0],2),
                memory=round(100*(1-mem['MemAvailable']/mem['MemTotal'])),uptime=int(time.clock_gettime(time.CLOCK_BOOTTIME)))
    call('put-item','--table-name',TABLE,'--item',json.dumps(dict(id={'S':'sample'},doc={'S':json.dumps(sample)})))
    return True


if __name__=='__main__':
    failures=0
    while time.clock_gettime(time.CLOCK_BOOTTIME)<1830:
        try:
            if not check():
                break
            failures=0
        except Exception:
            failures+=1
            if failures>=4:
                break
        time.sleep(12)
    subprocess.run(['systemctl','poweroff'])
