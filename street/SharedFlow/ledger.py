"""공동 매장 원장. 공개용 가명과 주문 번호만 노출하며 단말 비밀값은 보관하지 않는다."""
from datetime import datetime, timedelta, timezone

KST = timezone(timedelta(hours=9))
ROLES = ('guest', 'cashier', 'kitchen', 'rider', 'hq', 'dev')
PRICE = [[3500,4200,4800,4500,3200,5900],[11500,12500,10500,7500,4000,5900]]
NAMES = ['야옹','토끼','수달','여우','곰돌','다람']
FLOW = {'placed':('cashier','accepted'), 'accepted':('kitchen','cooking'),
        'cooking':('kitchen','ready'), 'ready':('cashier','done'),
        'dispatch':('rider','road'), 'road':('rider','done')}
# 직원이 없어도 진행한다. 역할을 맡은 방문자에게는 먼저 처리할 여유를 준다.
GRACE = {'placed':15000,'accepted':9000,'cooking':12000,'ready':9000,'dispatch':12000,'road':13000}
LIMIT = 32


class Refused(Exception):
    """충돌과 권한 부족을 구분한다."""
    def __init__(self, message, status=409):
        super().__init__(message)
        self.status = status


def require(ok, msg='요청을 확인하세요.', status=409):
    if not ok:
        raise Refused(msg, status)


def day(at):
    return datetime.fromtimestamp(at/1000, KST).date().isoformat()


def fresh(now):
    return dict(day=day(now), seq=100, person=0, waiting=0, rev=0, people={}, orders=[], line=[],
                days={}, stock=[[24]*6 for _ in PRICE], supply=[[0]*6 for _ in PRICE],
                log=[], counts=dict(orders=0, completed=0, actions=0, cancels=0, auto=0))


def record(w, now, value, event, who, num=0):
    w['log'].insert(0, dict(at=now, text=value, event=event, actor=who, no=num))
    del w['log'][50:]


def join(w, identity, cid, now):
    people = w['people']
    if identity not in people:
        require(len(people) < LIMIT, '현재 접속자가 많습니다. 잠시 후 다시 입장하세요.', 429)
        previous = w.get('away',{}).pop(identity,None)
        if previous:
            people[identity] = previous
        else:
            w['person'] += 1
            n = w['person']
            people[identity] = dict(n=n, name=NAMES[(n-1)%len(NAMES)]+str(n), role='guest', shop=0, pos=1)
    p = people[identity]
    p.update(cid=cid, seen=now)
    return p


def leave(w, identity, now):
    """접속자 수에서 즉시 빼고 짧은 통신 장애나 새로고침 뒤 같은 캐릭터를 복구한다."""
    p = w['people'].pop(identity)
    p.pop('cid',None)
    p['seen'] = now
    away = w.setdefault('away',{})
    away[identity] = p
    if len(away)>64:
        del away[min(away,key=lambda k:away[k]['seen'])]


def supply(w, shop, slot):
    w['stock'][shop][slot] += 24
    w['supply'][shop][slot] = 0


def change(w, order, at, actor, owner=None):
    """단 한 단계만 변경한다. 배달을 맡은 사람의 키는 외부로 반환하지 않는다."""
    prev = order['stage']
    target = FLOW[prev][1]
    if target == 'ready' and order['delivery']:
        target = 'dispatch'
    if target == 'road':
        order['rider'] = actor
        order['driver'] = owner
    if target == 'done':
        # 완료 시각 기준으로 집계하므로 자정을 넘긴 배달은 다음 영업일 매출이다.
        total = w['days'].setdefault(day(at), [dict(count=0,gross=0,fee=0) for _ in PRICE])[order['shop']]
        total['count'] += 1
        total['gross'] += order['sum']
        total['fee'] += order['sum']*3//100
        w['counts']['completed'] += 1
    order.update(stage=target, at=at, due=at+GRACE[target] if target in FLOW else 0)
    order['history'].append([at,target,actor])
    record(w, at, target, 'order', actor, order['no'])


def advance(w, now):
    """서버 시각 순으로 자동 처리한다. 마지막 방문자가 떠난 동안에도 같은 결과를 재구성한다."""
    changed = False
    for identity,p in list(w.get('away',{}).items()):
        if now-p['seen']>180000:
            del w['away'][identity]
            changed=True
    for identity,p in list(w['people'].items()):
        if now-p['seen'] > 90000:
            leave(w,identity,now)
            changed = True
    while True:
        t = min((o for o in w['orders'] if 0 < o['due'] <= now), key=lambda o:(o['due'],o['no']), default=None)
        if not t:
            break
        change(w,t,t['due'],'자동')
        w['counts']['auto'] += 1
        changed = True
    for i,slots in enumerate(w['supply']):
        for j,due in enumerate(slots):
            if 0 < due <= now:
                supply(w,i,j)
                record(w,due,'자동 입고','stock','자동')
                changed = True
    for l in list(w['line']):
        if l['until'] <= now:
            w['line'].remove(l)
            changed = True
    if w['day'] != day(now):
        w['day'] = day(now)
        changed = True
    if w['day'] not in w['days']:
        w['days'][w['day']] = [dict(count=0,gross=0,fee=0) for _ in PRICE]
        changed = True
    for date in sorted(w['days'])[:-31]:
        del w['days'][date]
    # 진행 중인 주문은 유지하고 최근 완료 이력만 남긴다. 마감 합계는 이력 정리와 독립적이다.
    active = [o for o in w['orders'] if o['due']]
    recent = [o for o in w['orders'] if not o['due']][:40]
    w['orders'] = sorted(active+recent,key=lambda o:-o['no'])
    return changed


def act(w, identity, c, now):
    p = w['people'].get(identity)
    require(p is not None,'실시간 연결을 복구한 뒤 다시 시도하세요.',403)
    kind = c.get('type')
    shop = p['shop']
    name = p['name']
    require(type(c.get('shop')) is int and c['shop'] in (0,1))
    if kind == 'move':
        require(c.get('role') in ROLES and type(c.get('pos')) is int and 0<=c['pos']<=3)
        p.update(role=c['role'],shop=c['shop'],pos=c['pos'])
        return {}
    require(c['shop']==shop,'현재 매장을 확인하세요.')
    w['counts']['actions'] += 1
    if kind == 'order':
        require(p['role']=='guest','손님 역할로 주문하세요.',403)
        items=c.get('items')
        require(type(items) is list and len(items)==6 and all(type(i) is int and 0<=i<=6 for i in items)
                and 1<=sum(items)<=6 and type(c.get('delivery')) is bool,'수량은 주문당 1~6개입니다.',400)
        active=[o for o in w['orders'] if o['due']]
        require(len(active)<40 and sum(o['owner']==identity for o in active)<3,'진행 중인 주문이 많습니다.',429)
        require(now-p.get('last',0)>=1500,'주문 후 잠시 기다려 주세요.',429)
        require(all(n<=w['stock'][shop][i] for i,n in enumerate(items)),'남은 재고가 부족합니다.')
        p.update(last=now,pos=0)
        for i,n in enumerate(items):
            w['stock'][shop][i]-=n
            if w['stock'][shop][i]<=5 and not w['supply'][shop][i]:
                w['supply'][shop][i]=now+120000
        w['seq']+=1
        amount=sum(q*price for q,price in zip(items,PRICE[shop]))
        order=dict(no=w['seq'], shop=shop, owner=identity, name=name, items=items, sum=amount,
                   stage='placed',at=now,created=now,delivery=c['delivery'],due=now+GRACE['placed'],
                   history=[[now,'placed',name]])
        w['orders'].insert(0,order)
        w['counts']['orders']+=1
        record(w,now,'placed','order',name,order['no'])
        return {'no':order['no']}
    if kind in ('next','cancel'):
        require(type(c.get('no')) is int)
        o=next((r for r in w['orders'] if r['no']==c['no'] and r['shop']==shop),None)
        require(o and o['stage'] in FLOW and o['stage']==c.get('stage'),'이미 처리된 주문입니다.')
        if kind=='cancel':
            require(o['owner']==identity and o['stage']=='placed','본인의 접수 전 주문만 취소할 수 있습니다.',403)
            for i,n in enumerate(o['items']):
                w['stock'][shop][i]+=n
                if w['stock'][shop][i]>5:
                    w['supply'][shop][i]=0
            o.update(stage='void',due=0,at=now)
            o['history'].append([now,'void',name])
            w['counts']['cancels']+=1
            record(w,now,'void','order',name,o['no'])
        else:
            require(p['role']==FLOW[o['stage']][0],'해당 단계의 담당자만 처리할 수 있습니다.',403)
            if o['stage']=='road' and o.get('driver'):
                require(o['driver']==identity,'배차를 받은 기사만 완료할 수 있습니다.',403)
            change(w,o,now,name,identity)
        return {'no':o['no']}
    if kind=='receive':
        i=c.get('slot')
        require(p['role']=='hq','본사만 입고할 수 있습니다.',403)
        require(type(i) is int and i in range(6) and w['supply'][shop][i] and
                w['supply'][shop][i]==c.get('due'),'현재 발주를 다시 확인하세요.')
        supply(w,shop,i)
        record(w,now,'발주 입고','stock',name)
        return {}
    if kind=='wait':
        require(p['role']=='guest' and shop==1,'식당 손님만 대기할 수 있습니다.',403)
        require(len(w['line'])<24 and not any(v['owner']==identity for v in w['line']),'대기 등록을 확인하세요.')
        w['waiting']+=1
        w['line'].append(dict(owner=identity,name=name,no=w['waiting'],until=now+300000))
        record(w,now,'식당 대기 등록','queue',name)
        return {}
    if kind=='call':
        require(p['role']=='cashier' and shop==1,'식당 직원만 호출할 수 있습니다.',403)
        require(type(c.get('no')) is int and w['line'] and w['line'][0]['no']==c.get('no'),'대기 순서가 바뀌었습니다.')
        first=w['line'].pop(0)
        record(w,now,first['name']+'님 입장','queue',name)
        return {}
    raise Refused('지원하지 않는 명령입니다.',400)


def visible(w, identity, now):
    """같은 주문을 보여 주되 세션, 연결 ID, 다른 방문자의 요청 키는 응답에서 제외한다."""
    people=[dict(n=p['n'],name=p['name'],role=p['role'],shop=p['shop'],pos=p['pos'],me=k==identity)
            for k,p in w['people'].items()]
    def public(row):
        return dict({k:v for k,v in row.items() if k not in ('owner','driver')},
                    mine=row['owner']==identity, assigned=row.get('driver')==identity)
    return dict(now=now,people=people,orders=[public(o) for o in w['orders']],line=[public(v) for v in w['line']],
                **{k:w[k] for k in ('day','stock','supply','days','rev','log','counts')})
