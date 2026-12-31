"""산업단지 공개 실습은 숫자 표본을 재생한다. 장부 인증값이나 실제 발주처에는 접근하지 않는다."""
from datetime import datetime, timedelta, timezone
import json
from forecast import forecast
from purchase import purchase
from warehouse import lots, allocate, Warehouse
from route import plan
from trace import trace, recall

KST=timezone(timedelta(hours=9))
MODES=(("normal","surge"),("normal","delayed","unknown","reroute"),
       ("normal","wrong","short","double"),("normal","broken","spare"),("normal","recall"))


def numeric(row,maxima):
    if not isinstance(row,list) or len(row)!=len(maxima) or any(
            type(v)!=int or not 0<=v<=maximum for v,maximum in zip(row,maxima)):
        raise ValueError()


def replay(data, today=None):
    """입고 시점의 주문 번호를 보존하고 발주, 피킹, 운송을 순서대로 확인한다."""
    if not isinstance(data,dict) or set(data)!={"rows","mode","receipts"}:
        raise ValueError()
    rows,mode,receipts=data["rows"],data["mode"],data["receipts"]
    if not isinstance(mode,list) or len(mode)!=5 or any(x not in allowed for x,allowed in zip(mode,MODES)):
        raise ValueError()
    if not isinstance(rows,list) or len(rows)>500 or not isinstance(receipts,list) or len(receipts)>40:
        raise ValueError()
    today=today or datetime.now(KST).date()
    tomorrow=today+timedelta(days=1)
    seen={}
    for row in rows:
        numeric(row,[1,999999,10])
        shop,no,count=row
        if not no or seen.setdefault((shop,no),count)!=count:
            raise ValueError()
    history=[[],[]]
    cut=[0,0]
    for batch,receipt in enumerate(receipts,1):
        numeric(receipt,[999999,999999,900000,34000,34000,1])
        if not sum(receipt[3:5]) or receipt[2]<700000 or receipt[2]>today.toordinal():
            raise ValueError()
        for i in range(2):
            if receipt[i]<cut[i]:
                raise ValueError()
            cut[i]=receipt[i]
            supplier=purchase(i,0,1,"reroute" if receipt[-1] else "normal")["supplier"]
            history[i].append(dict(after=cut[i],supplier=supplier,
                                   lots=allocate(lots(i,batch,receipt[2]),receipt[3+i],receipt[2])))
    result=[]
    loads=[]
    next_id=len(receipts)+1
    errors=[]
    boundary=[]
    for i in (0,1):
        orders=[(n,q*(18,100)[i]) for (shop,n),q in seen.items() if shop==i]
        boundary.append(max([0]+[n for n,_ in orders]))
        if cut[i]>boundary[-1]:
            raise ValueError()
        start=(900,3000)[i]
        used=sum(g for _,g in orders)
        added=sum(r[3+i] for r in receipts)
        left=start+added-used
        estimate=forecast(i,tomorrow.weekday(),mode[0]=="surge")
        order=purchase(i,left,estimate["grams"],mode[1])
        qty=order["available"]
        stock=lots(i,next_id,today.toordinal())
        picks=[]
        if qty:
            try:
                if mode[2]=="short":
                    stock=[lot for lot in stock if lot["code"].endswith("X")]
                w=Warehouse(stock)
                scans=[lot["code"] for lot in allocate(stock,qty,today.toordinal())]
                if mode[2]=="wrong":
                    scans[0]="BAD"
                picks=w.ship("sale",qty,today.toordinal(),scans)
                if mode[2]=="double":
                    assert w.ship("sale",qty,today.toordinal(),scans)==picks
            except ValueError as exc:
                errors.append(str(exc))
        loads.append(sum(x["qty"] for x in picks))
        report=trace(i,orders,history[i],start)
        result.append(dict(left=left,used=used,added=added,estimate=estimate,order=order,
                           picks=picks,report=report,recall=recall(report,report["lots"][0]["code"])
                           if mode[4]=="recall" else None))
    route=plan(loads if not errors else [0,0],mode[3])
    receipt=None
    # 고장·리콜 실습과 보류 상태에서는 입고 기록을 만들지 않는다.
    if route["trips"] and mode[4]=="normal" and next_id<=40:
        receipt=boundary+[today.toordinal(),*loads,int(mode[1]=="reroute")]
    return dict(shops=result,batch=next_id,route=route,receipt=receipt,errors=errors,
                date=tomorrow.isoformat(),today=today.isoformat())


def handler(event,context):
    """잘못된 입력을 그대로 응답하거나 기록하지 않는다."""
    def reply(status,value):
        return {"statusCode":status,"headers":{"content-type":"application/json","cache-control":"no-store"},
                "body":json.dumps(value,ensure_ascii=False)}
    if event.get("headers",{}).get("origin")!="https://ryucho7.github.io" or event.get("rawPath")!="/industry/v1":
        return reply(403,{})
    try:
        body=event["body"]
        if not isinstance(body,str) or len(body)>22000 or event.get("isBase64Encoded"):
            raise ValueError()
        return reply(200,replay(json.loads(body)))
    except (ValueError,TypeError,KeyError,RecursionError):
        return reply(400,{"error":"장부 표본을 확인하세요."})
