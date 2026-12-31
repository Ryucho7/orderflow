"""공동 매장 HTTPS 명령과 WebSocket 접속 처리. 알림은 버전 번호만 보내고 원장은 다시 조회한다."""
from concurrent.futures import ThreadPoolExecutor
import hashlib
import json
import os
import random
import re
import time
import zlib
import boto3
from botocore.config import Config
from botocore.exceptions import ClientError
import ledger
import operations
import payflow
import city
import evolve
import power
import stream

CFG = Config(connect_timeout=2, read_timeout=3, retries={'total_max_attempts':1})
DB = boto3.client('dynamodb', config=CFG)
WS = boto3.client('apigatewaymanagementapi', endpoint_url=os.environ['NOTIFY'], config=CFG)
TABLE = os.environ['TABLE']
ORIGIN = 'https://ryucho7.github.io'
KEY = {'id':{'S':'board'}}
require = ledger.require


def reply(status, body=None):
    return dict(statusCode=status, headers={'content-type':'application/json','cache-control':'no-store'},
                body=json.dumps(body or {},ensure_ascii=False,separators=(',',':')))


def read(key):
    return DB.get_item(TableName=TABLE,Key=key,ConsistentRead=True).get('Item')


def persist(w, rev, receipt, batch=None):
    """원장의 변경 번호와 멱등 영수증을 함께 확정한다. 쓰기 결과 미확정이면 성공을 알리지 않는다."""
    item=dict(KEY,rev={'N':str(rev+1)},data={'B':zlib.compress(json.dumps(w,ensure_ascii=False).encode())})
    condition=dict(ConditionExpression='attribute_not_exists(id)') if not rev else dict(
        ConditionExpression='rev = :rev', ExpressionAttributeValues={':rev':{'N':str(rev)}})
    changes=[dict(Put=dict(TableName=TABLE,Item=item,**condition))]
    if batch:
        changes.append(dict(Put=dict(TableName=TABLE,Item=batch,ConditionExpression='attribute_not_exists(id)')))
    if receipt:
        changes.append(dict(Put=dict(TableName=TABLE,Item=receipt,ConditionExpression='attribute_not_exists(id)')))
    try:
        DB.transact_write_items(TransactItems=changes)
        return True
    except ClientError as e:
        if e.response['Error']['Code']!='TransactionCanceledException':
            raise
        codes={r.get('Code') for r in e.response.get('CancellationReasons',[])}
        if not codes or not codes <= {'None','ConditionalCheckFailed','TransactionConflict'}:
            raise
        return False


def send(cid, data):
    try:
        WS.post_to_connection(ConnectionId=cid,Data=json.dumps(data,ensure_ascii=False).encode())
    except ClientError:
        # 410 또는 전송 실패는 원장 쓰기를 되돌리지 않는다. 클라이언트가 재연결 후 다시 읽는다.
        pass


def broadcast(w):
    with ThreadPoolExecutor(max_workers=8) as pool:
        list(pool.map(lambda p:send(p['cid'],{'rev':w['rev']}),w['people'].values()))


def board(op, data, cid):
    started=time.perf_counter()
    identity=None
    if op!='leave':
        secret=data.get('key')
        require(isinstance(secret,str) and re.fullmatch('[0-9a-f]{64}',secret),'입장 정보가 없습니다.',403)
        identity=hashlib.sha256(secret.encode()).hexdigest()
    command=data.get('command')
    if op=='act':
        require(type(command) is dict and type(command.get('at')) is int and
                isinstance(command.get('token'),str) and re.fullmatch('[a-f0-9]{32}',command['token']),'명령 확인 필요',400)
        key={'id':{'S':'cmd:'+identity+':'+command['token']}}
        signature=hashlib.sha256(json.dumps(command,sort_keys=True).encode()).hexdigest()
    for attempt in range(9):
        now=time.time_ns()//1000000
        # 원장을 먼저 읽어야 동시에 완료된 같은 명령을 이전 상태 충돌로 오판하지 않는다.
        row=read(KEY)
        if op=='act':
            beforeLookup=time.perf_counter()
            old=read(key)
            lookup=operations.elapsed(beforeLookup)
            if old:
                require(old['sig']['S']==signature,'같은 번호의 명령이 다릅니다.')
                return dict(json.loads(old['result']['S']), replay=True)
            require(abs(now-command['at'])<600000,'만료된 명령입니다. 주문 내역을 확인하세요.')
        w=json.loads(zlib.decompress(row['data']['B'])) if row else ledger.fresh(now)
        rev=int(row['rev']['N']) if row else 0
        if op=='ops':
            return operations.handle(DB,TABLE,w,identity,data,now)
        traced=None
        previous=list(w['orders'])
        before={o['no']:len(o['history']) for o in previous} if w.get('packet') else {}
        changed=ledger.advance(w,now)
        notify=changed
        result,receipt={},None
        if op=='state':
            pass
        elif op=='join':
            require(not any(k!=identity and v['cid']==cid for k,v in w['people'].items()),'다시 연결하세요.',403)
            ledger.join(w,identity,cid,now)
            changed=notify=True
        elif op=='beat':
            p=w['people'].get(identity)
            require(p and p['cid']==cid,'연결을 갱신하세요.',403)
            if now-p['seen']>15000:
                p['seen']=now
                changed=True
        elif op=='leave':
            for k,p in list(w['people'].items()):
                if p['cid']==cid:
                    ledger.leave(w,k,now)
                    notify=changed=True
        elif op=='act':
            result=ledger.act(w,identity,command,now)
            if command['type']=='order':
                traced=w['orders'][0]
                operations.stamp(traced,started,lookup,attempt)
            notify=changed=True
            result.update(ok=True,rev=w['rev']+1)
            receipt=dict(key, sig={'S':signature},result={'S':json.dumps(result)},ttl={'N':str(now//1000+86400)})
        elif op in ('analyze','keep','stream'):
            p=w['people'].get(identity)
            require(p and p['role']=='dev','개발자 역할로 접속하세요.',403)
            if op=='stream':
                return stream.request(DB,TABLE,now,data.get('action'))
            return power.request(DB,TABLE,w,now,op)
        else:
            raise ledger.Refused('허용하지 않은 요청입니다.',400)
        if notify:
            w['rev']+=1
        # 첫 배포 시 보존 중인 익명 주문부터 시작한다. 자동 처리 직후 화면에서 사라진 주문도 포함한다.
        batch=stream.packet(w,before,previous) if os.environ.get('STREAM_SERVER') and (changed or not w.get('packet')) else None
        if changed or batch:
            write=time.perf_counter()
            if not persist(w,rev,receipt,batch):
                time.sleep(random.uniform(.01,.035)*(attempt+1))
                continue
            if traced:
                operations.timing(DB,TABLE,traced,started,write)
            if notify:
                broadcast(w)
        if op=='state':
            result=ledger.visible(w,identity,now)
            if data.get('monitor') is True:
                result['machine']=power.status(DB,TABLE,now,w)
                if os.environ.get('STREAM_SERVER') and data.get('stream') is True:
                    result['lab']=stream.status(DB,TABLE,now)
                    result['lab']['sequence']=w.get('packet',0)
        return result
    raise ledger.Refused('동시 변경 중입니다. 같은 요청으로 확인하세요.',503)


def handler(event, context):
    """허용된 출처와 메시지 형식만 처리한다. 연결 키·클라이언트 원문은 기록하지 않는다."""
    records=event.get('Records') or []
    if len(records)==1 and records[0].get('eventSource')=='aws:sqs' and os.environ.get('WATCH_ARN') and records[0].get('eventSourceARN')==os.environ['WATCH_ARN'] and records[0].get('body','').startswith('renew:'):
        evolve.renew(DB,records[0]['body'])
        return {}
    if event.get('Records') and all(r.get('eventSource')=='aws:sqs' and
            r.get('eventSourceARN')==os.environ.get('WATCH_ARN') and r.get('body') in ('check','stream') for r in event['Records']):
        for kind in {r['body'] for r in event['Records']}:
            (power if kind=='check' else stream).guard(DB,TABLE)
        return {}
    ctx=event.get('requestContext',{})
    cid=ctx.get('connectionId')
    route=ctx.get('routeKey')
    headers={k.lower():v for k,v in (event.get('headers') or {}).items()}
    try:
        if cid and route=='$disconnect':
            board('leave',{},cid)
            return reply(200)
        if not cid or route=='$connect':
            require(headers.get('origin')==ORIGIN,'허용하지 않은 출처입니다.',403)
        if cid and route=='$connect':
            return reply(200)
        body=event.get('body') or ''
        require(not event.get('isBase64Encoded') and len(body.encode())<=1536,'입력 크기 확인 필요',400)
        data=json.loads(body)
        require(type(data) is dict,'형식을 확인하세요.',400)
        op=data.get('op')
        if cid and op=='watch':
            evolve.watch(DB,data,cid)
            send(cid,{'watch':True})
            return reply(200)
        if cid:
            require(op in ('join','beat'),'알림 연결 요청을 확인하세요.',400)
        else:
            require(route=='POST /square/v1' and headers.get('content-type','').split(';')[0]=='application/json'
                    and op in ('state','act','analyze','keep','stream','ops','pay','payHook','city','evolve'),'지원하지 않는 경로입니다.',400)
        start=time.monotonic()
        if op=='evolve':
            result=evolve.handle(DB,data,send)
        elif op=='city':
            result=city.handle(DB,data)
        else:
            result=payflow.handle(DB,data) if op in ('pay','payHook') else board(op,data,cid)
        if cid and op=='join':
            send(cid,{'joined':True})
        if op=='state':
            result['lambdaMs']=round((time.monotonic()-start)*1000,1)
        return reply(200,result)
    except ledger.Refused as exc:
        if cid and route=='$default':
            send(cid,{'error':str(exc)})
        return reply(exc.status,{'reason':str(exc)})
    except (json.JSONDecodeError,RecursionError):
        return reply(400)
    except Exception as e:
        return reply(503,{'reason':'확인 중입니다. 같은 요청으로 다시 확인하세요.'})
