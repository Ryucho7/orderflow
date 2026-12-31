"""실시간 분석을 요청할 때만 전용 EC2를 깨운다. 공개 요청에서 인스턴스나 시간을 지정할 수 없다."""
import json
import os
import time
import boto3
import meter
from botocore.config import Config
from botocore.exceptions import ClientError
from ledger import day, require

CFG=Config(connect_timeout=2,read_timeout=4,retries={'total_max_attempts':1})
ID=os.environ.get('ANALYZER','')
QUEUE=os.environ.get('GUARD','')
LIMIT=4
IDLE=900000
HARD=1800000


def item(db,table,key):
    row=db.get_item(TableName=table,Key={'id':{'S':key}},ConsistentRead=True).get('Item')
    return json.loads(row['doc']['S']) if row else {}


def telemetry(w):
    # 분석기에는 개인 식별자와 명령 키를 보내지 않는다. 최근 전달 완료 금액을 독립 재계산한다.
    rows=[[o['shop'],o['sum']] for o in w['orders'] if o['stage']=='done']
    return dict(rev=w['rev'],amounts=rows,count=len(w['people']),active=sum(bool(o['due']) for o in w['orders']))


def status(db,table,now,world=None):
    if not ID:
        return dict(state='disabled')
    lease=item(db,table,'lease')
    sample=item(db,table,'sample')
    until=lease.get('until',0)
    active=until>now
    # 조회자는 표본에 쓸 원장만 최신화한다. 갱신 시각과 종료 기한을 건드리지 않으므로
    # 참여자가 탭을 닫은 뒤 모니터링 화면을 열어 두어도 서버가 정시에 종료된다.
    if active and world and world['rev']>lease['data']['rev']:
        previous=json.dumps(lease)
        lease['data']=telemetry(world)
        try:
            db.put_item(TableName=table,Item={'id':{'S':'lease'},'doc':{'S':json.dumps(lease)},
                        'stamp':{'N':str(lease['updated'])}},ConditionExpression='#d = :old',
                        ExpressionAttributeNames={'#d':'doc'},
                        ExpressionAttributeValues={':old':{'S':previous}})
        except ClientError as e:
            if e.response['Error']['Code']!='ConditionalCheckFailedException':
                raise
    fresh=sample.get('at',0)>max(now-60000,lease.get('start',0))
    return dict(state=('running' if fresh else 'starting') if active else 'idle',until=until,
                hard=lease.get('hard',0),sample=sample if fresh and active else {},
                left=LIMIT-(lease.get('uses',0) if lease.get('day')==day(now) else 0))


def watch(delay):
    """중지 확인용 지연 메시지다. 공개 명령으로는 중지 경로에 접근할 수 없다."""
    boto3.client('sqs',config=CFG).send_message(QueueUrl=QUEUE,MessageBody='check',DelaySeconds=max(5,min(delay,900)))


def request(db,table,w,now,op):
    require(ID and QUEUE,'분석 서버를 준비하고 있습니다.',503)
    old=item(db,table,'lease')
    new=old.get('until',0)<=now
    uses=old.get('uses',0) if old.get('day')==day(now) else 0
    if new:
        require(op=='analyze','실시간 분석 시간이 끝났습니다.')
        require(uses<LIMIT and day(now)<'2027-06-29','오늘의 분석 서버 사용 한도에 도달했습니다.',429)
        require(now-old.get('until',0)>60000,'서버 종료 중입니다. 잠시 후 다시 시도하세요.')
        ec=boto3.client('ec2',config=CFG)
        instance=ec.describe_instances(InstanceIds=[ID])['Reservations'][0]['Instances'][0]
        require(instance['State']['Name']=='stopped' and {'Key':'Project','Value':'ryucho7-square'} in instance['Tags'],
                '분석 서버 상태를 확인 중입니다.')
        # 무료 플랜 잔액이나 종료 기한을 확인할 수 없을 때는 신규 기동을 허용하지 않는다.
        plan=boto3.client('freetier',region_name='us-east-1',config=CFG).get_account_plan_state()
        credit=plan['accountPlanRemainingCredits']
        require(plan['accountPlanType']=='FREE' and plan['accountPlanStatus']=='ACTIVE' and
                plan['accountPlanExpirationDate'].timestamp()*1000>now+HARD and
                credit['unit']=='USD' and float(credit['amount'])>=20,'분석 예산을 확인하세요.',429)
        # 인스턴스 자체 종료와 별도로 지연 큐가 기한을 확인한다. 큐에 넣지 못하면 시작하지 않는다.
        watch(900)
    else:
        # 여러 탭의 동시 갱신으로 기한을 연장하거나 불필요한 쓰기를 반복하지 않는다.
        if now-old['updated']<20000:
            return status(db,table,now)
    hard=now+HARD if new else old['hard']
    data=telemetry(w)
    if not new and old['data']['rev']>data['rev']:
        data=old['data']
    lease=dict(day=day(now),start=now if new else old['start'],hard=hard,until=min(hard,now+IDLE),
               updated=now,uses=uses+int(new),data=data)
    cond=dict(ConditionExpression='attribute_not_exists(id)') if not old else dict(
        ConditionExpression='#d = :old',ExpressionAttributeNames={'#d':'doc'},
        ExpressionAttributeValues={':old':{'S':json.dumps(old)}})
    try:
        spec=dict(TableName=table,Item={'id':{'S':'lease'},'doc':{'S':json.dumps(lease)},'stamp':{'N':str(now)}},**cond)
        if new and os.environ.get('FLEET_METER'):
            meter.commit(db,table,'square',now,33,spec)
        else:
            db.put_item(**spec)
    except ClientError as e:
        if e.response['Error']['Code']!='ConditionalCheckFailedException':
            raise
        return status(db,table,now)
    if new:
        # 결과 불명 시 새로 시작하지 않는다. 위의 동일 임대 기록으로 재기동을 막는다.
        ec.start_instances(InstanceIds=[ID])
    return status(db,table,now)


def guard(db,table):
    """방문자가 전부 나가고 호스트 점검이 실패하더라도 전용 한 대만 정지시킨다."""
    now=int(time.time()*1000)
    remaining=item(db,table,'lease').get('until',0)-now
    if remaining>0:
        watch(remaining//1000+1)
        return
    ec=boto3.client('ec2',config=CFG)
    state=ec.describe_instances(InstanceIds=[ID])['Reservations'][0]['Instances'][0]['State']['Name']
    if state=='running':
        ec.stop_instances(InstanceIds=[ID])
    if state not in ('stopped','terminated'):
        watch(40)
