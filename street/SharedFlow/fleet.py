"""46~53단계 전용 상태·기동 제어기. 공개 입력은 정해진 세 체험과 조회, 참여 갱신만 허용한다."""
import json
import os
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime,timezone
import boto3
from botocore.config import Config
from botocore.exceptions import ClientError
import meter
import sys
import observer
from ledger import Refused,day,require,KST

PRIMARY=('order','ticket','six')
NAMES=PRIMARY+('square','stream')
TABLE=os.environ.get('TABLE','test')
HOSTS=json.loads(os.environ.get('MACHINES','{}'))
RELAYS=json.loads(os.environ.get('RELAYS','{}'))
ORIGIN='https://ryucho7.github.io'
IDLE=900000
MAX=1800000
DEPLOY='fleet46'
CFG=Config(connect_timeout=2,read_timeout=7,retries={'total_max_attempts':1})
# 전원 변경과 중계 요청은 SDK에서 자동 재전송하지 않는다.
db=boto3.client('dynamodb',config=CFG)
ec=boto3.client('ec2',config=CFG)
fn=boto3.client('lambda',config=CFG)


def millis():
    return time.time_ns()//1000000


def read(key):
    return meter.read(db,TABLE,key)


def save(key,old,new):
    try:
        db.put_item(**meter.put(TABLE,key,old,new))
        return True
    except ClientError as e:
        if e.response['Error']['Code']!='ConditionalCheckFailedException':
            raise
        return False


def key(app):
    return {'stream':'flow:lease','square':'lease'}.get(app,'fleet:'+app)


def inventory():
    """EC2 이름이나 주소를 외부에서 받지 않고 고정한 인스턴스와 유형만 조회한다."""
    rows=ec.describe_instances(InstanceIds=list(HOSTS.values()))
    byid={i['InstanceId']:i for r in rows['Reservations'] for i in r['Instances']}
    require(set(byid)==set(HOSTS.values()) and len(byid)==5,'서버 식별 확인 중',503)
    for app,i in HOSTS.items():
        kind={'stream':'m7i-flex.large','square':'t3.micro'}.get(app,'t3.small')
        require(byid[i]['InstanceType']==kind,'서버 구성 확인 중',503)
    return {a:byid[i]['State']['Name'] for a,i in HOSTS.items()}


def probe(app):
    """중계기가 허용한 읽기만 실행한다. 좌석 선점, 주문, 결제 생성은 호출하지 않는다."""
    path={'order':'/demo/v1/order','ticket':'/api/shows','six':'/api/outing'}[app]
    six=app=='six'
    event=dict(headers={'origin':ORIGIN,'x-visit':'0'*64,'content-type':'application/json'},
               rawPath=path,requestContext={'http':{'method':'POST' if six else 'GET'}},
               body=json.dumps(dict(action='status',seat='A1',cups=2)) if six else '')
    try:
        res=fn.invoke(FunctionName=RELAYS[app],Payload=json.dumps(event).encode())
        response=json.load(res['Payload'])
        if response.get('statusCode')!=200:
            return False
        result=json.loads(response['body'])
        if app=='order':
            return type(result.get('orders')) is int and type(result.get('amount')) is int
        if app=='ticket':
            return bool(result) and isinstance(result,list) and 'id' in result[0]
        return isinstance(result.get('result'),dict) and 'pending' in result
    except Exception:
        return False


def check(app,lease,now,force=False):
    """준비 완료는 실제 응답으로만 판정한다. 같은 부팅의 동시 조회는 잠시 묶는다."""
    name='check:'+app
    old=read(name)
    if old.get('start')!=lease.get('start'):
        previous={}
    else:
        previous=old
    if now-previous.get('at',0)<(8000 if not previous.get('ok') else 35000) and not force:
        return previous
    if previous.get('lock',0)>now:
        return previous
    lock=dict(previous,lock=now+9000,start=lease['start'])
    if not save(name,old,lock):
        return previous
    ok=probe(app)
    current=dict(start=lease['start'],at=millis(),ok=ok,bad=0 if ok else previous.get('bad',0)+1)
    save(name,lock,current)
    return current


def eligible(now,minutes):
    plan=boto3.client('freetier',region_name='us-east-1',config=CFG).get_account_plan_state()
    cash=plan['accountPlanRemainingCredits']
    require(plan['accountPlanType']=='FREE' and plan['accountPlanStatus']=='ACTIVE' and
            cash['unit']=='USD' and float(cash['amount'])>=20 and day(now)<'2027-06-29'
            and plan['accountPlanExpirationDate'].timestamp()*1000>now+minutes*60000,
            '무료 플랜 기한 또는 잔액 확인이 필요합니다.',429)


def request(app,op,now,state,minutes=None):
    """관리자 연장 역시 선점 검사를 거친다. 공개 사용자는 기간이나 서버 주소를 지정할 수 없다."""
    require(app in PRIMARY and op in ('wake','pulse','admin'),'등록되지 않은 체험입니다.',400)
    admin=op=='admin'
    if admin:
        require(type(minutes) is int and 15<=minutes<=240,'관리자 실행 시간은 15~240분입니다.',400)
    name=key(app)
    for _ in range(3):
        old=read(name)
        uses=old.get('uses',0) if old.get('day')==day(now) else 0
        active=old.get('until',0)>now
        if active and not admin:
            if old.get('admin') or now-old.get('updated',0)<25000:
                return
            # 관리자 모드의 종료 시간은 공개 참여로 바꾸지 않는다.
            if save(name,old,dict(old,updated=now,until=min(now+IDLE,old['hard']))):
                return
            continue
        require(op!='pulse','체험 시간이 끝났습니다. 다시 시작하세요.')
        if not active:
            require(state=='stopped' and now-old.get('until',0)>30000,'안전하게 종료 중입니다. 잠시 후 다시 시작하세요.')
            require(admin or uses<4,'오늘 이 체험의 기동 한도에 도달했습니다.',429)
        hard=now+(minutes*60000 if admin else MAX)
        if active and old.get('until',0)>=hard:
            return
        # 이미 확보한 시간은 다시 빼지 않는다. 관리자 연장은 남은 최대 종료 시각보다 짧아질 수 있다.
        reserve=max(0,(hard-old['hard']+59999)//60000) if active else (minutes if admin else 30)+3
        lease=dict(start=old['start'] if active else now,day=day(now),uses=uses+int(not active and not admin),
                   until=hard if admin else now+IDLE,hard=hard,updated=now,admin=admin,repairs=old.get('repairs',0) if active else 0)
        eligible(now,(minutes if admin else 30)+3)
        if reserve:
            meter.commit(db,TABLE,app,now,reserve,meter.put(TABLE,name,old,lease),hard+180000)
        elif not save(name,old,lease):
            continue
        if not active:
            ec.start_instances(InstanceIds=[HOSTS[app]])
        return
    raise Refused('다른 방문자가 먼저 갱신했습니다. 다시 확인하세요.',409)


def view(app,state,now,refresh=False):
    lease=read(key(app))
    until=lease.get('until',0)
    live=until>now
    start=lease.get('start',0)
    seen=0
    if state=='running' and live:
        if app in PRIMARY:
            h=check(app,lease,now) if refresh else read('check:'+app)
            seen=h.get('at',0) if h.get('start')==start else 0
            ready=seen>=max(start,lease.get("repairAt",0),now-100000) and h.get('ok')
        else:
            sample=read('sample' if app=='square' else 'flow:sample')
            seen=sample.get('host' if app=='stream' else 'at',0)
            ready=seen>=max(start,now-60000) and (app=='square' or sample.get('flink')=='RUNNING')
        state='ready' if ready else ('delay' if now-start>300000 else 'starting')
    elif state=='pending' or state=='stopped' and live:
        state='starting' if now-start<300000 else 'delay'
    elif state=='running':
        state='stopping'
    uses=lease.get('uses',0) if lease.get('day')==day(now) else 0
    return dict(id=app,state=state,checked=seen,start=start,until=until,hard=lease.get('hard',0),
                left=max(0,4-uses),repairs=lease.get('repairs',0),admin=bool(lease.get('admin') and live))


def notice(ident,text,now,window=3600000):
    """활성 장애·예산 경고는 기존 운영 알림 주제로만 전달하며 방문자가 본문을 지정할 수 없다."""
    name='alert:'+ident
    old=read(name)
    if now-old.get('at',0)<window:
        return
    if save(name,old,dict(at=now)):
        boto3.client('sns',config=CFG).publish(TopicArn=os.environ['ALERTS'],Subject='AWS demo fleet',
            Message=text+' · '+datetime.fromtimestamp(now/1000,KST).strftime('%Y-%m-%d %H:%M KST'))


def inspect(app,state,now):
    """종료 경쟁은 사용권 CAS로 확정한다. 예기치 않은 정지는 남은 예약 안에서 한 번만 복구한다."""
    name=key(app)
    old=read(name)
    until=old.get('until',0)
    if state=='running' and until<=now:
        if app in PRIMARY:
            if not old:
                return
            # 종료 직전 연장과 경합할 때 이전 버전으로 중지하지 않는다.
            if not save(name,old,dict(old,closing=now)):
                return
        elif not old or now-until<45000:
            return
        ec.stop_instances(InstanceIds=[HOSTS[app]])
        return
    if not old or until<=now:
        return
    if state=='stopped' and app in PRIMARY and 90000<now-old['start'] and until-now>=180000 and not old.get('repairs'):
        if save(name,old,dict(old,repairs=1,repairAt=now)):
            ec.start_instances(InstanceIds=[HOSTS[app]])
            notice(app+'-repair',app+' 체험 서버의 예상하지 못한 정지를 감지해 한 번 복구를 요청했습니다.',now)
        return
    if state=='running' and app in PRIMARY:
        check(app,old,now)
    if view(app,state,now)['state']=='delay' and now-old.get('repairAt',0)>180000:
        notice(app+'-delay',app+' 체험 서버의 준비 상태를 확인하세요. 주문·결제를 재전송하지 않았습니다.',now)


def billing(now):
    """AWS 청구 기준(UTC)과 KST 실행 추산을 독립적으로 감시한다. 크레딧 할인은 제외한다."""
    old=read(meter.KEY)
    if now-old.get('billAt',0)<3600000 or not os.getenv('BUDGET'):
        return
    cost=boto3.client('budgets',region_name='us-east-1',config=CFG).describe_budget(
        AccountId=os.environ['OWNER'],BudgetName=os.environ['BUDGET'])['Budget']
    actual=cost.get('CalculatedSpend',{}).get('ActualSpend',{})
    require(actual.get('Unit')=='USD','청구 집계 준비 중')
    full=float(actual['Amount'])>=float(cost['BudgetLimit']['Amount'])
    save(meter.KEY,old,dict(old,billAt=now,block=full))


def sweep(event,now,context_limit=None):
    due=datetime.fromisoformat(event['due'].replace('Z','+00:00')).astimezone(KST)
    delay=now-int(due.timestamp()*1000)
    require(0<=delay<120000,'예약 시각 확인 필요')
    states=inventory()
    def watch(a):
        try:
            inspect(a,states[a],now)
            return 0
        except Exception:
            notice(a+'-error',a+' 자동 점검에 실패했습니다. 종료 상태를 확인하세요.',now)
            return 1
    with ThreadPoolExecutor(5) as pool:
        failures=sum(pool.map(watch,NAMES))
    try:
        billing(now)
    except Exception:
        notice('billing','AWS 예산 조회를 확인하세요. 실행 시간 예산 차단은 유지됩니다.',now,86400000)
    status=meter.summary(read(meter.KEY),now)
    if status['warning'] or not status['enabled']:
        notice('budget'+status['month'],'공동 체험 실행 예산 경고 · 예약 기준 '+str(status['reserved'])+'원',now,86400000)
    save('fleet:last',read('fleet:last'),dict(at=now,due=due.isoformat(),errors=failures))
    # 관측 부가 기능이 실패해도 사용권 검사와 자동 종료는 이미 확정돼 있다.
    if not context_limit or context_limit()>20000:
        try:
            observer.collect(sys.modules[__name__],states,now)
        except Exception:
            pass
    return failures


def health(now):
    last=read('fleet:last')
    return 0<=now-last.get('at',0)<180000 and last.get('errors')==0


def public(event,now):
    """허용된 HTTP 요청만 처리한다. 직접 호출 전용 작업명과 사용자 입력이 섞이지 않게 분리한다."""
    headers=event.get('headers',{})
    require(event.get('routeKey')=='POST /fleet/v1' and headers.get('origin')==ORIGIN
        and headers.get('content-type','').split(';')[0]=='application/json','체험 화면에서 접속해 주세요.',403)
    raw=event.get('body','')
    require(not event.get('isBase64Encoded') and isinstance(raw,str) and len(raw)<=160,'요청 크기를 확인하세요.',400)
    try:
        msg=json.loads(raw)
    except ValueError:
        raise Refused('요청 형식을 확인하세요.',400)
    require(type(msg) is dict and set(msg)<=set(('app','op')),'요청을 확인하세요.',400)
    op,app=msg.get('op'),msg.get('app')
    require(op=='view' and (app is None or app in NAMES) or op in ('wake','pulse') and app in PRIMARY,
            '지원하지 않는 작업입니다.',400)
    states=inventory()
    guarded=health(now)
    if op!='view':
        require(guarded,'자동 종료 점검 중입니다. 잠시 후 다시 시도하세요.',503)
        request(app,op,now,states[app])
    nodes=[view(a,states[a],now,a==app) for a in NAMES if not app or app==a]
    return dict(now=now,nodes=nodes,metrics=read('ops:metrics') if not app else {},budget=meter.summary(read(meter.KEY),now),guarded=guarded)


def handler(event,context):
    now=millis()
    # Scheduler와 관리자 CLI는 IAM 서명이 있는 Lambda 직접 호출만 사용한다.
    if 'requestContext' not in event:
        if event.get('job')=='tick':
            return sweep(event,now,context.get_remaining_time_in_millis)
        if event.get('job')=='admin':
            app=event['app']
            require(app in PRIMARY and health(now),'점검 중입니다.')
            request(app,'admin',now,inventory()[app],event['minutes'])
            return view(app,inventory()[app],now,True)
        raise Refused('지원하지 않는 작업입니다.',403)
    try:
        result=public(event,now)
        status=200
    except Refused as err:
        status,result=err.status,dict(error=str(err))
    except Exception:
        status,result=503,dict(error='현재 상태를 확인하지 못했습니다. 다시 조회하세요.')
    return dict(statusCode=status,headers={'content-type':'application/json','cache-control':'no-store'},
                body=json.dumps(result,ensure_ascii=False))
