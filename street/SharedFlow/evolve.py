"""June City 운영 센터. 기존 주문·지갑을 재사용하되 실험 권한과 채팅은 방문자 단위로 격리한다."""
import json
import re
import secrets
import inspect
from copy import deepcopy

import boto3
import city
import partner
import payflow as pay
import power
from ledger import require,Refused

DAY=86400000
ROOM=('openRoom','invite','join','chat','request','decide','leave')
PAY=('link','transfer','subscribe','unsubscribe')
ADAPTER=('rotate','partner','shift','schema')


def identity(p):
    require(pay.valid(p.get('key'),'[0-9a-f]{64}'),'본인 지갑을 확인하세요.',403)
    return pay.digest(p['key'])


def fresh():
    return dict(rev=0,phase=0,contract=dict(mode='optional',blocked=0),vendors={},hooks=[],logs=[],
                linked=[False,False],accounts=[30000,50000],moves=[],sub={},room='')


def record(d,now,task,outcome,role='본인',alert=False):
    d['rev']+=1
    d['logs']=([dict(at=now,task=task,outcome=outcome,role=role,alert=alert,seq=d['rev'])]+d['logs'])[:36]


def wallet(db,actor,now):
    old=city.keydoc(db,pay.BOOK+actor[:16])
    w=deepcopy(old) or pay.fresh(actor,now)
    require(w['owner']==actor,'지갑 확인 필요',403)
    pay.rebuild(w)
    return old,w


def post(actor,old,w,changes,task,ref,now,amount):
    """기존 June Pay의 잔액과 분개를 함께 대조한다. 기존 승인의 취소 한도를 침범하지 않는다."""
    require(w['rev']<170 and len(json.dumps(w))<245000,'가상 장부 체험 한도입니다.')
    prev=w['cash']
    pay.post(w,task,ref,now,[('subscription' if task=='renew' else 'cash',amount),('wallet',-amount)])
    pay.audit(w,actor,task,ref,now,prev,w['cash'])
    pay.rebuild(w)
    w['rev']+=1
    changes.append(city.put(pay.BOOK+actor[:16],old,w))


def enqueue(actor,sub,now):
    # 전송이 실패하면 구독 상태를 커밋하지 않는다. CAS에서 진 쪽의 고아 메시지는 회차별 난수로 무효화한다.
    sub.update(ticket=pay.token(),due=now+60000)
    boto3.client('sqs',config=power.CFG).send_message(QueueUrl=power.QUEUE,DelaySeconds=60,
            MessageBody='renew:'+actor+':'+sub['ticket'])


def renew(db,body):
    """SQS 재배달 및 해지와의 경합은 동일한 상태 버전에서 한쪽만 커밋된다."""
    if not pay.valid(body,'renew:[a-f0-9]{64}:[a-f0-9]{24}'):
        return
    _,actor,ticket=body.split(':')
    now=city.clock()
    key='ops:'+actor
    old=city.keydoc(db,key)
    d=deepcopy(old)
    sub=d.get('sub',{})
    if ticket!=sub.get('ticket') or not sub.get('active'):
        return
    if now<sub['due']:
        raise RuntimeError('아직 결제 시각 전입니다.')
    previous,w=wallet(db,actor,now)
    changes=[]
    sub.update(ticket='',due=0)
    if now>old['sub']['due']+300000:
        outcome='지연 만료'
        sub.update(active=False)
    elif w['cash']<sub['price'] or (sub['fault'] and not sub['retry']):
        outcome='첫 승인 거절' if sub['fault'] and not sub['retry'] else '잔액 부족'
        sub.update(active=not sub['retry'],retry=True)
    elif w['rev']>=170 or len(json.dumps(w))>=245000:
        outcome='장부 한도'
        sub.update(active=False)
    else:
        post(actor,previous,w,changes,'renew',ticket,now,-sub['price'])
        outcome='결제 완료'
        sub.update(count=sub['count']+1,retry=False,fault=False)
        sub['active']=sub['count']<2
    if sub['active']:
        enqueue(actor,sub,now)
    sub['status']=outcome
    record(d,now,'renew',outcome,'예약',outcome!='결제 완료')
    pay.commit(db,changes+[city.put(key,old,d)])


def finance(db,actor,d,p,now,changes):
    task=p['task']
    if task=='link':
        i=p.get('account')
        require(type(i) is int and i in (0,1) and type(p.get('consent')) is bool)
        d['linked'][i]=p['consent']
        return
    if task=='unsubscribe':
        require(d['sub'].get('active'),'진행 중인 구독이 없습니다.')
        d['sub'].update(active=False,ticket='',due=0,status='해지')
        return
    if task=='subscribe':
        require(not d['sub'].get('active') and now-d['sub'].get('start',0)>=60000,'다음 구독 가능 시각을 확인하세요.')
        d['sub']=dict(active=True,price=1000,start=now,count=0,retry=False,fault=p.get('fault') is True,status='예약')
        enqueue(actor,d['sub'],now)
        return
    a,b=p.get('src'),p.get('dst')
    require(type(a) is int and type(b) is int and a!=b and all(i==2 or i in (0,1) and d['linked'][i] for i in (a,b)),'연결에 동의한 다른 계좌를 선택하세요.')
    n=pay.amount(p.get('amount'),50000)
    prev,w=wallet(db,actor,now)
    before=d['accounts']+[w['cash']]
    after=before[:]
    require(before[a]>=n,'출금 가능 금액이 부족합니다.')
    after[a]-=n
    after[b]+=n
    if 2 in (a,b):
        post(actor,prev,w,changes,'bankin' if b==2 else 'bankout',p['token'],now,after[2]-before[2])
    require(sum(before)==sum(after) and w['cash']==after[2],'이체 대사 실패',500)
    d['accounts']=after[:2]
    d['moves']=([dict(at=now,src=a,dst=b,amount=n,before=before,after=after,ref=p['token'][-6:])]+d['moves'])[:20]


def current(db,d,actor,now):
    if d['room']:
        room=city.keydoc(db,'thread:'+d['room'])
        if room.get('until',0)>now and actor in room.get('members',[]):
            return room
    return {}


def watch(db,p,cid):
    """WS 알림에는 내용이나 초대 키를 싣지 않는다. 읽기는 다시 구성원 검증을 거친다."""
    actor=identity(p)
    now=city.clock()
    d=city.keydoc(db,'ops:'+actor) or fresh()
    require(current(db,d,actor,now),'상담 참여 후 연결하세요.',403)
    k='socket:'+actor
    pay.commit(db,[city.put(k,city.keydoc(db,k),dict(cid=cid,until=now+90000),now+90000)])


def clean(s):
    require(isinstance(s,str) and 1<=len(s.strip())<=140,'1~140자로 입력하세요.')
    text=re.sub(r'[\w.+-]+@[\w.-]+','[주소]',s.strip())
    return re.sub(r'[a-fA-F0-9]{20,}|(?:\d[ .-]?){6,}','[가림]',text)


def collaborate(db,actor,d,p,now,changes,out):
    task=p['task']
    current_room=current(db,d,actor,now)
    if task=='openRoom':
        require(not current_room,'기존 상담에서 먼저 나가세요.')
        d['room']=pay.token()
        old={}
        r=dict(members=[actor],until=now+DAY,seq=0,talk=[],doc={},history=[])
    elif task=='join':
        require(not current_room,'기존 상담에서 먼저 나가세요.')
        code=p.get('invite')
        require(pay.valid(code,'[a-f0-9]{48}'),'초대 형식 확인 필요',400)
        d['room']=code[:24]
        old=city.keydoc(db,'thread:'+d['room'])
        require(old.get('until',0)>now and old.get('expires',0)>now and len(old['members'])==1
                and actor!=old['members'][0] and secrets.compare_digest(old['invite'],pay.digest(code)),'만료 또는 사용한 초대입니다.',403)
        r=deepcopy(old)
        r['members'].append(actor)
        r.update(invite='',expires=0)
    else:
        require(current_room,'상담방 초대를 확인하세요.',403)
        old=current_room
        r=deepcopy(old)
        require(p.get('room')==d['room'],'상담방을 다시 확인하세요.')
    owner=r['members'][0]==actor
    role='기안자' if owner else '검토자'
    if task in ('openRoom','invite'):
        require(owner and len(r['members'])==1,'검토자가 이미 참여했습니다.')
        code=d['room']+pay.token()
        r.update(invite=pay.digest(code),expires=now+600000)
        out.update(invite=code)
    if task=='chat':
        r['talk']=(r['talk']+[dict(role=role,at=now,text=clean(p.get('text')))])[-30:]
    if task in ('request','decide'):
        doc=r['doc']
        require(p.get('version')==doc.get('version',0),'최신 문서를 다시 확인하세요.')
        if task=='request':
            require(owner and doc.get('state')!='대기','기안 권한 또는 처리 상태를 확인하세요.',403)
            r['doc']=dict(version=doc.get('version',0)+1,text=clean(p.get('text')),state='대기',at=now)
        else:
            require(not owner and doc.get('state')=='대기' and type(p.get('approve')) is bool,'다른 검토자만 처리할 수 있습니다.',403)
            doc.update(state='승인' if p['approve'] else '반려',decision=now)
        r['history']=([dict(r['doc'],role=role,time=now)]+r['history'])[:12]
    key='thread:'+d['room']
    if task=='leave':
        r.update(until=now,members=[],talk=[],doc={},history=[],invite='')
        d['room']=''
    r['seq']+=1
    changes.append(city.put(key,old,r,r['until']))
    return role,[x for x in r['members'] if x!=actor],r['seq']


def state(db,actor,d,now):
    room=current(db,d,actor,now)
    if room:
        room=dict(room,role='기안자' if actor==room['members'][0] else '검토자',count=len(room['members']))
        del room['members'],room['invite']
    _,w=wallet(db,actor,now)
    visible=dict(d,room=d['room'] if room else '',thread=room,cash=w['cash'],now=now)
    visible['contract']=partner.contract(d['contract']['mode'])
    visible['sub']={k:v for k,v in d['sub'].items() if k!='ticket'}
    return visible


def handle(db,p,send):
    now=city.clock()
    actor=identity(p)
    name='ops:'+actor
    old=city.keydoc(db,name)
    d=deepcopy(old) or fresh()
    task=p.get('task')
    if task=='state':
        return state(db,actor,d,now)
    if task=='delivery':
        # 수신 여부 확인은 읽기만 하며, 로그에 본인에게 발급된 이벤트가 있어야 한다.
        require(any(x['event']==p.get('event') for x in d['hooks']),'조회 권한이 없습니다.',403)
        msg=city.keydoc(db,'pay:notify:'+p['event'])
        return dict(received=msg.get('received'))
    if task=='source':
        # 함수 이름이나 경로를 외부에서 받지 않고 공개한 함수의 배포본만 읽는다.
        return dict(order=inspect.getsource(city.order),wallet=inspect.getsource(pay.post),
                    adapter=inspect.getsource(partner.normalize),trace=inspect.getsource(city.trace_row))
    token=p.get('token')
    require(pay.valid(token,'[a-f0-9]{32}'),'요청 번호 확인 필요',400)
    key='ops:cmd:'+actor+token
    sig=pay.digest(json.dumps(p,sort_keys=True))
    receipt=city.keydoc(db,key)
    if receipt:
        require(sig==receipt['sig'],'멱등 키를 다른 명령에 사용할 수 없습니다.')
        return dict(receipt['result'],replay=True)
    require(type(p.get('at')) is int and abs(now-p['at'])<=300000,'요청 시각이 지났습니다. 결과를 확인하세요.')
    require(p.get('rev')==d['rev'],'다른 작업이 반영됐습니다. 상태 확인 후 다시 진행하세요.')
    changes=[]
    out=dict(task=task,outcome='완료')
    role,peers,seq='본인',[],0
    if task in ADAPTER:
        partner.process(db,p,actor,now,d,changes,out)
        if task=='schema' and d['contract']['blocked']:
            out.update(outcome='호환 중단')
        if task=='shift' and d['shadow']['rollback']:
            out.update(outcome='자동 복귀')
    elif task=='resend':
        require(any(x['event']==p.get('event') for x in d['hooks']),'해당 알림을 확인할 수 없습니다.',403)
        out.update(event=p['event'])
    elif task in PAY:
        finance(db,actor,d,p,now,changes)
    elif task in ROOM:
        role,peers,seq=collaborate(db,actor,d,p,now,changes,out)
    else:
        raise Refused('지원하지 않는 작업입니다.',400)
    record(d,now,task,out['outcome'],role,out['outcome'] in ('invalid','timeout','isolated','자동 복귀','호환 중단'))
    changes.extend([city.put(name,old,d),city.put(key,{},dict(sig=sig,result={k:v for k,v in out.items() if k!='invite'}),now+DAY)])
    try:
        pay.commit(db,changes)
    except Refused:
        receipt=city.keydoc(db,key)
        if receipt and receipt['sig']==sig:
            return dict(receipt['result'],replay=True)
        raise
    if out.get('event'):
        out['ack']=pay.deliver(db,out['event'],p.get('lost') is True)
    for peer in peers:
        conn=city.keydoc(db,'socket:'+peer)
        if conn.get('until',0)>now:
            send(conn['cid'],dict(notice=seq))
    return out
