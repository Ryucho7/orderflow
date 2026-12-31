"""50단계 공통 실행 예산. 사용권과 월별 예약을 한 번에 확정해 동시 시작의 초과 차감을 방지한다."""
import json
from botocore.exceptions import ClientError
from ledger import day,require

KEY='fleet:budget'
KRW=1700
LIMIT=40000
# 단위는 1/1,000,000 USD. 116GB gp3 전액과 API·로그·전송 등 3달러의 여유분을 먼저 잡는다.
FIXED=116*96000
EXTRA=3000000
RATE={'order':31400,'ticket':31400,'six':31400,'square':18200,'stream':124700}
MONTH_CAP=LIMIT*1000000//KRW


def read(db,table,name):
    r=db.get_item(TableName=table,Key={'id':{'S':name}},ConsistentRead=True).get('Item')
    return json.loads(r['doc']['S']) if r else {}


def put(table,name,old,new):
    cond=dict(ConditionExpression='attribute_not_exists(id)') if not old else dict(
        ConditionExpression='#d=:old',ExpressionAttributeNames={'#d':'doc'},
        ExpressionAttributeValues={':old':{'S':json.dumps(old)}})
    return dict(TableName=table,Item={'id':{'S':name},'doc':{'S':json.dumps(new)}},**cond)


def total(items):
    return FIXED+EXTRA+sum((RATE[k]*v+59)//60 for k,v in items.items())


def won(unit):
    return (unit*KRW+999999)//1000000


def plan(old,app,at,minutes,end=None):
    """자정 경계에 해당하면 양쪽 달에 모두 차감한다. 사용하지 않은 시간도 반환하지 않는다."""
    require(app in RATE and type(minutes) is int and 0<minutes<=245,'예산 요청 확인 필요',400)
    require(old.get('enabled') is True and not old.get('block'),'예산 확인이 필요합니다.',503)
    current=day(at)[:7]
    records={k:dict(v) for k,v in old['months'].items() if k>=current}
    # 월말 동시 요청이 다음 달 선점분을 지우지 않도록 다음 달 자료도 유지한다.
    for month in sorted({current,day(end or at+minutes*60000)[:7]}):
        row=records.setdefault(month,{})
        row[app]=row.get(app,0)+minutes
        require(total(row)<=MONTH_CAP,'월 4만 원 예산을 보호하기 위해 새 기동을 중단했습니다.',429)
    return dict(old,months=records)


def commit(db,table,app,now,minutes,lease,end=None):
    """조건부 충돌·미확정 결과는 기동 성공으로 처리하지 않는다."""
    old=read(db,table,KEY)
    new=plan(old,app,now,minutes,end)
    try:
        db.transact_write_items(TransactItems=[{'Put':put(table,KEY,old,new)},{'Put':lease}])
    except ClientError as err:
        if err.response['Error']['Code']!='TransactionCanceledException':
            raise
        require(False,'다른 요청이 먼저 반영됐습니다. 현재 상태를 확인하세요.',409)


def summary(record,now):
    month=day(now)[:7]
    counts=record.get('months',{}).get(month,{})
    amount=won(total(counts))
    return dict(month=month,limit=LIMIT,fixed=won(FIXED),extra=won(EXTRA),reserved=amount,
                left=max(0,LIMIT-amount),warning=amount>=LIMIT*8//10,
                enabled=record.get('enabled') is True and not record.get('block',False),minutes=counts,
                room={app:total(counts)+(rate*33+59)//60<=MONTH_CAP for app,rate in RATE.items()})
