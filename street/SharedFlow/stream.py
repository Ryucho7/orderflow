"""39~45단계 서버 기동과 공개 지표. 기동 시간은 KST 월별로 선점하며 조회나 실습으로 연장하지 않는다."""
import json
import os
import time
import boto3
import meter
from botocore.exceptions import ClientError
from ledger import day, require, KST
from datetime import datetime
from power import item, CFG, QUEUE, IDLE, HARD, LIMIT

SERVER=os.getenv('STREAM_SERVER','')
PROJECT='ryucho7-stream'
LEASE='flow:lease'
RESERVE=32
MONTH=2400
WON=1700  # 세금·환전 여유 포함 예산 환산값. 실제 청구 환율과 다를 수 있다.
FIXED=2880000  # 백만분의 1 USD 단위. gp3 30 GB를 사용하지 않는 날에도 반영한다.
HOURLY=124700
BUFFER=600000
BUDGET=15000


def key(name):
    return {'id':{'S':name}}


def change(db,table,old,new,opening=False):
    """두 창이 동시에 시작해도 하나의 예약만 성공하도록 원래 문서와 대조한다."""
    args=dict(ConditionExpression='attribute_not_exists(id)') if not old else dict(
        ConditionExpression='#doc=:old',ExpressionAttributeNames={'#doc':'doc'},
        ExpressionAttributeValues={':old':{'S':json.dumps(old)}})
    try:
        spec=dict(TableName=table,Item=dict(key(LEASE),doc={'S':json.dumps(new)}),**args)
        if opening and os.environ.get('FLEET_METER'):
            meter.commit(db,table,'stream',new['start'],RESERVE,spec)
        else:
            db.put_item(**spec)
        return True
    except ClientError as err:
        if err.response['Error']['Code']!='ConditionalCheckFailedException':
            raise
        return False


def cost(minutes,margin=True):
    return ((FIXED+(BUFFER if margin else 0))*60+HOURLY*minutes)*WON//60000000


def elapsed(old,now):
    """실행 요청부터 정지 관측까지의 경과를 월 경계에서 나눈다. 청구서와 별개인 보수적 추정치다."""
    date=datetime.fromtimestamp(now/1000,KST).replace(day=1,hour=0,minute=0,second=0,microsecond=0)
    first=int(date.timestamp()*1000)
    prior=old.get('prior',0) if old.get('day','')[:7]==day(now)[:7] else 0
    return prior+max(0,old.get('stopped',now)-max(first,old.get('start',now)))


def reserve(old,now):
    """한 회마다 준비·정리 시간까지 32분을 책정한다. 월 경계에 걸치면 양쪽 달 모두에 선점한다."""
    today=day(now)
    require(old.get('until',0)+60000<now,'이전 서버가 종료 중입니다.')
    uses=old.get('uses',0) if old.get('day')==today else 0
    require(uses<LIMIT,'오늘 기동 횟수를 모두 사용했습니다.',429)
    months={month:old.get('months',{}).get(month,0)+RESERVE for month in sorted({today[:7],day(now+RESERVE*60000)[:7]})}
    require(all(m<=MONTH and cost(m)<=BUDGET for m in months.values()),'이번 달 분석 서버 예산을 모두 사용했습니다.',429)
    return dict(day=today,uses=uses+1,months=months,start=now,until=now+IDLE,hard=now+HARD,updated=now,
                prior=elapsed(old,now),credit='ok',checked=now)


def credit(now):
    """전체 계정 금액은 공개하지 않는다. FREE 플랜과 최소 20 USD 여유를 확인한다."""
    plan=boto3.client('freetier',region_name='us-east-1',config=CFG).get_account_plan_state()
    cash=plan['accountPlanRemainingCredits']
    return day(now)<'2027-06-29' and plan['accountPlanType']=='FREE' and plan['accountPlanStatus']=='ACTIVE' and (
        plan['accountPlanExpirationDate'].timestamp()*1000>now+RESERVE*60000 and
        cash['unit']=='USD' and float(cash['amount'])>=20)


def watch(delay):
    boto3.client('sqs',config=CFG).send_message(QueueUrl=QUEUE,MessageBody='stream',DelaySeconds=max(5,min(900,delay)))


def instance(ec,server):
    row=ec.describe_instances(InstanceIds=[server])['Reservations'][0]['Instances'][0]
    require(row['InstanceType']=='m7i-flex.large' and {'Key':'Project','Value':PROJECT} in row['Tags'],
            '분석 서버 구성을 확인하세요.',503)
    return row['State']['Name']


def request(db,table,now,action):
    require(SERVER and QUEUE,'분산 처리 서버를 준비하고 있습니다.',503)
    old=item(db,table,LEASE)
    active=old.get('until',0)>now
    if action=='boot' and not active:
        new=reserve(old,now)
        if not credit(now):
            change(db,table,old,dict(old,credit='low',checked=now))
            require(False,'무료 플랜 잔액 또는 만료일을 확인하세요.',429)
        ec=boto3.client('ec2',config=CFG)
        require(instance(ec,SERVER)=='stopped','정지 상태를 확인 중입니다.')
        watch(900)
        require(change(db,table,old,new,opening=True),'이미 시작 요청이 있습니다. 화면을 다시 확인하세요.')
        # 시작 응답이 불명확해도 새 요청으로 다시 시작하지 않는다. 감시 큐가 기한을 확인한다.
        ec.start_instances(InstanceIds=[SERVER])
    elif action in ('pulse','boot'):
        require(active,'체험 시간이 끝났습니다.')
        if now-old['updated']>=20000:
            new=dict(old,until=min(now+IDLE,old['hard']),updated=now)
            change(db,table,old,new)
    elif action=='drill':
        sample=item(db,table,'flow:sample')
        require(active and old['until']-now>30000 and sample.get('at',0)>max(now-20000,old['start'])
                and sample.get('flink')=='RUNNING','실행 상태 또는 남은 시간을 확인하세요.')
        require(now-old.get('drill',0)>45000,'45초마다 한 번 실습할 수 있습니다.',429)
        require(change(db,table,old,dict(old,drill=now)),'다른 참가자가 먼저 요청했습니다.')
    else:
        require(False,'지원하지 않는 명령입니다.',400)
    return status(db,table,now)


def status(db,table,now):
    old=item(db,table,LEASE)
    minutes=old.get('months',{}).get(day(now)[:7],0)
    until=old.get('until',0)
    active=until>now
    sample=item(db,table,'flow:sample') if active else {}
    if sample.get('host',0)<=max(now-25000,old.get('start',0)):
        sample={}
    if active:
        state='running' if sample.get('flink')=='RUNNING' else 'starting'
    else:
        state='idle' if old.get('stopped') else 'stopping'
    # 공개 응답에는 실습 예산과 마지막 잔액 검사 결과만 포함한다.
    used=elapsed(old,now)//1000
    return dict(state=state,until=until,hard=old.get('hard',0),start=old.get('start',0),sample=sample,
                used=used,estimate=cost((used+59)//60,False),
                left=LIMIT-(old.get('uses',0) if old.get('day')==day(now) else 0),
                minutes=minutes,limit=MONTH,reserved=cost(minutes),budget=BUDGET,base=cost(0,False),
                hourly=HOURLY*WON/1000000,checked=old.get('checked',0),credit=old.get('credit','unknown'),
                practice=old.get('practice') if active else None,drill=old.get('drill',0),stopped=old.get('stopped',0))


def guard(db,table):
    """늦은 지연 메시지는 최신 사용 기한을 다시 확인한다. 정지 완료 전에는 새 시작을 허용하지 않는다."""
    now=int(time.time()*1000)
    old=item(db,table,LEASE)
    if not SERVER or not old:
        return
    remaining=old['until']-now
    if remaining>0:
        watch(remaining//1000+1)
        return
    ec=boto3.client('ec2',config=CFG)
    state=instance(ec,SERVER)
    if state=='running':
        ec.stop_instances(InstanceIds=[SERVER])
    if state=='stopped':
        if not old.get('stopped'):
            change(db,table,old,dict(old,stopped=now))
    elif state!='terminated':
        watch(20)


def packet(w,before,previous=()):
    """복구 시에도 원장 거래와 발행 대기가 함께 반영되도록 익명 이벤트만 순서대로 구성한다."""
    batch=[]
    unique={o['no']:o for o in [*previous,*w['orders']]}
    for order in unique.values():
        for when,stage,_ in order['history'][before.get(order['no'],0):]:
            batch.append(dict(id=str(order['no'])+'-'+stage,no=order['no'],stage=stage,at=when,shop=order['shop'],
                              amount=order['sum'],items=order['items']))
    if not batch:
        return None
    batch.sort(key=lambda r:(r['at'],r['no']))
    w['packet']=w.get('packet',0)+1
    return dict(key('flow:batch:'+str(w['packet'])),doc={'S':json.dumps(batch,separators=(',',':'))})
