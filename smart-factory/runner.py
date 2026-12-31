"""공개 공장 시뮬레이션. 기존 산업단지의 장부 계산을 호출하고 특정 배치의 출하량만 고정한다."""
import json
from datetime import date
from supply import replay as supply
from factory import replay,material,EDGES
from sensor import stream
from maintenance import diagnose,forest
from quality import inspect_lot
from energy import compare
from warehouse import allocate,lots,Warehouse
from route import plan


def shipment(data,plant,mode):
    """새 주문은 잔량에 반영하고 이미 만든 출하량은 늘리지 않는다."""
    batch=data["batch"]
    job=plant["job"]
    day=date.fromisoformat(data["today"]).toordinal()
    data.update(receipt=None,errors=[])
    if plant["phase"]!="ready":
        data["errors"].append("공장 검사 통과 전")
    if mode[1]!="normal":
        data["errors"].append("공장 생산분은 기존 공급선으로만 출고")
    for i,shop in enumerate(data["shops"]):
        qty=job["loads"][i]
        shop["order"].update(quantity=qty,available=0,status="공장 대기")
        shop["picks"]=[]
        if not qty or data["errors"]:
            continue
        try:
            stock=lots(i,batch,day) if mode[2]!="short" else []
            scans=[x["code"] for x in allocate(stock,qty,day)]
            if mode[2]=="wrong":
                scans[0]="BAD"
            w=Warehouse(stock)
            picks=w.ship("plant",qty,day,scans)
            if mode[2]=="double":
                assert w.ship("plant",qty,day,scans)==picks
            shop["picks"]=picks
            shop["order"].update(available=qty,status="공장 검사 통과")
        except ValueError as exc:
            data["errors"].append(str(exc))
    data["route"]=plan([0,0] if data["errors"] else job["loads"],mode[3])
    if data["route"]["trips"] and mode[4]=="normal":
        data["receipt"]=plant["cut"]+[day,*job["loads"],0]
    return data


def calculate(payload):
    """입력 가능한 값은 기존 숫자 원장, 한 작업의 공정 명령, 화면 종류와 예측 조건뿐이다."""
    if set(payload)!={"supply","job","view"} or payload["view"] not in ("plant","dock"):
        raise ValueError()
    pack=payload["supply"]
    data=supply(pack)
    job=payload["job"]
    if job is None:
        if payload["view"]=="dock":
            raise ValueError()
        loads=[s["order"]["available"] for s in data["shops"]]
        job=dict(batch=data["batch"],line=int(not loads[0]),hour=13,loads=loads,events=[])
    if not isinstance(job,dict) or set(job)!={"batch","line","hour","loads","events"}:
        raise ValueError()
    batch,line,hour,loads,events=[job[k] for k in ("batch","line","hour","loads","events")]
    if not isinstance(loads,list) or len(loads)!=2 or any(type(v)!=int for v in [batch,line,hour,*loads]):
        raise ValueError()
    if batch!=data["batch"] or line not in (0,1) or hour not in (8,13,22):
        raise ValueError()
    phase=replay(events)
    if any(n<0 or n>1000000 for n in loads):
        raise ValueError()
    if events and (batch>40 or not loads[line] or any(n<0 or n>34000 or n%p for n,p in zip(loads,[250,500]))):
        raise ValueError()
    cut=[max([0]+[row[1] for row in pack["rows"] if row[0]==i]) for i in (0,1)]
    if payload["view"]=="dock":
        return shipment(data,dict(job=job,phase=phase,cut=cut),pack["mode"])
    mode={"alarm":"fault","missing":"gap"}.get(phase,"recover" if "recover" in events else "normal")
    readings=stream(line,mode)
    def score(rows):
        return diagnose([row[1:3] for row in rows["points"]])
    risk=score(readings) if not readings["missing"] else None
    quality=inspect_lot(line,loads[line],"defect" if phase=="hold" else "normal",batch)
    parts=[material(i,q,events,i==line) for i,q in enumerate(loads)]
    work=[p["raw"] or min(40000,p["required"]) for p in parts]
    energy=compare(work,hour,"backup" in events,loads)
    allowed=list(EDGES[phase])
    if not loads[line] or data["batch"]>40 or data["errors"] and not events:
        allowed=[]
    if phase=="check" and quality["held"]:
        allowed.remove("pass")
    return dict(job=job,phase=phase,allowed=allowed,parts=parts,quality=quality,sensor=readings,
                risk=risk,threshold=forest()["threshold"],before=score(stream(line,"fault")) if "fault" in events else None,
                power=energy,stocks=[s["left"] for s in data["shops"]],
                demand=[s["estimate"]["grams"] for s in data["shops"]],
                suggested=[s["order"]["quantity"] for s in data["shops"]],date=data["date"],
                limited=batch>40 or bool(data["errors"] and not events))


def handler(event,context):
    """작업 결과는 재생 가능한 계산값이다. 외부 시스템에 명령을 쓰지 않는다."""
    def reply(code,data):
        return dict(statusCode=code,headers={"content-type":"application/json","cache-control":"no-store"},
                    body=json.dumps(data,ensure_ascii=False,separators=(",",":")))
    if event.get("headers",{}).get("origin")!="https://ryucho7.github.io" or event.get("rawPath")!="/smart-factory/v1":
        return reply(403,{})
    try:
        raw=event["body"]
        if not isinstance(raw,str) or len(raw)>24000 or event.get("isBase64Encoded"):
            raise ValueError()
        return reply(200,calculate(json.loads(raw)))
    except (ValueError,TypeError,KeyError,RecursionError,IndexError):
        return reply(400,{"error":"작업 지시와 장부를 확인하세요."})
