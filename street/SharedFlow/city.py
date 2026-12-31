"""70~87단계 June City. 기존 주문판과 분리된 공개 합성 상권과 본인 June Pay를 원자적으로 연결한다."""
import base64
from collections import Counter
from copy import deepcopy
import hashlib
import json
import math
import secrets
import time

import jwt
import citylab
import meter
import payflow as pay
from ledger import day,require,Refused

TABLE=pay.TABLE
MAIN='june:city:v1'
EVENT='flow:batch:city:'
ISSUER='https://ryucho7.github.io/june-city/'
CATALOG=[
 ('아메리카노',3500,'카페 원두 커피'),('바닐라 라떼',4800,'카페 우유 커피'),('버터 소금빵',3200,'베이커리 디저트'),
 ('토마토 파스타',11500,'식당 양식 면'),('레몬 에이드',4300,'카페 과일 탄산'),('치킨 샐러드',7900,'식당 닭고기 채소'),
 ('불고기 덮밥',9500,'식당 한식 밥'),('미니 만두',4000,'식당 사이드 한식'),('초코 쿠키',2800,'베이커리 디저트'),('딸기 케이크',6200,'베이커리 디저트')]
CHANNELS=('pos','kiosk','table','mobile','delivery','market')
NEXT={'paid':'cooking','cooking':'ready','ready':'done'}
BASE=1


def clock():
    return time.time_ns()//1000000


def fresh(now):
    return dict(rev=0,seq=0,orders=[],stock=[18]*len(CATALOG),sold=[0]*len(CATALOG),
                day=day(now),net=0,count=0,void=0,channels={},stores={},hours={},durations=[],events=[],traces=[],ranks=[],claims=0)


def keydoc(db,k):
    return meter.read(db,TABLE,k)


def put(k,old,new,ttl=None):
    spec=meter.put(TABLE,k,old,new)
    if ttl:
        spec['Item']['ttl']={'N':str(ttl//1000)}
    return spec


def idp(db,p,actor,now):
    """고정된 동일 출처 공개 클라이언트에서만 일회용 PKCE 코드와 짧은 멤버십 토큰을 교환한다."""
    key='june:sign:v1'
    record=keydoc(db,key)
    if not record:
        record=dict(secret=secrets.token_hex(32))
        pay.commit(db,[put(key,{},record)])
    secret=record['secret']
    client=p.get('client')
    if p['task'] in ('authorize','token'):
        require(client in ('pos','mobile') and p.get('redirect')==ISSUER,'등록된 앱에서 시작하세요.',403)
        if p['task']=='authorize':
            require(pay.valid(p.get('challenge'),'[A-Za-z0-9_-]{43}') and p.get('consent') is True,'멤버십 동의가 필요합니다.',403)
            code=secrets.token_hex(24)
            data=dict(actor=actor,client=client,expires=now+90000,challenge=p['challenge'])
            pay.commit(db,[put('june:oauth:'+pay.digest(code),{},data,now+180000)])
            return dict(code=code)
        require(pay.valid(p.get('code'),'[0-9a-f]{48}') and pay.valid(p.get('verifier'),'[0-9a-f]{64}'),'코드 형식 오류',400)
        name='june:oauth:'+pay.digest(p['code'])
        current=keydoc(db,name)
        proof=base64.urlsafe_b64encode(hashlib.sha256(p['verifier'].encode()).digest()).decode().rstrip('=')
        require(current.get('expires',0)>now and current.get('actor')==actor and current['client']==client and
                secrets.compare_digest(proof,current['challenge']),'사용했거나 유효하지 않은 코드입니다.',403)
        pay.commit(db,[put(name,current,{'spent':True},now+180000)])
        payload=dict(sub=actor,iss=ISSUER,aud='june-city',scope='club',iat=now//1000,exp=now//1000+1800)
        return dict(access_token=jwt.encode(payload,secret,algorithm='HS256'),token_type='Bearer',expires_in=1800)
    try:
        claims=jwt.decode(p.get('access',''),secret,algorithms=['HS256'],audience='june-city',issuer=ISSUER,
                          options={'require':['exp','iat','sub']})
        require(claims['sub']==actor and claims['scope']=='club','다른 지갑의 멤버십입니다.',403)
    except jwt.InvalidTokenError:
        raise Refused('멤버십을 다시 연결하세요.',403)
    return dict(member=actor[:6],expires=claims['exp']*1000)


def adapt(p):
    """채널별 수량과 코드 표현을 통합한다. 클라이언트가 보낸 가격은 승인에 사용하지 않는다."""
    ch=p.get('channel')
    require(ch in CHANNELS and type(p.get('table')) is int and 1<=p['table']<=20,'주문 채널 또는 테이블을 확인하세요.',400)
    if ch in ('delivery','market'):
        raw=p.get('lines')
        require(type(raw) is list and len(raw)<=10 and all(isinstance(x,dict) for x in raw))
        rows=[[r.get('sku'),r.get('count'),r.get('extra')] for r in raw]
    else:
        rows=p.get('items')
    require(type(rows) is list and 1<=len(rows)<=10,'상품을 선택하세요.',400)
    for r in rows:
        require(type(r) is list and len(r)==3 and all(type(x) is int for x in r) and 0<=r[0]<len(CATALOG)
                and 1<=r[1]<=6 and r[2] in (0,1,2),'메뉴와 옵션을 확인하세요.',400)
    require(len(set(i for i,n,m in rows))==len(rows) and sum(n for i,n,m in rows)<=6,'주문은 최대 6개입니다.')
    return rows


def replenish(w,o):
    for sku,n,extra in o['items']:
        w['stock'][sku]+=n


def project(w,now):
    """자정에는 통계만 넘기고 미처리 주문과 재고는 보존한다."""
    if w['day']!=day(now):
        w.update(day=day(now),net=0,count=0,void=0,channels={},stores={},sold=[0]*len(CATALOG),claims=0,durations=[])
    for o in w['orders']:
        if o['state']=='reserved' and o['until']<=now:
            replenish(w,o)
            o.update(state='expired',updated=now)


def profile(db,actor):
    return keydoc(db,'june:member:'+actor)


def member_changes(db,actor,old,changes,**props):
    changes.append(put('june:member:'+actor,old,dict(old,**props)))


def payment(db,p,w,o,actor,now,changes,refund=False):
    """공동 주문·회계·분석 송신함을 단일 커밋으로 묶는다. 외부 상태 미확정 시 자동 승인하지 않는다."""
    require(o['actor']==actor,'원 주문자만 결제·취소 가능합니다.',403)
    code=actor[:16]
    old=keydoc(db,pay.BOOK+code)
    book=deepcopy(old) or pay.fresh(actor,now)
    require(book['owner']==actor and book['rev']<180 and len(json.dumps(book))<255000,'지갑 사용 한도를 확인하세요.')
    n=o['amount']
    shop='food' if any(i in (3,5,6,7) for i,q,x in o['items']) else 'cafe'
    if refund:
        b=pay.invoice(book,o['bill'])
        require(b['source']=='city-'+o['id'] and b['refund']==0,'원승인 상태를 다시 확인하세요.')
        pay.refund(book,b,n,now,city_order=True)
        replenish(w,o)
        w['void']+=1
        o.update(state='cancel',updated=now)
    else:
        require(p.get('method') in pay.METHODS,'결제 수단을 선택하세요.')
        ref=pay.prepare(book,shop,n,now,'city-'+o['id'])
        b=book['bills'][ref]
        pay.approve(book,b,dict(method=p['method'],confirm=p.get('confirm') is True),now)
        require(b['state']=='paid',b.get('reason','승인되지 않았습니다.'))
        o.update(bill=ref,state='paid',method=b['method'],updated=now,paidAt=now)
        w['count']+=1
    kind='refund' if refund else 'approve'
    pay.rebuild(book)
    book['rev']+=1
    pay.audit(book,actor,kind,b['id'],now,old.get('cash',0),book['cash'])
    head=keydoc(db,pay.PREFIX+'head')
    seq=head.get('seq',0)+1
    b.setdefault('events',[]).append(seq)
    row=dict(seq=seq,kind=kind,at=now,amount=n,shop=shop,score=0 if refund else b['score'])
    changes.extend([put(pay.BOOK+code,old,book),put(pay.PREFIX+'head',head,dict(seq=seq,rows=[row]+head.get('rows',[])[:11])),
                    put(pay.PREFIX+str(seq),{},dict(seq=seq,kind=kind,signals=[0]*5 if refund else b['signals'],lines=book['journal'][-1]['lines']))])
    delta=-1 if refund else 1
    w['net']+=delta*n
    hour=str((now//3600000+9)%24)
    hours=w.setdefault('hours',{})
    hours[hour]=hours.get(hour,0)+delta*n
    for k,label in [('channels',o['channel']),('stores',str(o['region']))]:
        w[k][label]=w[k].get(label,0)+delta*n
    for i,q,x in o['items']:
        w['sold'][i]+=q*delta


def order(db,p,w,actor,now,changes):
    """Try에서 재고만 잡고 Confirm에서 결제한다. 별도 단말의 승인 없는 주문은 5분 뒤 해제한다."""
    task=p['task']
    if task in ('order','reserve'):
        rows=adapt(p)
        require(type(p.get('confirm',False)) is bool and type(p.get('coupon',False)) is bool,'할인과 확인 값을 확인하세요.',400)
        require(p.get('catalog')==BASE,'가격표가 변경됐습니다. 다시 담아 주세요.')
        require(sum(r['state'] in ('reserved','paid','cooking','ready') for r in w['orders'])<50,'처리 중인 주문이 많습니다.')
        require(sum(r['actor']==actor and r['state']=='reserved' for r in w['orders'])<5,'대기 주문을 먼저 처리하세요.')
        gross=sum((CATALOG[i][1]+[0,500,2500][x])*n for i,n,x in rows)
        require(gross<50000,'도시 체험은 한 주문 5만 원 미만입니다.')
        coupon=0
        if p.get('coupon') is True:
            require(task=='order','쿠폰은 즉시 결제 시 사용할 수 있습니다.')
            idp(db,p,actor,now)
            member=profile(db,actor)
            require(member.get('day')==day(now) and not member.get('used'),'사용할 쿠폰이 없습니다.')
            coupon=1000
            member_changes(db,actor,member,changes,used=True)
        for i,n,x in rows:
            require(w['stock'][i]>=n,CATALOG[i][0]+' 재고가 부족합니다. 주문은 반영되지 않았습니다.')
            w['stock'][i]-=n
        require(type(p.get('region')) is int and 1<=p['region']<=4)
        w['seq']+=1
        o=dict(id=secrets.token_hex(12),no=w['seq'],actor=actor,items=rows,channel=p['channel'],table=p['table'],
               region=p['region'],created=now,updated=now,gross=gross,discount=coupon,amount=gross-coupon,
               state='reserved',until=now+300000,history=[['reserved',now]])
        w['orders'].insert(0,o)
        if task=='order':
            payment(db,p,w,o,actor,now,changes)
    else:
        o=next((r for r in w['orders'] if r['id']==p.get('id')),None)
        require(o and o['state']==p.get('stage'),'다른 단말에서 처리했거나 보관 기간이 지났습니다.')
        state=o['state']
        if task=='next':
            require(state in NEXT,'이미 완료됐습니다.')
            nxt='road' if state=='ready' and o['channel']=='delivery' else NEXT[state]
            o.update(state=nxt,updated=now)
        elif task=='arrive':
            require(state=='road')
            o.update(state='done',updated=now)
        elif task=='confirm':
            require(state=='reserved' and o['until']>now,'예약이 만료됐습니다.')
            payment(db,p,w,o,actor,now,changes)
        elif task=='cancel':
            require(o['actor']==actor and state in ('reserved','paid'),'접수 전 본인 주문만 취소할 수 있습니다.')
            if state=='reserved':
                replenish(w,o)
                o.update(state='cancel',updated=now)
            else:
                payment(db,p,w,o,actor,now,changes,True)
        else:
            require(False,'지원하지 않는 주문 작업입니다.',400)
        if o['state']=='ready':
            w['durations']=([now-o['paidAt']]+w['durations'])[:60]
    if o['history'][-1][0]!=o['state']:
        o['history'].append([o['state'],now])
    active=[r for r in w['orders'] if r['state'] not in ('done','cancel','expired')]
    closed=[r for r in w['orders'] if r['state'] in ('done','cancel','expired')][:24]
    w['orders']=sorted(active+closed,key=lambda r:-r['no'])
    return o

def timeline(w,actor,now,member):
    """타인의 지갑 키, 승인번호, 개인 식별자를 전송하지 않는다."""
    obj={k:v for k,v in w.items() if k!='orders'}
    obj['orders']=[dict({k:v for k,v in o.items() if k not in ('actor','bill')},mine=o['actor']==actor) for o in w['orders']]
    return dict(board=obj,now=now,profile=member,menu=CATALOG,catalog=BASE)


def reconcile(db,w,actor):
    """최근 본인 주문의 POS 영수증, PG, 주문, 장부 차변을 독립적으로 합산한다."""
    book=keydoc(db,pay.BOOK+actor[:16])
    values=[]
    for o in w['orders']:
        if o['actor']!=actor or not o.get('bill'):
            continue
        b=book.get('bills',{}).get(o['bill'],{})
        pg=b.get('price',0)-b.get('refund',0)
        rows=[j for j in book.get('journal',[]) if j['ref']==o['bill']]
        acc=sum(n for row in rows for name,n in row['lines'] if name in pay.METHODS)
        receipt=keydoc(db,'june:pos:'+o['id'])
        values.append([o['no'],receipt.get('net'),pg,0 if o['state']=='cancel' else o['amount'],acc])
        if len(values)>=8:
            break
    return values


def private(db,p,w,actor,now,changes):
    """관리 실험과 장애 게임은 개인별로 분리하며 가상 중복 취소는 별도 검토 키가 필요하다."""
    target=p.get('target') or actor[:16]
    require(pay.valid(target,'[0-9a-f]{16}'),'검토 대상 형식 오류',400)
    name='june:lab:'+target
    old=keydoc(db,name)
    other=target!=actor[:16]
    if other:
        require(p.get('action')=='allow' and old.get('until',0)>now and
                old.get('secret')==pay.digest(str(p.get('proof'))),'승인 요청이 만료됐습니다.',403)
    else:
        require(p.get('action')!='allow','다른 지갑에서 승인하세요.',403)
    lab=deepcopy(old) or citylab.init()
    require(p.get('labRev')==lab['rev'],'실습 상태가 바뀌었습니다. 새로 조회하세요.')
    extra={}
    if p['action']=='reset':
        lab=dict(citylab.init(),rev=lab['rev'])
    elif p['action']=='request':
        require(lab['pending'],'먼저 중복 승인 취소를 요청하세요.')
        proof=secrets.token_hex(16)
        lab.update(secret=pay.digest(proof),until=now+300000)
        extra=dict(proof=proof,target=target,rev=lab['rev']+1,i=lab['pending'][0])
    else:
        if other:
            require(p.get('i')==lab['pending'][0])
            lab.pop('secret')
        citylab.mutate(lab,p,now,other)
    lab['rev']+=1
    changes.append(put(name,old,lab,now+7*86400000))
    if p['action']=='answer' and lab['mission'].get('done'):
        rank=dict(lab['scores'][0],name='운영자 '+actor[:4])
        w['ranks']=sorted(w['ranks']+[rank],key=lambda v:(-v['score'],v['seconds']))[:10]
        return True,extra
    return False,extra


def trace_row(w,before,o,event,task,now,elapsed):
    """공개 주문의 트랜잭션 전후만 보관한다. 지갑 키와 결제 식별값은 노출하지 않는다."""
    source=before or fresh(now)
    prev=next((r['state'] for r in source['orders'] if r['no']==event['order']),'')
    return dict(id=secrets.token_hex(16),seq=w['rev'],at=now,task=task,compute=round(elapsed,2),
                order=event['order'],stage=event['state'],prev=prev,amount=event['amount'],channel=event['channel'],
                net=[source['net'],w['net']],stock=w['stock'][:],prior=source['stock'][:],
                active=sum(x['state'] not in ('done','cancel','expired') for x in w['orders']))


def handle(db,p):
    started=time.perf_counter()
    now=clock()
    require(pay.valid(p.get('key'),'[0-9a-f]{64}'),'지갑 식별값을 확인하세요.',403)
    actor=pay.digest(p['key'])
    task=p.get('task')
    require(type(task) is str,'작업을 확인하세요.',400)
    if task in ('authorize','token','member'):
        return idp(db,p,actor,now)
    if task=='receipt':
        require(pay.valid(p.get('lookup'),'[a-f0-9]{32}'),'요청 번호를 확인하세요.',400)
        return dict(result=keydoc(db,'june:cmd:'+actor+p['lookup']).get('result'))
    prior=keydoc(db,MAIN)
    w=deepcopy(prior) or fresh(now)
    project(w,now)
    if task=='state':
        stats=keydoc(db,'flow:pay:stats')
        result=dict(now=now,rev=w['rev'],pipe=stats.get('city',{}),live=now-stats.get('at',0)<20000)
        if not prior or p.get('rev')!=w['rev'] or p.get('day')!=w['day'] or w['orders']!=prior['orders']:
            result.update(timeline(w,actor,now,profile(db,actor)))
        return result
    if task=='lab':
        return dict(lab=citylab.public(keydoc(db,'june:lab:'+actor[:16]) or citylab.init()),
                    member=actor[:6],actual=reconcile(db,w,actor))
    if task=='forecast':
        i=p.get('index')
        require(type(i) is int and 0<=i<len(CATALOG))
        return dict(model=citylab.model(w,i,p.get('rain') is True),recommend=citylab.recommend(w,i,actor))
    token=p.get('token')
    require(pay.valid(token,'[0-9a-f]{32}'),'요청 번호가 필요합니다.',400)
    key='june:cmd:'+actor+token
    sig=pay.digest(json.dumps({k:v for k,v in p.items() if k!='access'},sort_keys=True))
    receipt=keydoc(db,key)
    if receipt:
        require(receipt['sig']==sig,'동일 번호의 내용이 달라졌습니다.')
        return dict(receipt['result'],replay=True)
    require(type(p.get('at')) is int and -300000<=now-p['at']<=86400000,'24시간이 지난 요청입니다. 내역을 확인하세요.')
    changes=[]
    update=True
    result=dict(task=task)
    o={}
    if task=='draw':
        lease=keydoc(db,'flow:lease')
        stats=keydoc(db,'flow:pay:stats')
        require(now-stats.get('at',0)<20000 and min(lease.get('until',0),lease.get('hard',0))>now+30000,'분산 서버에 먼저 참여하세요.')
        require(now-w.get('lastDraw',0)>=30000,'공동 실험은 30초 간격으로 진행합니다.',429)
        w['lastDraw']=now
    elif task=='practice':
        update,extra=private(db,p,w,actor,now,changes)
        result.update(extra)
    elif task=='claim':
        idp(db,p,actor,now)
        record=profile(db,actor)
        require(record.get('day')!=day(now),'오늘 이미 받은 쿠폰입니다.')
        require(w['claims']<1000,'오늘 준비한 1,000장이 소진됐습니다.')
        w['claims']+=1
        member_changes(db,actor,record,changes,day=day(now),rank=w['claims'],used=False)
        result.update(rank=w['claims'])
    elif task=='supply':
        i=p.get('index')
        require(type(i) is int and 0<=i<len(CATALOG) and type(p.get('qty')) is int and 1<=p['qty']<=80)
        require(w['rev']==p.get('rev') and w['stock'][i]+p['qty']<=150,'상품의 현재 재고를 다시 확인하세요.')
        w['stock'][i]+=p['qty']
        result.update(index=i,qty=p['qty'])
    elif task=='close':
        require(not any(o['actor']==actor and o['state']=='reserved' for o in w['orders']),'예약을 확정하거나 해제하세요.')
        rows=reconcile(db,w,actor)
        require(rows and all(len(set(row[1:]))==1 for row in rows),'내 주문 대사가 필요합니다.')
        result.update(count=len(rows),net=sum(x[1] for x in rows))
        update=False
    else:
        o=order(db,p,w,actor,now,changes)
        result.update(no=o['no'],id=o['id'],state=o['state'])
        if task in ('confirm','order','cancel') and o.get('bill'):
            name='june:pos:'+o['id']
            old=keydoc(db,name)
            require(bool(old)==(task=='cancel'),'원영수증 대조가 필요합니다.')
            changes.append(put(name,old,dict(net=0 if task=='cancel' else o['amount'],at=now)))
    if update:
        w['rev']+=1
        # 원장과 같은 커밋으로 순번을 발급한다. 이벤트에는 지갑, 접근 토큰, 결제번호를 넣지 않는다.
        state=o.get('state',task)
        amount=o.get('amount',0) if state=='paid' else -o['amount'] if state=='cancel' and o.get('bill') else 0
        row=dict(seq=w['rev'],at=now,occurred=min(now,p['at']) if task in ('reserve','order') else now,
                 state=state,order=o.get('no',0),channel=o.get('channel',''),amount=amount,region=o.get('region',0),
                 rank=result.get('rank',0),day=day(now))
        w['events']=([row]+w['events'])[:45]
        trace=trace_row(w,prior,o,row,task,now,(time.perf_counter()-started)*1000)
        w['traces']=([trace]+w['traces'])[:32]
        result.update(seq=w['rev'],trace=trace['id'])
        changes.extend([put(MAIN,prior,w),put(EVENT+str(w['rev']),{},row)])
    changes.append(put(key,{},dict(sig=sig,result=result),now+3*86400000))
    try:
        pay.commit(db,changes)
    except Refused as exc:
        # 두 탭이 같은 미확정 명령을 동시에 재전송한 경우 커밋된 영수증을 우선한다.
        saved=keydoc(db,key)
        if saved and saved['sig']==sig:
            return dict(saved['result'],replay=True)
        raise exc
    return result
