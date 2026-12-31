"""54~61단계. 실습 기록은 본 장부와 분리하고 공개 입력으로 임의 SQL·호스트·시간을 지정하지 못하게 한다."""
import asyncio
import json
import math
import re
import sqlite3
import time
import uuid
import tempfile
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from contextlib import closing
from botocore.exceptions import ClientError
from ledger import Refused,require,day
import meter
import stream


def elapsed(start):
    return round((time.perf_counter()-start)*1000,2)


def stamp(order,start,lookup,attempt):
    """영수증 키와 무관한 공개 추적 번호를 발급한다. 재전송은 저장된 주문을 그대로 사용한다."""
    order['trace']=dict(id=uuid.uuid4().hex[:20],lookup=lookup,prepare=elapsed(start),conflicts=attempt)


def timing(db,table,order,start,write):
    """주문 확정 후의 관측 실패로 성공한 거래의 응답을 바꾸지 않는다."""
    try:
        row=dict(write=elapsed(write),total=elapsed(start),at=int(time.time()*1000))
        db.put_item(TableName=table,Item={'id':{'S':'trace:'+order['trace']['id']},
            'doc':{'S':json.dumps(row)},'ttl':{'N':str(int(time.time())+86400)}})
    except Exception:
        pass


def fixtures(now,order=None):
    """각 방문자의 모의 PG 원본과 장부를 분리한다. 원본 승인과 취소 행은 수정하지 않는다."""
    rows=[]
    for no,amount,paid,count,visible in [(101,4500,4500,1,True),(102,6000,6000,1,False),
                                         (103,3500,3500,2,True),(104,8000,8000,0,True),
                                         (105,5000,4500,1,True)]:
        pg=[dict(id=f'P{no}-{j}',amount=paid,kind='approve') for j in range(count)]
        rows.append(dict(no=no,amount=amount,pg=pg,visible=visible,history=[],held=False))
    if order:
        no=order['no']
        rows.append(dict(no=100000+no,source=no,amount=order['sum'],visible=False,held=False,history=[],
                    pg=[dict(id='C'+str(no),amount=order['sum'],kind='approve')]))
    return dict(day=day(now),rows=rows,closed=False)


def status(row):
    if row['held']:
        return 'held'
    if not row['visible']:
        return 'unknown'
    n=sum(r['amount'] for r in row['pg'])
    if not n:
        return 'missing'
    if n==row['amount']:
        return 'ok'
    return 'double' if n==2*row['amount'] and len(row['pg'])==2 else 'mismatch'


def report(book):
    rows=[]
    for r in book['rows']:
        visible=r['pg'] if r['visible'] else []
        rows.append(dict(r,pg=visible,paid=sum(t['amount'] for t in visible),state=status(r)))
    clear=[r['amount'] for r in rows if r['state']=='ok']
    return dict(book,rows=rows,gross=sum(clear),net=sum(x-x*3//100 for x in clear),
                held=sum(r['amount'] for r in rows if r['held']),
                open=sum(r['state'] not in ('ok','held') for r in rows))


def reconcile(book,no,action,now):
    """승인 결과를 모르면 재조회만 허용한다. 중복 승인만 특정 원승인 한 건에 대해 취소한다."""
    require(not book['closed'],'마감한 장부입니다.')
    if action=='close':
        require(not report(book)['open'],'미해결 거래를 먼저 확인하세요.')
        book.update(closed=True,closedAt=now)
        return
    row=next((r for r in book['rows'] if r['no']==no),None)
    require(row is not None and type(no) is int,'거래를 선택하세요.',400)
    state=status(row)
    if action=='lookup' and state=='unknown':
        row['visible']=True
    elif action=='void' and state=='double':
        target=row['pg'][1]
        row['pg'].append(dict(id='V'+target['id'],kind='void',origin=target['id'],amount=-target['amount']))
    elif action=='hold' and state in ('missing','mismatch'):
        row['held']=True
    else:
        raise Refused('현재 상태에서는 실행할 수 없습니다.')
    row['history'].append(dict(at=now,action=action))


async def batch(n,fast):
    """같은 입력으로 동시 요청을 생성한다. 단일 DB 쓰기 경합과 조회 인덱스 효과를 비교한다."""
    with closing(sqlite3.connect(':memory:')) as db:
        db.executescript('CREATE TABLE catalog(sku INTEGER,price INTEGER);'
                         'CREATE TABLE orders(id INTEGER PRIMARY KEY,amount INTEGER);')
        db.executemany('INSERT INTO catalog VALUES(?,?)',((i,3500+i%6*500) for i in range(4000)))
        if fast:
            db.execute('CREATE UNIQUE INDEX sku_lookup ON catalog(sku)')
        db.commit()
        gate=asyncio.Event()
        async def one(i):
            await gate.wait()
            # 한 이벤트 루프에서 발생한 요청이 동일한 쓰기 자원을 두고 대기하는 시간도 측정한다.
            await asyncio.sleep(0)
            try:
                with db:
                    amount=db.execute('SELECT price FROM catalog WHERE sku=?',((i*31)%4000,)).fetchone()[0]
                    db.execute('INSERT INTO orders VALUES(?,?)',(i,amount))
                return elapsed(start)
            except sqlite3.DatabaseError:
                return None
        tasks=[asyncio.create_task(one(i)) for i in range(n)]
        await asyncio.sleep(0)
        start=time.perf_counter()
        gate.set()
        durations=sorted(t for t in await asyncio.gather(*tasks) if t is not None)
        ms=max(.001,elapsed(start))
        count,gross=db.execute('SELECT count(*),sum(amount) FROM orders').fetchone()
        require(count==len(durations) and count>0,'시험 DB 기록 확인 필요')
        return dict(n=n,ms=ms,tps=round(count*1000/ms),errors=n-count,gross=gross,
                    avg=round(sum(durations)/count,2),p95=durations[math.ceil(.95*count)-1],
                    p99=durations[math.ceil(.99*count)-1])


def contend():
    """두 연결이 동시에 마지막 한 개를 차감한다. 조건부 차감과 주문 삽입은 함께 커밋한다."""
    start=time.perf_counter()
    with tempfile.TemporaryDirectory() as directory:
        path=directory+'/inventory.db'
        with closing(sqlite3.connect(path)) as db:
            db.executescript('CREATE TABLE goods(stock INTEGER);INSERT INTO goods VALUES(1);'
                             'CREATE TABLE orders(id INTEGER PRIMARY KEY,amount INTEGER);')
            gate=Barrier(2,timeout=2)
            def reserve(buyer):
                with closing(sqlite3.connect(path,timeout=2)) as writer:
                    gate.wait()
                    with writer:
                        if writer.execute('UPDATE goods SET stock=stock-1 WHERE stock>0').rowcount:
                            writer.execute('INSERT INTO orders VALUES(?,4500)',(buyer,))
                            return 1
                        return 0
            with ThreadPoolExecutor(2) as pool:
                wins=sum(pool.map(reserve,(1,2)))
            count,gross=db.execute('SELECT count(*),sum(amount) FROM orders').fetchone()
            require(count==wins==1 and db.execute('SELECT stock FROM goods').fetchone()[0]==0,'재고 수량 검증 실패')
            return dict(mode='stock',events=['마지막 재고 1개 · 두 DB 연결 동시 요청','1건 성공 · 1건 품절'],
                        count=count,gross=gross,ms=elapsed(start))


def incident(mode):
    """실습용 메모리 DB에만 오류를 주입한다. 잃어버린 ACK는 새 결제 없이 원본을 대조한다."""
    if mode=='stock':
        return contend()
    with closing(sqlite3.connect(':memory:')) as db:
        db.execute('CREATE TABLE orders(id INTEGER PRIMARY KEY,amount INTEGER)')
        sql='INSERT INTO orders VALUES(?,4500) ON CONFLICT DO NOTHING'
        start=time.perf_counter()
        require(mode in ('duplicate','ack','slow'),'실습 종류 확인 필요',400)
        with db:
            db.execute(sql,(1,))
            db.commit()
            if mode=='duplicate':
                added=sum(db.execute(sql,(1,)).rowcount for _ in range(4))
                events=['같은 주문 번호로 총 5회 요청',f'유일키로 {4-added}회 중복 차단']
            elif mode=='ack':
                events=['저장 후 접수 응답 폐기 · 결과 미확정']
                row=db.execute('SELECT amount FROM orders WHERE id=1').fetchone()
                events.append('원번호 재조회 · '+str(row[0])+'원 확인')
            else:
                db.create_function('delay',0,lambda:time.sleep(.18))
                db.execute('SELECT delay()').fetchone()
                events=['격리된 조회에 180ms 지연 주입','쿼리 종료 후 결과 확인']
        count,gross=db.execute('SELECT count(*),sum(amount) FROM orders').fetchone()
        return dict(mode=mode,events=events,count=count,gross=gross,ms=elapsed(start))

def put(table,k,old,new,now):
    spec=meter.put(table,k,old,new)
    spec['Item']['ttl']={'N':str(now//1000+86400)}
    return spec


def quota(db,table,now,task):
    """추가 기동 없이 1분에 부하 시험 두 회, 장애 시험 열 회까지만 허용한다."""
    record=meter.read(db,table,meter.KEY)
    b=meter.summary(record,now)
    require(b['enabled'] and b['left']>=300 and now-record.get('billAt',0)<10800000,
            '예산 확인이 필요합니다. 기록 재생을 이용하세요.',429)
    k='ops:quota:'+task
    old=meter.read(db,table,k)
    count=old.get('count',0) if old.get('minute')==now//60000 else 0
    require(count<(2 if task=='bench' else 10),'공동 실습 횟수 제한입니다. 다음 분에 시도하세요.',429)
    db.put_item(**put(table,k,old,dict(minute=now//60000,count=count+1),now))


def journey(db,table,now,data):
    """제한된 실습만 전용 호스트에 전달한다. 시간 연장, 전원 변경, 주문 재전송은 허용하지 않는다."""
    mode,seat,cups=data.get('mode'),data.get('seat'),data.get('cups')
    require(mode in ('seat','coffee','pay','delivery','none','retry','kafka') and type(seat) is str
            and re.fullmatch('[A-F][1-8]',seat) and type(cups) is int and 1<=cups<=6,'실습 선택값 오류',400)
    old=meter.read(db,table,stream.LEASE)
    sample=meter.read(db,table,'flow:sample')
    require(old.get('until',0)>now+60000 and sample.get('at',0)>max(now-18000,old.get('start',0))
        and sample.get('flink')=='RUNNING' and sample.get('version')==61,'분산 처리 서버 준비 또는 남은 시간을 확인하세요.')
    previous=old.get('practice',{}).get('id',0)
    require(data.get('previous',0)==previous,'이미 다른 요청이 접수됐습니다. 최근 실습을 조회하세요.')
    require(now-previous>=30000,'공동 실습은 30초마다 한 번 실행할 수 있습니다.',429)
    require(not previous or any(e['id']==previous and e['step']=='finish' for e in sample.get('practice',[])),
            '이전 실습의 결과 확인을 기다리고 있습니다.')
    request=dict(id=now,mode=mode,seat=seat,cups=cups)
    require(stream.change(db,table,old,dict(old,practice=request)),'최근 실행 내역을 다시 확인하세요.')
    return request


def handle(db,table,w,identity,data,now):
    """방문 키는 공개 응답에 넣지 않는다. 충돌한 장부 수정은 재조회한 뒤 사용자가 결정한다."""
    person=w['people'].get(identity)
    require(person and now-person['seen']<90000,'공동 매장에 먼저 연결하세요.',403)
    task=data.get('task')
    require(task in ('get','trace','fix','reset','fault','bench','journey'),'지원하지 않는 실습입니다.',400)
    if task=='trace':
        order=next((o for o in w['orders'] if o['no']==data.get('no')),None)
        if not order or 'trace' not in order:
            return {}
        return meter.read(db,table,'trace:'+order['trace']['id'])
    if task=='get':
        previous=meter.read(db,table,'ops:watch')
        if now-previous.get('at',0)>90000:
            try:
                db.put_item(**put(table,'ops:watch',previous,dict(at=now),now))
            except ClientError:
                pass
    k='ops:case:'+identity
    old=meter.read(db,table,k)
    state=dict(old) if old and now-old['at']<86400000 else dict(book=fixtures(now),rev=0)
    try:
        if task!='get':
            require(type(data.get('rev')) is int and data['rev']==state['rev'],'기록이 변경됐습니다. 다시 조회하세요.')
            if task=='reset':
                no=data.get('no')
                order=next((o for o in w['orders'] if o['no']==no),None)
                require(no is None or order is not None and type(no) is int,'주문이 없습니다.',400)
                state['book']=fixtures(now,order)
            elif task=='fix':
                # 읽었던 버전과 비교할 수 있도록 원본 문서의 중첩 목록을 공유하지 않는다.
                state['book']=json.loads(json.dumps(state['book']))
                reconcile(state['book'],data.get('no'),data.get('action'),now)
            else:
                require(person['role']=='dev','개발자 역할에서 실행하세요.',403)
                if task=='journey':
                    return dict(accepted=journey(db,table,now,data))
                if task=='bench':
                    n=data.get('size')
                    require(type(n) is int and n in (10,50,100),'허용된 부하만 실행하세요.',400)
                    quota(db,table,now,task)
                    state['bench']=dict(at=now,base=asyncio.run(batch(n,False)),index=asyncio.run(batch(n,True)))
                else:
                    require(data.get('mode') in ('duplicate','ack','slow','stock'),'실습 선택값 오류',400)
                    quota(db,table,now,task)
                    state['fault']=dict(at=now,**incident(data['mode']))
            state.update(at=now,rev=state['rev']+1)
            db.put_item(**put(table,k,old,state,now))
        return dict(state,book=report(state['book']))
    except ClientError as e:
        if e.response['Error']['Code']=='ConditionalCheckFailedException':
            raise Refused('다른 요청이 먼저 반영됐습니다. 실습 기록을 조회하세요.')
        raise
