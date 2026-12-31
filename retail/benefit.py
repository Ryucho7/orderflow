"""마트 무료 주차는 현재 견적에만 반영하고 완료된 출차의 할인 등급은 보존한다."""
import town
from parking import Garage,quote


def benefit(minutes,receipts,bonus):
    free=max(30 if receipts else 0,bonus)
    result=quote(max(0,minutes-free),0)
    result.update(minutes=minutes,discount=free)
    return result


def traffic(data,bonus):
    if type(bonus)!=int or bonus not in (0,30,60) or len(data["events"])>240:
        raise ValueError("주차 등급")
    # 기존 스마트시티 호출은 변경하지 않는다. 501 단위로 출차 당시 등급을 분리한다.
    events=[]
    for cmd,n in data["events"]:
        if type(n)!=int or n<0:
            raise ValueError("이력")
        if cmd=="leave":
            if n>=1503:
                raise ValueError("주차 기록")
            n%=501
        events.append([cmd,n])
    result=town.calculate({**data,"events":events})
    garage=Garage()
    minute=0
    # 차단기와 충전 조건은 기존 구현을 그대로 재생하고 각 출차의 금액만 등급으로 조정한다.
    from charge import Station
    station=Station()
    for cmd,n in data["events"]:
        if cmd=="park":
            garage.enter(0,minute)
        elif cmd=="fill":
            for k in range(1,7):
                garage.enter(k,minute)
        elif cmd=="clear":
            for k in range(1,7):
                garage.leave(k,minute,0)
        elif cmd=="tick":
            minute+=15
            station.tick(15)
        elif cmd=="connect":
            station.start(0 in garage.starts)
        elif cmd=="drop":
            station.connected=False
        elif cmd=="recover":
            station.reconnect()
        elif cmd=="stop":
            station.stop()
        elif cmd=="leave":
            tier,count=divmod(n,501)
            if garage.leave(0,minute,count,station.running)=="출차 완료":
                last=garage.history[-1]
                last.update(benefit(last["minutes"],count,tier*30))
    count=result["crowd"]["orders"]
    snapshot=garage.snapshot(minute,count)
    if snapshot["current"]:
        snapshot["current"]=benefit(snapshot["current"]["minutes"],count,bonus)
    if snapshot["spots"]!=result["parking"]["spots"]:
        raise ValueError("주차면 대조")
    result["parking"]=snapshot
    return result
