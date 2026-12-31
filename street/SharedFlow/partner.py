"""88~90단계 업체별 입력을 기존 주문 형식으로 정규화하고 계약과 읽기 결과를 독립 검증한다."""
import hmac
import json
import re
import xml.etree.ElementTree as xml
from ledger import require,Refused
import payflow as pay
import city

FORMATS=('json','xml','fixed')
PHASES=[0,5,20,50,100]
FIELDS={'v1':('sku','qty'),'v2':('product','count')}


def normalize(fmt,version,text):
    require(fmt in FORMATS and isinstance(version,str) and version in FIELDS and isinstance(text,str) and 0<len(text.encode())<=512,'업체 규격을 확인하세요.',400)
    a,b=FIELDS[version]
    try:
        if fmt=='json':
            def pairs(rows):
                if len(rows)!=len(dict(rows)):
                    raise ValueError()
                return dict(rows)
            doc=json.loads(text,object_pairs_hook=pairs)
            require(type(doc) is dict and type(doc[a]) is int and type(doc[b]) is int,'상품·수량은 정수입니다.',400)
            sku,qty=doc[a],doc[b]
        elif fmt=='xml':
            require('<!' not in text and '<?' not in text and '&' not in text,'단순 주문 요소만 입력하세요.',400)
            root=xml.fromstring(text)
            require(root.tag=='order' and sorted(x.tag for x in root)==sorted([a,b]),'주문 요소가 다릅니다.',400)
            sku,qty=int(root.findtext(a)),int(root.findtext(b))
        else:
            require(re.fullmatch('[0-9]{5}',text) and version=='v1','고정 길이는 V1의 숫자 다섯 자리입니다.',400)
            sku,qty=int(text[:3]),int(text[3:])
        require(0<=sku<len(city.CATALOG) and 1<=qty<=6,'상품은 0~9, 수량은 1~6입니다.',400)
    except (ValueError,TypeError,KeyError,xml.ParseError):
        raise Refused('업체 본문 또는 필드 매핑이 일치하지 않습니다.',400)
    return [sku,qty,0]


def contract(mode):
    """10개 앱과 20개 업체의 합성 소비자 계약을 실행한다. 기존 필드를 바꾸면 공개 전환을 차단한다."""
    require(mode in ('optional','required','remove','string','default','code','v2'),'변경 유형을 확인하세요.',400)
    rows=[]
    for i in range(30):
        client=('앱 '+str(i+1)) if i<10 else '업체 '+str(i-9)
        request=dict(sku=i%10,qty=1)
        if i%3==0:
            request['store']=1
        # V1 기대값은 고정해 가격·기본값이 바뀌어도 실제 응답과 동시에 바뀌지 않게 한다.
        golden=[3500,4800,3200,11500,4300,7900,9500,4000,2800,6200]
        expected=dict(amount=golden[i%10],state='paid',store=1)
        rows_in=city.adapt(dict(channel='market',table=request.get('store',1),
                         lines=[dict(sku=request['sku'],count=request['qty'],extra=0)]))
        actual=dict(amount=sum(city.CATALOG[k][1]*n for k,n,_ in rows_in),state='paid',store=request.get('store',1))
        status=200
        if mode=='optional':
            actual['memo']=''
        if mode=='required' and 'store' not in request:
            status=400
        if mode=='remove':
            actual.pop('state')
        if mode=='string':
            actual['amount']=str(actual['amount'])
        if mode=='default' and 'store' not in request:
            actual['store']=2
        if mode=='code':
            status=201
        issues=['HTTP '+str(status)] if status!=200 else []
        for key,v in expected.items():
            if key not in actual:
                issues.append(key+' 삭제')
            elif type(actual[key])!=type(v):
                issues.append(key+' 타입 변경')
            elif actual[key]!=v:
                issues.append(key+' 의미 변경')
        rows.append(dict(name=client,issues=issues,http=status,request=request,expected=expected,actual=actual))
    return dict(mode=mode,blocked=sum(bool(r['issues']) for r in rows),rows=rows)


def shadow(board,drift,percent):
    """현재 공동 주문을 두 조회 구현에 투영한다. 원본과 결제 API에는 쓰지 않는다."""
    require(type(percent) is int and percent in PHASES)
    source=board.get('orders',[])[:20]
    sample=not source
    if sample:
        source=[dict(no=1,amount=3500,discount=0,gross=3500,state='paid')]
    diffs=[]
    candidate=[]
    for r in source:
        old=r['amount'] if r['state'] not in ('expired','reserved','cancel') else 0
        new=r['gross']-r['discount'] if r['state'] not in ('expired','reserved','cancel') else 0
        if drift and not candidate:
            new+=100
        if new!=old:
            diffs.append([r['no'],old,new])
        candidate.append([r['no'],old,new])
    pct=0 if diffs else percent
    # 100개의 가상 조회를 분할하고 응답에 사용한 구현을 기록한다.
    replies=[candidate[i%len(candidate)][2 if i<pct else 1] for i in range(100)]
    return dict(phase=pct,observed=len(source),sample=sample,diffs=diffs,replies=sum(replies),rollback=bool(diffs))


def process(db,p,actor,now,desk,changes,result):
    task=p['task']
    if task=='schema':
        data=contract(p.get('mode'))
        desk['contract']=dict(mode=data['mode'],blocked=data['blocked'])
        if data['blocked']:
            desk['phase']=0
        return
    if task=='shift':
        require(not desk['contract']['blocked'],'호환성 위험을 먼저 해결하세요.')
        index=PHASES.index(desk['phase'])
        pct=0 if p.get('reset') else PHASES[min(index+1,len(PHASES)-1)]
        view=shadow(city.keydoc(db,city.MAIN),p.get('fault') is True,pct)
        desk.update(shadow=view,phase=view['phase'])
        return
    if task=='rotate':
        desk['secret']=pay.token()+pay.token()
        return
    require(task=='partner')
    fmt=p.get('format')
    version=p.get('version')
    external=p.get('external')
    payload=p.get('payload')
    sign=p.get('sign')
    require(fmt in FORMATS and isinstance(version,str) and version in FIELDS and pay.valid(external,'[A-Za-z0-9-]{4,24}') and isinstance(payload,str),'거래 번호와 규격을 확인하세요.',400)
    require(desk.get('secret'),'연동 키를 먼저 발급하세요.')
    raw='\n'.join([fmt,version,external,str(p['at']),payload])
    correct=hmac.digest(desk['secret'].encode(),raw.encode(),'sha256').hex()
    # 인증 실패 로그만 남긴다. 전문 원문과 서명, 지갑 비밀값은 기록하지 않는다.
    if not pay.valid(sign,'[0-9a-f]{64}') or not hmac.compare_digest(correct,sign):
        result.update(outcome='invalid')
        return
    items=normalize(fmt,version,payload)
    # 이미 확정한 주문은 신규 장애 주입과 차단 여부보다 기존 영수증을 먼저 대조한다.
    key='june:upstream:'+actor+':'+fmt+':'+external
    receipt=city.keydoc(db,key)
    if receipt:
        require(receipt['items']==items,'같은 외부 거래번호의 상품 또는 수량이 달라졌습니다.')
        result.update(outcome='duplicate',no=receipt['no'])
        return
    circuit=desk['vendors'].setdefault(fmt,dict(failures=0,until=0))
    if circuit['until']>now:
        result.update(outcome='isolated')
        return
    if p.get('fault') is True:
        circuit['failures']+=1
        if circuit['failures']>=3:
            circuit['until']=now+30000
        result.update(outcome='timeout')
        return
    circuit.update(failures=0,until=0)
    # 유효한 주문만 5분 예약한다. 기존 주문판에서 소유자가 승인해야 실제 가상 장부에 반영된다.
    cmd=dict(task='reserve',catalog=city.BASE,table=1,channel='market',region=1,
             lines=[dict(sku=items[0],count=items[1],extra=0)])
    before=city.keydoc(db,city.MAIN)
    from copy import deepcopy
    w=deepcopy(before) or city.fresh(now)
    city.project(w,now)
    o=city.order(db,cmd,w,actor,now,changes)
    w['rev']+=1
    event=dict(seq=w['rev'],at=now,occurred=now,state='reserved',order=o['no'],channel='market',
               amount=0,region=1,rank=0,day=w['day'])
    w['events']=([event]+w['events'])[:45]
    trace=city.trace_row(w,before,o,event,'partner',now,0)
    trace['adapter']=fmt
    w['traces']=([trace]+w['traces'])[:32]
    event_id=pay.token()
    changes.extend([city.put(city.MAIN,before,w),city.put(city.EVENT+str(w['rev']),{},event),
                    city.put(key,{},dict(items=items,no=o['no'])),
                    city.put('pay:notify:'+event_id,{},dict(secret=pay.token(),kind='partner',ref=o['id'],amount=o['amount']))])
    desk['hooks']=([dict(no=o['no'],fmt=fmt,mask='••••'+external[-3:],event=event_id,items=items,at=now)]+desk['hooks'])[:12]
    result.update(outcome='reserved',no=o['no'],event=event_id)
