"""다섯 독립 모듈을 합성 시계에서 재생하는 공개 AWS 진입점이다. 사용자 주문 원장을 수정하지 않는다."""
import json
from identity import session
from fraud import inspect_orders
from recommend import recommend
from kitchen import schedule
from dispatch import plan

MODES = (("guest","member","expired","rider","manager"), ("auto","cold","sold"),
         ("normal","large","burst","duplicate"), ("deadline","short","fifo","offline"),
         ("normal","reject","timeout","empty","bundle"))


def replay(data):
    """원본 숫자를 복사해 실습하고 심사 보류 건은 조리와 배달 계산에서 제외한다."""
    if set(data) != {"rows","mode","shop","home"}:
        raise ValueError()
    rows, mode, shop, home = (data[k] for k in ("rows","mode","shop","home"))
    if type(shop)!=int or shop not in (0,1) or type(home)!=int or home not in (0,1,2):
        raise ValueError()
    if not isinstance(mode,list) or len(mode)!=5 or any(m not in opts for m,opts in zip(mode,MODES)):
        raise ValueError()
    if not isinstance(rows,list) or len(rows)>24:
        raise ValueError()
    for r in rows:
        if not isinstance(r,list) or len(r)!=10 or any(type(x)!=int or x<0 for x in r):
            raise ValueError()
        if r[0]>1 or not 0<r[1]<=999999 or r[2]>4102444800000 or not 0<r[3]<=1000000 or not 1<=sum(r[4:])<=10:
            raise ValueError()
    auth=session(mode[0])
    history=rows if auth["recommend"]==200 and mode[1]!="cold" else []
    rec=recommend(history,shop)
    if mode[1]=="sold":
        rec=recommend(history,shop,[rec["items"][0][0]])
    sample=rows.copy()
    at=max((r[2] for r in rows),default=0)+1
    # 장애용 번호는 실제 입력의 허용 범위 밖에 예약한다.
    if mode[2]=="large":
        sample.append([shop,1000000,at,55000,0,0,0,0,0,5])
    elif mode[2]=="burst":
        sample.extend([[shop,1000000+i,at+i,3500,1,0,0,0,0,0] for i in range(4)])
    elif mode[2]=="duplicate" and sample:
        sample.append(sample[-1])
    fraud=inspect_orders(sample)
    allowed={(d["shop"],d["number"]) for d in fraud["decisions"] if not d["reasons"]}
    # 중복 주문은 최대 한 번만 조리한다.
    unique={(r[0],r[1]):r for r in sample if tuple(r[:2]) in allowed}
    offline=mode[3]=="offline"
    jobs=schedule(list(unique.values()),"deadline" if offline else mode[3],1 if offline else 2)
    group=[j for j in jobs if j["shop"]==shop]
    delivery=None
    if group and auth["track"]==200:
        # 선택 매장의 가장 최근 주문을 우선하고 묶음이면 최대 세 건이 준비될 때까지 기다린다.
        selected=sorted(group,key=lambda j:unique[shop,j["number"]][2],reverse=True)[:3 if mode[4]=="bundle" else 1]
        latest=unique[shop,selected[0]["number"]][2]
        base=min(r[2] for r in unique.values())
        ready=max(j["end"] for j in selected)-(latest-base)//1000
        delivery=plan(shop,home,mode[4],ready,len(selected)-1)
        delivery.update(orders=[j["number"] for j in selected],ready=ready)
    return dict(auth=auth,rec=rec,fraud=fraud,jobs=jobs,delivery=delivery)


def handler(event,context):
    """공개 원본과 입력 한도를 검사한다. 오류에는 원문, 신원, 예외를 포함하지 않는다."""
    def reply(status,value):
        return {"statusCode":status,"headers":{"content-type":"application/json","cache-control":"no-store"},
                "body":json.dumps(value,ensure_ascii=False)}
    if event.get("headers",{}).get("origin")!="https://ryucho7.github.io" or event.get("rawPath")!="/delivery/v1":
        return reply(403,{})
    try:
        body=event["body"]
        if not isinstance(body,str) or len(body)>9500 or event.get("isBase64Encoded"):
            raise ValueError()
        return reply(200,replay(json.loads(body)))
    except (ValueError,KeyError,TypeError,RecursionError):
        return reply(400,{"error":"입력 범위를 확인하세요."})
