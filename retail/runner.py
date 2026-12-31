"""마트와 금융센터의 숫자 이력을 한 번에 대조한다. 기존 금융·도시 계약은 그대로 유지한다."""
import json
from datetime import datetime,timezone,timedelta
from money import Session,CUSTOM
from market import Market,guard
from benefit import traffic


def calculate(data):
    if isinstance(data,dict) and set(data)=={"city","bonus"}:
        return traffic(data["city"],data["bonus"])
    guard(isinstance(data,dict) and set(data)=={"book","log","command","rush"})
    book,log,command,rush=(data[k] for k in ("book","log","command","rush"))
    guard(type(rush)==int and rush in (0,1))
    guard(type(book)==dict and set(book)=={"events","orders","lots","tickets","city","power","action"})
    guard(type(log)==list and len(log)<=300 and type(book["events"])==list and len(book["events"])<=1600)
    day=(datetime.now(timezone(timedelta(hours=9))).weekday()+1)%7
    f=Session()
    m=Market(f)
    # 이벤트의 금융 이력 길이를 고정해 두 장부를 다시 합쳐도 승인 순서와 지갑 잔액이 같다.
    events=book["events"]
    def replay(event):
        if event[0]=="refund":
            guard(f.item(event[1])["shop"]!="mart")
        f.append(event)
    for e in log:
        guard(type(e)==list and len(e)==6 and type(e[0])==int and len(f.history)<=e[0]<=len(events))
        while len(f.history)<e[0]:
            replay(events[len(f.history)])
        m.append(e)
    while len(f.history)<len(events):
        replay(events[len(f.history)])
    f.sync(book)
    action=book["action"]
    guard(action is None or command is None)
    if action is not None or command is not None:
        if len(f.history)!=len(events):
            f.message=m.last="새 기록 반영 · 다시 선택하세요"
        elif action is not None:
            guard(type(action)==list and len(action)==3 and action[0] in CUSTOM)
            if m.checkout.pending and action[0]=="settle":
                f.message="마트 전표부터 확인하세요"
            else:
                replay(action)
        else:
            guard(type(command)==list and len(command)==3)
            m.append([len(events),*command,day,rush])
    result=f.result()
    result["market"]=m.result(day,rush)
    result["wallet"]["points"]=m.balance()
    result["market"]["wallet"]=result["balance"]["wallet"]
    result["market"]["bank"]=result["balance"]["bank"]
    result["market"]["due"]=result["settlement"]["net"]
    result["market"]["paid"]=result["settlement"]["paid"]
    return result


def handler(event,context):
    """요청 원문을 남기지 않고 가상 데이터와 최대 이력만 허용한다."""
    def respond(code,data):
        return dict(statusCode=code,headers={"content-type":"application/json","cache-control":"no-store"},
                    body=json.dumps(data,ensure_ascii=False,separators=(",",":")))
    if event.get("rawPath")!="/retail/v1" or event.get("headers",{}).get("origin")!="https://ryucho7.github.io":
        return respond(403,{})
    try:
        raw=event["body"]
        guard(type(raw)==str and len(raw)<=140000 and not event.get("isBase64Encoded"))
        return respond(200,calculate(json.loads(raw)))
    except (TypeError,ValueError,IndexError,KeyError,StopIteration,RecursionError,OverflowError):
        return respond(400,dict(error="마트 실습 이력을 확인하세요."))
