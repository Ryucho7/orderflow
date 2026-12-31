"""62~69단계 June Pay 가상 거래. 금액은 정수 원이며 실제 계좌나 카드 정보를 받지 않는다."""
import hashlib
import json
import re
import secrets
import time
import urllib.request
import zlib
from datetime import date,timedelta
from botocore.exceptions import ClientError
from ledger import require,Refused,day
import meter

PREFIX='flow:batch:pay:'
TABLE='ryucho7-square-data'
HOOK='https://qbaljcmwjk.execute-api.ap-southeast-2.amazonaws.com/square/v1'
SHOPS=('cafe','food','show')
METHODS=('wallet','card','bank')
MODES=('unsafe','pessimistic','optimistic','conditional','redis','idem')


def valid(value,pattern):
    return isinstance(value,str) and bool(re.fullmatch(pattern,value))


def digest(value):
    return hashlib.sha256(value.encode()).hexdigest()


def token():
    return secrets.token_hex(12)


def amount(v,cap=200000):
    require(type(v) is int and 0<v<=cap,'금액 범위를 확인하세요.',400)
    return v


def business(w,now):
    """체험 영업일은 KST 오늘 이후로만 이동하며 실제 이벤트 시각과 분리한다."""
    return max(w['date'],day(now))


def fresh(owner,now):
    return dict(owner=owner,rev=0,cash=0,points=0,coupon=True,date=day(now),journal=[],bills={},audit=[],
                policies={m:dict(bp=b,cycle=c) for m,b,c in zip(SHOPS,[300,250,200],['1','2','week'])},
                requests=[],staff={},failures=[],batches=[],attempts=[],incidents=[])


def post(w,kind,ref,now,entries):
    """양수는 차변, 음수는 대변이다. 확정 분개는 그대로 두고 환불도 별도 역분개를 추가한다."""
    rows=[[k,n] for k,n in entries if n]
    require(rows and all(type(n) is int for k,n in rows) and sum(n for _,n in rows)==0,'차대 불일치',500)
    balance=w['cash']-sum(n for k,n in rows if k=='wallet')
    require(balance>=0,'가상 지갑 잔액이 부족합니다.')
    w['cash']=balance
    w['journal'].append(dict(no=len(w['journal'])+1,kind=kind,ref=ref,at=now,day=business(w,now),lines=rows,balance=balance))


def audit(w,actor,kind,ref,now,before,after):
    w['audit'].append(dict(actor=actor[:4]+'••••',kind=kind,ref=ref,at=now,before=before,after=after))


def rebuild(w,limit=None):
    """특정 순번까지 재생하여 모든 전표 및 저장 잔액을 대조한다."""
    totals={}
    for row in w['journal'][:limit]:
        require(sum(n for _,n in row['lines'])==0,'전표 불일치',500)
        for k,n in row['lines']:
            totals[k]=totals.get(k,0)+n
        require(-totals.get('wallet',0)==row['balance'],'잔액 불일치',500)
    if limit is None:
        require(-totals.get('wallet',0)==w['cash'],'원장 대조 필요',500)
    return totals


def due(d,cycle):
    start=date.fromisoformat(d)
    return str(start+timedelta(days=7-start.weekday() if cycle=='week' else int(cycle)))


def risk(w,shop,gross,now):
    """최근 60초의 시도·매장, 최근 승인 10건의 취소율과 직전 5분의 실패를 함께 평가한다."""
    attempts=[x for x in w['attempts'] if now-x[0]<60000]
    w['attempts']=(attempts+[[now,shop]])[-16:]
    approved=[b for b in w['bills'].values() if b.get('auth')][-10:]
    ratio=100*sum(bool(b['refund']) for b in approved)//len(approved) if len(approved)>=2 else 0
    w['failures']=[t for t in w['failures'] if now-t<300000][-10:]
    signals=[len(w['attempts']),ratio,gross,len({m for _,m in w['attempts']}),len(w['failures'])]
    weights=(35,30,55,30,45)
    flags=[i for i,(v,t) in enumerate(zip(signals,(4,50,50000,3,3))) if v>=t]
    return dict(signals=signals,score=min(100,sum(weights[i] for i in flags)),flags=flags)


def prepare(w,shop,gross,now,source=''):
    require(shop in SHOPS,'가맹점을 확인하세요.',400)
    amount(gross)
    require(len(w['bills'])<90,'실습 공간의 결제 건수 한도입니다.')
    ref=token()
    w['bills'][ref]=dict(id=ref,shop=shop,gross=gross,source=source,created=now,expires=now+300000,
                         state='ready',refund=0,paid=0,hold=False)
    return ref


def approve(w,b,params,now):
    """할인·포인트·수수료는 서버에서 계산한다. 승인 후 정책이 바뀌어도 원거래 조건은 유지한다."""
    require(b['state']=='ready' and b['expires']>now,'준비된 결제가 아니거나 만료됐습니다.')
    method=params.get('method')
    points=params.get('points',0)
    require(method in METHODS and type(points) is int and 0<=points<=max(0,w['points']),'수단 또는 포인트 확인 필요',400)
    use=params.get('coupon',False)
    require(type(use) is bool and (not use or w['coupon'] and b['gross']>=5000),'쿠폰 조건을 확인하세요.')
    discount=1000 if use else 0
    price=b['gross']-discount
    require(price>points,'포인트는 결제 금액 미만으로 사용하세요.')
    failed=params.get('decline') is True or method=='wallet' and price-points>w['cash']
    if failed:
        w['failures'].append(now)
    b.update(risk(w,b['shop'],price,now),method=method,at=now)
    if failed:
        b.update(state='declined',reason='테스트 거절' if params.get('decline') else '잔액 부족')
        return
    require(b['score']<30 or params.get('confirm') is True,'위험 요인이 있습니다. 추가 확인을 선택한 뒤 승인하세요.')
    rule=w['policies'][b['shop']]
    fee=price*rule['bp']//10000
    b.update(auth=secrets.token_hex(6).upper(),state='paid',day=business(w,now),coupon=discount,price=price,
             points=points,earned=(price-points)//100,bp=rule['bp'],fee=fee,net=price-fee,
             due=due(business(w,now),rule['cycle']),hold=b['score']>=50,refunds=[])
    post(w,'approve',b['id'],now,[(method,price-points),('promo',points),
                                ('due_'+b['shop'],-b['net']),('fee',-fee)])
    w['points']+=b['earned']-points
    if discount:
        w['coupon']=False


def refund(w,b,value,now,city_order=False):
    """누적 기준으로 비례 환불해 여러 번 나눠도 전액 취소 시 수수료와 포인트가 정확히 돌아온다."""
    require(b.get('auth') and b['state'] in ('paid','partial'),'환불할 수 없는 상태입니다.')
    require(city_order or not b.get('source','').startswith('city-'),'June City 주문판에서 접수 전 취소하세요.')
    price=b['price']
    amount(value,price-b['refund'])
    prev=b['refund']
    total=prev+value
    part=lambda n:n*total//price-n*prev//price
    fee,points,earned=map(part,(b['fee'],b['points'],b['earned']))
    post(w,'refund',b['id'],now,[('due_'+b['shop'],value-fee),('fee',fee),
                                    (b['method'],points-value),('promo',-points)])
    w['points']+=points-earned
    b['refunds'].append(dict(id=token(),at=now,day=business(w,now),amount=value,fee=fee,points=points))
    b.update(refund=total,state='void' if total==price else 'partial')
    if total==price:
        b['hold']=False
    if total==price and b['coupon']:
        w['coupon']=True


def owed(b):
    return b['net']-b['refund']+b['fee']*b['refund']//b['price']-b['paid']


def settlement(w,shop,now):
    """기지급 거래의 사후 환불은 다음 지급에서 상계하고 음수 잔액은 이월한다."""
    require(shop in SHOPS,'가맹점 확인 필요',400)
    values={b['id']:owed(b) for b in w['bills'].values() if b['shop']==shop and b.get('auth')
            and owed(b) and (owed(b)<0 or not b['hold'] and b['due']<=business(w,now))}
    return dict(shop=shop,items=values,total=sum(values.values()))


def propose(w,params,actor,now):
    """변경 전 내용과 금액을 고정한다. 다른 관리자의 확인 전에 지급하거나 보류를 해제하지 않는다."""
    what,shop,ref=params.get('what'),params.get('shop'),params.get('ref','')
    require(what in ('settle','release','policy','refund'),'승인 유형 확인 필요',400)
    if what=='settle':
        detail=settlement(w,shop,now)
        require(detail['total']>0,'지급 가능한 순액이 없습니다.')
    elif what=='policy':
        bp,cycle=params.get('bp'),params.get('cycle')
        require(shop in SHOPS and type(bp) is int and 0<=bp<=1000 and cycle in ('1','2','week'),'정책 값 확인 필요',400)
        detail=dict(shop=shop,old=w['policies'][shop].copy(),new=dict(bp=bp,cycle=cycle))
    else:
        b=invoice(w,ref)
        require(b.get('auth') and b['state']!='void','거래 상태를 확인하세요.')
        require(what!='release' or b['hold'],'보류된 거래가 아닙니다.')
        detail=dict(ref=ref,old=b['refund'],amount=amount(params.get('amount'),b['price']-b['refund']) if what=='refund' else b['price']-b['refund'])
    require(not any(x['state']=='waiting' and x['what']==what and x['detail']==detail for x in w['requests']),'동일한 승인 요청이 있습니다.')
    item=dict(id=token(),what=what,detail=detail,at=now,state='waiting',by=actor)
    w['requests'].append(item)
    return item['id']


def invoice(w,ref):
    require(valid(ref,'[0-9a-f]{24}') and ref in w['bills'],'거래를 확인하세요.',404)
    return w['bills'][ref]


def decide(w,p,actor,now):
    r=next((r for r in w['requests'] if r['id']==p.get('ref')),None)
    require(r and r['state']=='waiting','대기 중인 요청이 아닙니다.')
    require(actor!=r['by'] and w['staff'].get(actor)=='review','다른 승인자만 처리할 수 있습니다.',403)
    require(type(p.get('yes')) is bool,'결정 값을 확인하세요.',400)
    kind,d=r['what'],r['detail']
    if not p['yes']:
        r.update(state='rejected',atDecision=now)
        return 'reject',r['id']
    if kind=='policy':
        require(w['policies'][d['shop']]==d['old'],'정책이 변경됐습니다.')
        w['policies'][d['shop']]=d['new']
    elif kind=='settle':
        require(settlement(w,d['shop'],now)==d,'정산 대상이 바뀌었습니다. 거절 후 다시 요청하세요.')
        if p.get('fail') is True:
            r['failed']=r.get('failed',0)+1
            return 'failure',r['id']
        for ref,value in d['items'].items():
            w['bills'][ref]['paid']+=value
        post(w,'settle',r['id'],now,[('due_'+d['shop'],d['total']),('outgoing',-d['total'])])
        w['batches'].append(dict(id=r['id'],day=business(w,now),at=now,shop=d['shop'],amount=d['total'],count=len(d['items'])))
    else:
        b=invoice(w,d['ref'])
        require(b['refund']==d['old'],'환불액이 달라졌습니다.')
        if kind=='release':
            require(b['hold'],'이미 해제했습니다.')
            b['hold']=False
        else:
            refund(w,b,d['amount'],now)
    r.update(state='done',atDecision=now)
    return kind,d.get('ref',r['id'])


from copy import deepcopy
from datetime import datetime,timezone

ORIGIN='https://ryucho7.github.io'
BOOK='pay:book:'


def linked(db,p):
    """완료 영수증을 발행처에서 다시 조회한다. 기존 주문과 예매에는 쓰지 않는다."""
    visit=p.get('visit')
    require(valid(visit,'[a-f0-9]{64}'),'기존 주문이나 예매를 이용한 탭에서 열어 주세요.',403)
    if p.get('order'):
        row=db.get_item(TableName=TABLE,Key={'id':{'S':'board'}},ConsistentRead=True)['Item']
        orders=json.loads(zlib.decompress(row['data']['B']))['orders']
        for o in orders:
            if o['no']==p['order'] and o['stage']=='done' and o['owner']==digest(visit):
                return SHOPS[o['shop']],o['sum'],'order-'+str(o['no'])
    else:
        req=urllib.request.Request('https://qufdg3s0ej.execute-api.ap-southeast-2.amazonaws.com/api/mine',
                                   headers={'Origin':ORIGIN,'X-Visit':visit})
        with urllib.request.urlopen(req,timeout=4) as res:
            for t in json.load(res):
                if t['id']==p.get('ticket') and t['state']=='PAID' and datetime.fromisoformat(t['expires']).timestamp()>time.time():
                    return 'show',t['amount'],'ticket-'+digest(t['id'])[:12]
    raise Refused('본인의 유효한 완료 내역이 없습니다.',404)


def commit(db,changes):
    """거래 원장·멱등 응답·분석 이벤트를 한 번에 조건부 기록한다."""
    try:
        db.transact_write_items(TransactItems=[dict(Put=x) for x in changes])
    except ClientError as e:
        if e.response['Error']['Code']=='TransactionCanceledException':
            raise Refused('다른 거래가 먼저 반영됐습니다. 결과를 다시 조회하세요.',409)
        raise


def hook(db,p,now):
    """발행 시 고정한 비밀과 이벤트 번호로 수신자를 검증한다. 중복 수신은 기존 확인을 반환한다."""
    key='pay:notify:'+str(p.get('event'))
    msg=meter.read(db,TABLE,key)
    require(msg and secrets.compare_digest(msg['secret'],str(p.get('secret',''))),'수신 확인 불가',403)
    if not msg.get('received'):
        commit(db,[meter.put(TABLE,key,msg,dict(msg,received=now))])
    return dict(ack=p['event'],duplicate=bool(msg.get('received')))


def deliver(db,event,lost=False):
    """이용자가 주소를 바꿀 수 없는 고정 HTTPS 수신처로 전송한다."""
    msg=meter.read(db,TABLE,'pay:notify:'+event)
    data=json.dumps(dict(op='payHook',event=event,secret=msg['secret'])).encode()
    req=urllib.request.Request(HOOK,data,headers={'Origin':ORIGIN,'Content-Type':'application/json'})
    try:
        with urllib.request.urlopen(req,timeout=2) as res:
            out=json.load(res)
            if not lost and out.get('ack')==event:
                return 'duplicate' if out['duplicate'] else 'received'
    except (OSError,ValueError):
        pass
    return 'unknown'


def public(w,role,now):
    view={k:v for k,v in w.items() if k not in ('owner','staff','attempts','failures','invite')}
    view.update(day=business(w,now),balances=rebuild(w),settlements=[settlement(w,m,now) for m in SHOPS])
    view['requests']=[{k:v for k,v in r.items() if k!='by'} for r in w['requests']]
    if role=='owner':
        view['team']=w['staff']
    for bill in view['bills'].values():
        if role!='owner' and bill.get('auth'):
            bill['auth']=bill['auth'][:4]+'****'
    return view


def handle(db,p):
    now=int(time.time()*1000)
    if p['op']=='payHook':
        return hook(db,p,now)
    read=lambda k:meter.read(db,TABLE,k)
    require(valid(p.get('key'),'[a-f0-9]{64}'),'지갑 키 확인 필요',403)
    owner=digest(p['key'])
    actor=owner[:16]
    target=p.get('target') or actor
    require(valid(target,'[a-f0-9]{16}'),'주소 확인 필요',400)
    task=p.get('task')
    prior=read(BOOK+target)
    w=deepcopy(prior) or fresh(owner,now)
    role='owner' if actor==target and w['owner']==owner else w['staff'].get(actor)
    require(role or task=='join' and prior,'권한이 없습니다.',403)
    if task=='status':
        return dict(bill=invoice(public(w,role,now),p.get('ref')))
    if task=='bill':
        source=address(p.get('issuer'),actor)
        issuer=read(BOOK+source)
        require(issuer,'청구서가 없습니다.',404)
        bill=invoice(issuer,p.get('ref'))
        require(bill['state']=='ready' and bill['expires']>now,'이미 처리됐거나 만료된 결제입니다.')
        return dict(bill={k:bill[k] for k in ('shop','gross','expires')})
    if task=='state':
        report=read('flow:pay:stats')
        data=dict(code=actor,target=target,role=role,now=now,network=read(PREFIX+'head'),pipe=report,
                  live=now-report.get('at',0)<20000)
        if w['rev']!=p.get('rev') or p.get('day')!=business(w,now):
            data['book']=public(w,role,now)
        return data
    if task=='receipt':
        require(valid(p.get('lookup'),'[a-f0-9]{32}'),'요청 번호를 확인하세요.',400)
        return dict(result=read('pay:cmd:'+actor+p['lookup']).get('result'))
    require(role=='owner' or task=='join' or role=='review' and task=='decide','실행 권한이 없습니다.',403)
    nonce=p.get('token')
    require(valid(nonce,'[a-f0-9]{32}'),'요청 번호 확인 필요',400)
    key='pay:cmd:'+actor+nonce
    signature=digest(json.dumps(p,sort_keys=True))
    saved=read(key)
    if saved:
        require(saved['signature']==signature,'같은 요청 번호의 내용이 다릅니다.')
        return dict(saved['result'],replay=True)
    require(type(p.get('at')) is int and abs(now-p['at'])<300000,'요청 유효 시간이 지났습니다. 처리 내역을 확인하세요.')
    require(task=='join' or p.get('rev')==w['rev'],'다른 변경이 있습니다. 새로 확인하세요.')
    changes=[]
    def put(name,old,new):
        changes.append(meter.put(TABLE,name,old,new))
    if task=='race':
        mode=p.get('mode')
        lease=read('flow:lease')
        old=read(PREFIX+'race')
        require(mode in MODES and min(lease.get('until',0),lease.get('hard',0))>now+30000
                and now-read('flow:pay:stats').get('at',0)<20000,'분산 서버의 실행 시간을 확인하세요.')
        require(now-old.get('id',0)>=15000,'직전 실험 후 15초 간격으로 실행하세요.',429)
        put(PREFIX+'race',old,dict(id=now,mode=mode))
        result=dict(id=now,kind=task)
        put(key,{},dict(signature=signature,result=result))
        commit(db,changes)
        return result
    require(w['rev']<180 and len(json.dumps(w))<255000,'실습 공간의 한도에 도달했습니다.')
    ref=p.get('ref','')
    require(valid(ref,'(?:[a-f0-9]{24})?'),'거래 번호를 확인하세요.',400)
    idx=len(w['journal'])
    kind=task
    signals=[0]*5
    score=0
    shop=''
    n=0
    extra=[]
    out={}
    if task=='open':
        require(not prior,'이미 개설된 지갑입니다.')
    elif task=='charge':
        n=amount(p.get('amount'))
        ref=token()
        post(w,task,ref,now,[('cash',n),('wallet',-n)])
    elif task=='send':
        n=amount(p.get('amount'))
        peer=address(p.get('peer'),actor)
        old=read(BOOK+peer)
        require(old and old['rev']<175,'받을 지갑을 확인하세요.')
        dest=deepcopy(old)
        ref=token()
        post(w,'send',ref,now,[('wallet',n),('transfer',-n)])
        post(dest,'receive',ref,now,[('transfer',n),('wallet',-n)])
        extra=dest['journal'][-1]['lines']
        audit(dest,actor,'receive',ref,now,old['cash'],dest['cash'])
        dest['rev']+=1
        put(BOOK+peer,old,dest)
    elif task=='prepare':
        shop,n,source=linked(db,p) if 'visit' in p or 'order' in p or 'ticket' in p else (p.get('shop'),p.get('amount'),'')
        ref=prepare(w,shop,n,now,source)
        if source:
            link='pay:source:'+source
            old=read(link)
            require(not old or not old.get('paid') and old['expires']<=now,'이미 연결된 영수증입니다.')
            put(link,old,dict(ref=ref,expires=now+300000))
    elif task=='approve':
        if p.get('issuer') and p['issuer']!=actor:
            peer=address(p['issuer'],actor)
            old=read(BOOK+peer)
            require(old and old['rev']<180 and len(w['bills'])<90 and ref not in w['bills'],'요청한 청구서를 확인하세요.')
            dest=deepcopy(old)
            b=w['bills'][ref]=invoice(dest,ref).copy()
            dest['bills'][ref].update(state='external',at=now)
            dest['rev']+=1
            audit(dest,actor,'external',ref,now,'ready','external')
            put(BOOK+peer,old,dest)
        else:
            b=invoice(w,ref)
        approve(w,b,p,now)
        if b['state']=='declined':
            kind='declined'
            if p.get('issuer') and p['issuer']!=actor:
                dest['bills'][ref]['state']='declined'
                changes[-1]=meter.put(TABLE,BOOK+peer,old,dest)
        elif b['source']:
            link='pay:source:'+b['source']
            old=read(link)
            require(old.get('ref')==ref and not old.get('paid'),'영수증이 이미 처리됐습니다.')
            put(link,old,dict(old,paid=True))
        signals,score=b['signals'],b['score']
        if score>=30 or kind=='declined':
            w['incidents'].append(dict(ref=ref,at=now,score=score,flags=b['flags'],state=kind))
    elif task=='refund':
        b=invoice(w,ref)
        require(b.get('price',50000)<50000,'5만 원 이상 원거래는 별도 승인 요청이 필요합니다.')
        refund(w,b,p.get('amount'),now)
    elif task=='advance':
        w['date']=str(date.fromisoformat(business(w,now))+timedelta(days=amount(p.get('days'),7)))
    elif task=='propose':
        ref=propose(w,p,actor,now)
    elif task=='decide':
        kind,ref=decide(w,p,actor,now)
        if kind=='settle':
            n,shop=w['batches'][-1]['amount'],w['batches'][-1]['shop']
    elif task=='invite':
        require(p.get('role') in ('read','review'),'권한 확인 필요')
        out['invite']=secrets.token_hex(16)
        w['invite']=dict(hash=digest(out['invite']),until=now+300000,role=p['role'])
    elif task=='join':
        invite=w.get('invite',{})
        require(actor!=target and invite.get('until',0)>now and invite['hash']==digest(str(p.get('invite'))),'만료되거나 사용한 초대입니다.',403)
        w['staff'][actor]=invite['role']
        del w['invite']
    elif task=='revoke':
        w['staff'].pop(address(p.get('peer'),actor),None)
        w.pop('invite',None)
    elif task=='resend':
        bill=invoice(w,ref)
        require(bill.get('event'),'전송할 이벤트가 없습니다.')
        out['event']=bill['event']
    else:
        raise Refused('작업 확인 필요',400)
    rebuild(w)
    entry=w['bills'].get(ref,{})
    if kind in ('approve','declined','refund'):
        n=entry['refunds'][-1]['amount'] if kind=='refund' else entry.get('price',entry['gross'])
        shop=entry['shop']
        event=out['event']=entry['event']=token()
        put('pay:notify:'+event,{},dict(secret=token(),kind=kind,ref=ref,amount=n))
    if kind in ('charge','approve','declined','refund','send','settle','release'):
        head=read(PREFIX+'head')
        seq=head.get('seq',0)+1
        lines=[line for j in w['journal'][idx:] for line in j['lines']]+extra
        row=dict(seq=seq,kind=kind,at=now,amount=n,shop=shop,score=score)
        put(PREFIX+'head',head,dict(seq=seq,rows=[row]+head.get('rows',[])[:11]))
        put(PREFIX+str(seq),{},dict(seq=seq,kind=kind,signals=signals,lines=lines))
        out['seq']=seq
        if entry:
            entry.setdefault('events',[]).append(seq)
    def snapshot(book):
        bill=book.get('bills',{}).get(ref,{})
        return dict(cash=book.get('cash',0),refund=bill.get('refund',0),state=bill.get('state',''),hold=bill.get('hold',False),
                    day=book.get('date'),rev=book.get('rev',0))
    w['rev']+=1
    first,last=snapshot(prior),snapshot(w)
    if kind in ('settle','policy','advance','release','refund','failure','reject','propose'):
        for snap,src in ((first,prior),(last,w)):
            snap.update(policies=src.get('policies'),paid=sum(b['amount'] for b in src.get('batches',[])),
                        waiting=sum(r['state']=='waiting' for r in src.get('requests',[])))
    if kind in ('join','revoke'):
        peer=actor if kind=='join' else p['peer']
        first['role']=prior['staff'].get(peer)
        last['role']=w['staff'].get(peer)
    audit(w,actor,kind,ref,now,first,last)
    put(BOOK+target,prior,w)
    result=dict(kind=kind,ref=ref,rev=w['rev'],**out)
    put(key,{},dict(signature=signature,result=result))
    commit(db,changes)
    if out.get('event'):
        result['webhook']=deliver(db,out['event'],p.get('lost') is True)
    return result


def address(value,actor):
    require(valid(value,'[0-9a-f]{16}') and value!=actor,'다른 지갑 주소를 확인하세요.',400)
    return value
