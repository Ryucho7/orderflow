"""도시 원장의 숫자 표본만 재생한다. 실차·예매 서버에 쓰거나 방문 키를 받지 않는다."""
import json
from datetime import datetime,timedelta,timezone
from parking import Garage
from charge import Station
from access import Gate
from transit import fleet
from crowd import simulate,cells
from forecast import forecast
from energy import tariff

KST=timezone(timedelta(hours=9))
COMMANDS={"park","leave","fill","clear","tick","connect","drop","recover","stop",
          "move","normal","jam","detour","extra","single","scan","wait","expired",
          "cancel","show","exit","calm","spread","direct"}


def calculate(data):
    """실습 이벤트는 순서대로 재생하고 그 이후의 매장 주문으로 과거 정산을 바꾸지 않는다."""
    if not isinstance(data,dict) or set(data)!={"events","rows","energy"}:
        raise ValueError()
    events,rows,energy=data["events"],data["rows"],data["energy"]
    if not isinstance(events,list) or len(events)>240 or not isinstance(rows,list) or len(rows)>500:
        raise ValueError()
    if type(energy)!=int or not 0<=energy<=100000000:
        raise ValueError()
    seen={}
    for row in rows:
        if not isinstance(row,list) or len(row)!=4 or not all(type(n)==int for n in row):
            raise ValueError()
        shop,no,paid,qty=row
        if shop not in (0,1) or not 1<=no<=999999 or not 0<=paid<=1000000 or not 0<=qty<=10:
            raise ValueError()
        if seen.setdefault((shop,no),(paid,qty))!=(paid,qty):
            raise ValueError()
    garage,station,gate=Garage(),Station(),Gate()
    minute=travel=0
    direction="normal"
    extra=spread=False
    phase="calm"
    last="도시 개장"
    for event in events:
        if not isinstance(event,list) or len(event)!=2:
            raise ValueError()
        cmd,n=event
        if not isinstance(cmd,str) or cmd not in COMMANDS or type(n)!=int or not 0<=n<=1000:
            raise ValueError()
        if cmd=="park":
            last=garage.enter(0,minute)
        elif cmd=="fill":
            for k in range(1,7):
                garage.enter(k,minute)
            last="주변 차량 입차"
        elif cmd=="clear":
            for k in range(1,7):
                garage.leave(k,minute,0)
            last="주변 차량 출차"
        elif cmd=="leave":
            if n>len(seen):
                raise ValueError()
            last=garage.leave(0,minute,n,station.running)
        elif cmd=="tick":
            minute+=15
            station.tick(15)
            last="15분 경과"
        elif cmd=="connect":
            last=station.start(0 in garage.starts)
        elif cmd=="drop":
            station.connected=False
            last="통신 단절"
        elif cmd=="recover":
            last=f"복구 반영 {station.reconnect()}Wh"
        elif cmd=="stop":
            last=station.stop()
        elif cmd in ("normal","jam","detour"):
            direction=cmd
            travel=120
            last="중앙광장 출발 기준으로 비교"
        elif cmd=="move":
            travel+=30
            last="버스 30초 이동"
        elif cmd in ("extra","single"):
            extra=cmd=="extra"
            last="배차 반영"
        elif cmd in ("scan","wait","expired","cancel"):
            last=gate.scan(n,cmd!="cancel",cmd!="expired",cmd!="wait")
        elif cmd in ("show","exit","calm"):
            phase=cmd
            spread=False
            last="공연 단계 변경"
        else:
            if phase!="exit":
                raise ValueError()
            spread=cmd=="spread"
            last="동선 반영"
    crowd=simulate(len(gate.seen),phase,spread,len(seen))
    crowd.update(phase=phase,spread=spread,grid=cells([z["count"] for z in crowd["zones"]]))
    sales=[sum(amount for (s,_),(amount,q) in seen.items() if s==shop) for shop in range(2)]
    day=(datetime.now(KST).date()+timedelta(days=1)).weekday()
    demand=[forecast(i,day,crowd["surge"])["count"] for i in range(2)]
    power=station.status()
    power.update(factoryWon=energy,combinedWon=energy+(power["confirmed"]*tariff(13)+500)//1000)
    return dict(minute=minute,parking=garage.snapshot(minute,len(seen)),charge=power,
                transit=fleet(travel,direction,extra,crowd["waiting"]),access=gate.totals(),
                crowd=crowd,sales=sales,demand=demand,last=last)


def handler(event,context):
    """HTTP 오류에는 원본 표본을 포함하지 않는다."""
    def respond(status,value):
        return dict(statusCode=status,headers={"content-type":"application/json","cache-control":"no-store"},
                    body=json.dumps(value,ensure_ascii=False,separators=(",",":")))
    if event.get("headers",{}).get("origin")!="https://ryucho7.github.io" or event.get("rawPath")!="/smart-city/v1":
        return respond(403,{})
    try:
        raw=event["body"]
        if not isinstance(raw,str) or len(raw)>24000 or event.get("isBase64Encoded"):
            raise ValueError()
        return respond(200,calculate(json.loads(raw)))
    except (ValueError,TypeError,KeyError,IndexError,RecursionError):
        return respond(400,{"error":"도시 실습 이력을 확인하세요."})
