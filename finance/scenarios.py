"""화면과 같은 이벤트 재생을 수천 번 반복해 대응하는 원장 불변식을 독립 확인한다."""
import sys,random,pathlib,os
sys.path.insert(0,str(pathlib.Path(os.getenv("DC_OUT","build"))/"finance.zip"))
from runner import calculate
calls=0
rng=random.Random(617)
for run in range(25):
    data=dict(events=[],orders=[],tickets=[],city=0,power=0,lots=[],action=None)
    m=calculate(data)
    loaded=0
    for i in range(130):
        data.update(events=m["events"],action=None)
        v=rng.choice([3500,999,2000,5000,120000])
        cmd=rng.choice("buy buy city lot power send delay lost fail qr check refund retry load settle settle drift match advance review confirm".split())
        if cmd=="buy":data["orders"].append([rng.randint(0,1),i+1,v])
        elif cmd=="city":data["city"]+=500
        elif cmd=="power":data["power"]=rng.randint(0,10000)
        elif cmd=="lot":data["lots"].append([rng.randint(1,34000),0])
        elif cmd in ("send","delay","lost","fail","load","qr"):
            data["action"]=[cmd,0,v]
        elif cmd=="check" and m["qr"]:
            data["action"]=["redeem",m["qr"]["id"],0]
        elif cmd in ("refund","retry") and m["wallet"]["sales"]:
            data["action"]=[cmd,rng.choice(m["wallet"]["sales"])["id"],0]
        elif cmd in ("settle","drift","match","advance"):
            data["action"]=[cmd,0,0]
        elif cmd in ("review","confirm") and m["tx"]:
            data["action"]=["confirm" if cmd=="confirm" else rng.choice(["approve","reject"]),rng.choice(m["tx"])["id"],0]
        m=calculate(data)
        # 잔액 부족으로 거절된 충전 요청은 확정 자금의 합계에 포함하지 않는다.
        if cmd=='load' and m['message']=='충전 완료':loaded+=v
        calls+=1
        b=m["balance"]
        assert sum(b.values())==2450000 and min(b.values())>=0
        assert b["wallet"]==50000+loaded-m["wallet"]["gross"]
        assert b["merchant"]==2000000+m["settlement"]["paid"]-b["supplier"]-b["energy"]
        assert m["wallet"]["gross"]==b["holding"]+m["settlement"]["paid"]+b["fee"]
        assert b["friend"]==sum(r["amount"] for r in m["tx"] if r["state"] in ("송금 완료","결과 미확인"))
print("합성 복합 시나리오",calls,"단계 전체 계정·지갑·정산·수취 불변식 검증")
