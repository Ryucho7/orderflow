"""73~87단계 격리 실습. 주문·지갑을 직접 수정할 수 없도록 별도 상태만 사용한다."""
import math
import secrets
from collections import Counter
from ledger import require

# 합성 매장과 장애는 실제 점포와 거래를 식별하지 않는다.
CASES=[
 ('매장 주문 미수신','단말 3번의 마지막 ACK가 10분 전입니다. 서버 수신은 0건입니다.','outbox.pending=6 last_ack=721','연결 복구 후 동일 키로 재전송'),
 ('승인 뒤 주문 누락','승인 한 건, 주문 0건입니다.','pg=APPROVED order=ABSENT','원승인 확인 후 주문 복구'),
 ('키오스크 중복 주문','같은 단말 번호로 서로 다른 요청 두 건이 들어왔습니다.','terminal=07 seq=183 copies=2','중복 차단 후 원거래 대사'),
 ('소비 지연','발행 속도는 일정하고 파티션 하나만 멈췄습니다.','partition=2 lag=973 heartbeat=lost','소비자 복구와 오프셋 대조'),
 ('재고 불일치','캐시 8개, 확정 재고 3개입니다.','redis=8 db=3 version=42','DB 기준으로 캐시 재구축'),
 ('DB 잠금','갱신 시간이 평소의 20배입니다.','wait=Lock owner=tx73 idle=91s','점유 트랜잭션 확인과 안전한 해제'),
 ('배포 후 오류','신규 버전에서만 응답 오류가 발생했습니다.','v1.errors=0 v2.errors=13','배포 중단 후 이전 버전 복구'),
 ('복합 장애','승인 응답은 끊겼고 이벤트 발행도 중지됐습니다.','gateway.timeout=1 outbox.pending=1','원승인 조회 후 아웃박스 복원')]
STEPS=[5,20,100,500,1000]
BASE=[[10000]*4,[15000,15000,0,0],[8000,16000,8000,8000],[20000,20000,20000,18000],[0,5000,0,0]]


def init():
    return dict(rev=0,recon=[r[:] for r in BASE],checks=[],pending=[],closed=False,history=[],
                hq=dict(count=0,price=3500,promo=0,region=0,state='stable',errors=0,version=1,stock=30),
                mission={},scores=[],move=dict(src={},dst={},log=[],cursor=0,active='v1',lag=0),
                pods=dict(desired=3,ready=3,version=1,candidate=0,failed=0,history=[]))


def mutate(lab,p,now,review=False):
    op=p.get('action')
    if op=='check':
        i=p.get('i')
        require(type(i) is int and 0<=i<5)
        if i not in lab['checks']:
            lab['checks'].append(i)
    elif op in ('repair','allow'):
        i=p.get('i')
        require(type(i) is int and i in lab['checks'] and not lab['closed'],'원거래를 먼저 조회하세요.')
        row=lab['recon'][i]
        require(len(set(row))>1,'이미 일치합니다.')
        if i in (2,4):
            if op=='repair':
                require(i not in lab['pending'],'이미 요청했습니다.')
                lab['pending'].append(i)
                return
            require(review and i in lab['pending'],'다른 담당자의 승인이 필요합니다.',403)
            lab['pending'].remove(i)
        else:
            require(op=='repair')
        lab['history'].append(dict(i=i,at=now,before=row,after=[row[0]]*4))
        lab['recon'][i]=[row[0]]*4
    elif op=='close':
        require(all(len(set(row))==1 for row in lab['recon']),'차이가 있는 동안에는 마감할 수 없습니다.')
        lab['closed']=True
    elif op=='pilot':
        h=lab['hq']
        if h['state']!='running':
            require(all(type(p.get(k)) is int and low<=p[k]<=high for k,low,high in (
                ('price',1000,9000),('promo',0,900),('region',0,4),('stock',0,100))))
            h.update(count=0,state='running',candidate={k:p[k] for k in ('price','region','promo','stock')})
        count=next(v for v in STEPS if v>h['count'])
        errors=math.ceil(count*.08) if p.get('fault') is True else 0
        h.update(count=count,errors=errors)
        if errors/count>.02:
            h.update(state='rollback',count=0,failedAt=count)
        elif count==1000:
            h.setdefault('areas',{})
            new=h['candidate']
            for region in range(1,5):
                if new['region'] in (region,0):
                    h['areas'][str(region)]=dict(new,version=h['version']+1)
            h.update(state='stable',version=h['version']+1)
    elif op=='start':
        i=p.get('i')
        require(type(i) is int and 0<=i<len(CASES))
        lab['mission']=dict(i=i,start=now,wrong=0,clues=[],choices=secrets.SystemRandom().sample([x[3] for x in CASES],8))
    elif op in ('clue','answer'):
        m=lab['mission']
        require(m and not m.get('done'),'미션을 시작하세요.')
        idx=m['i']
        if op=='clue':
            require(p.get('clue') in ('trace','sql','log'))
            if p['clue'] not in m['clues']:
                m['clues'].append(p['clue'])
        else:
            require(m['clues'] and p.get('answer') in m['choices'],'로그나 추적 정보를 먼저 확인하세요.')
            if p['answer']!=CASES[idx][3]:
                m['wrong']+=1
            else:
                secs=max(1,(now-m['start'])//1000)
                m.update(done=now,seconds=secs,solution=CASES[idx][3],score=max(0,100-15*m['wrong']-secs//15))
                lab['scores']=[dict(i=idx,seconds=secs,score=m['score'],at=now)]+lab['scores'][:14]
    elif op=='migrate':
        # 명령을 바꿀 때마다 양쪽을 독립적으로 비교한다. 전환 뒤에도 구버전 형식으로 역투영한다.
        d=lab['move']
        step=p.get('step')
        if step=='init':
            d.update(src={'1':4000,'2':8000},dst={},log=[],cursor=0,active='v1')
        elif step=='snapshot':
            require(d['src'] and d['active']=='v1')
            d.update(dst={k:{'won':v,'unit':'KRW'} for k,v in d['src'].items()},cursor=len(d['log']))
        elif step=='write':
            require(d['src'] and len(d['log'])<64,'실습을 초기화하세요.')
            k=str(1+len(d['log'])%8)
            v=1000+len(d['log'])*500
            d['src'][k]=v
            d['log'].append([k,v])
            if d['active']=='v2':
                d['dst'][k]=dict(won=v,unit='KRW')
                d['cursor']=len(d['log'])
        elif step=='sync':
            require(d['dst'],'스냅숏이 필요합니다.')
            for k,v in d['log'][d['cursor']:]:
                d['dst'][k]=dict(won=v,unit='KRW')
            d['cursor']=len(d['log'])
        elif step in ('switch','rollback'):
            require(d['src'] and d['lag']==0 and d['src']=={k:r['won'] for k,r in d['dst'].items()},'변경분을 반영하고 금액을 대조하세요.')
            d['active']='v2' if step=='switch' else 'v1'
        else:
            require(False)
        d['lag']=len(d['log'])-d['cursor']
    elif op=='cluster':
        d=lab['pods']
        step=p.get('step')
        if step=='scale':
            d['desired']=5 if d['desired']==3 else 3
        elif step=='kill':
            d['ready']=max(0,d['ready']-1)
        elif step=='reconcile':
            d['ready']=d['desired']
            if d['candidate'] and not d['failed']:
                d.update(version=d['candidate'],candidate=0)
        elif step in ('upgrade','bad'):
            d.update(candidate=d['version']+1,failed=int(step=='bad'))
        elif step=='rollback':
            d.update(candidate=0,failed=0)
        else:
            require(False)
        d['history']=([dict(step=step,at=now,ready=d['ready'],version=d['version'])]+d['history'])[:8]
    else:
        require(False,'실습 유형을 확인하세요.',400)


def public(lab):
    out=dict(lab)
    if lab['mission']:
        m=lab['mission']
        title,desc,log,_=CASES[m['i']]
        clues={'trace':'접수 → 검증 → '+title,'sql':'SELECT * FROM incident WHERE id = '+str(m['i']+1)+' → '+desc,'log':log}
        out['mission']=dict(m,title=title,evidence=[clues[k] for k in m['clues']])
    out.pop('secret',None)
    return out


def model(board,index,rain):
    """35일 합성 데이터에 추세·주말·강수 특징을 넣어 선형 회귀를 적합한다. 마지막 7일은 검증 전용이다."""
    def x(i):
        return [1,i/35,int(i%7>=5),int((i*5)%11<3)]
    rows=[(x(i),max(1,round(7+index%5+2*x(i)[1]+4*x(i)[2]+(2-index%6)*x(i)[3]+(i*13+index)%5-2))) for i in range(35)]
    weight=[0.]*4
    pred=lambda f:sum(v*w for v,w in zip(f,weight))
    for _ in range(220):
        for features,y in rows[:28]:
            e=y-pred(features)
            weight=[w+.017*e*v for w,v in zip(weight,features)]
    mae=sum(abs(y-pred(f)) for f,y in rows[28:])/7
    vol=board['sold'][index]
    demand=max(1,round(pred([1,1,0,int(rain)])+.2*vol))
    return dict(mae=round(mae,2),demand=demand,reorder=max(0,min(80,2*demand+3-board['stock'][index])),
                values=[v for f,v in rows],stock=board['stock'][index],sales=vol)


def recommend(board,seed,actor):
    """공개 구매 바구니와 초기 합성 표본의 품목 간 코사인 유사도."""
    baskets=[[0,2],[1,2,5],[0,4],[3,4],[5,6],[6,7],[1,7],[2,8],[4,9],[0,8],[8,9]]
    mine=[]
    for r in board['orders']:
        if r['state'] not in ('reserved','cancel','expired'):
            items=[v[0] for v in r['items']]
            baskets.append(items)
            if r['actor']==actor:
                mine.extend(items)
    recent=set(mine[:6]+[seed])
    count=Counter(k for row in baskets for k in set(row))
    def score(i):
        return sum(sum(i in b and k in b for b in baskets)/math.sqrt(max(1,count[i]*count[k])) for k in recent if i!=k)
    return sorted([[i,round(score(i),3)] for i in range(len(board['sold'])) if i!=seed],key=lambda v:-v[1])[:3]
