"""기존 서비스에 쓰지 않고 숫자 장부만 재생하는 금융 실습 HTTP API다."""
import json
from bank import Book
from transfer import Transfers
from wallet import Wallet
from clearing import Batch
from risk import Desk

INTERNAL={"cafe","food","city","factory","supply","ticket","void"}
CUSTOM={"deposit","withdraw","open","save","load","send","delay","fail","lost","advance",
        "approve","reject","confirm","qr","redeem","refund","retry","settle","drift","match"}


def check(ok):
    if not ok:
        raise ValueError("실습 입력 확인")


def integer(x,low=0,high=100000000):
    return type(x)==int and low<=x<=high


class Session:
    """매 요청에서 이전 상태를 재구성한다. 실패한 계산의 일부만 외부에 저장하지 않는다."""
    def __init__(self):
        self.book=Book()
        self.wallet=Wallet()
        self.batch=Batch()
        self.transfers=Transfers()
        self.desk=Desk()
        self.history=[]
        self.city=self.power=self.cost=self.lots=0
        self.qr=None
        self.message="가상 장부 연결"

    def move(self,key,src,dst,won):
        if self.book.balance[src]<won:
            return False
        return self.book.post(key,src,dst,won)

    def refund(self,item):
        return self.wallet.refund(item,lambda row:self.batch.release(row,self.book.balance,self.book.post))

    def item(self,n):
        return next(r for r in self.wallet.sales.values() if r["id"]==n)

    def append(self,event):
        check(isinstance(event,list) and len(event)==3)
        op,k,v=event
        check(isinstance(op,str) and integer(k,0,2**48-1) and integer(v))
        check(len(self.history)<1600)
        seq=len(self.history)+1
        self.message=self.apply(op,k,v,seq)
        self.history.append(event)

    def apply(self,op,k,v,seq):
        b,w,t=self.book,self.wallet,self.transfers
        if op in ("cafe","food","ticket","city"):
            if op=="city":
                check(k==self.city and v>0)
                self.city+=v
            else:
                check(k>0)
            row=w.capture((op,k),op,k if op!="ticket" else 0,v,self.move)
            return row["state"]
        if op=="void":
            row=w.sales[("ticket",k)]
            check(row["won"]==v)
            return self.refund(row)
        if op=="supply":
            check(k==self.lots+1 and 0<v<=170000)
            if not self.move("lot"+str(k),"merchant","supplier",v):
                return "공급사 대금 보류"
            self.lots=k
            self.cost+=v
            return "공급사 지급"
        if op=="factory":
            check(k==self.power)
            src,dst=("merchant","energy") if v>k else ("energy","merchant")
            if v!=k and not self.move("power"+str(seq),src,dst,abs(v-k)):
                return "전력비 반영 보류"
            self.power=v
            return "공장 전력비 반영"
        check(op in CUSTOM)
        if op in ("approve","reject","confirm","refund","retry","redeem"):
            check(k>0 and v==0)
        else:
            check(k==0)
            if op in ("open","advance","settle","drift","match"):
                check(v==0)
            else:
                check(0<v<=500000)
        routes=dict(deposit=("cash","bank"),withdraw=("bank","cash"),save=("bank","saving"),load=("bank","wallet"))
        if op=="open":
            return b.open()
        if op in routes:
            if op=="save" and "saving" not in b.balance:
                return "계좌 개설 필요"
            if not self.move("cash"+str(seq),*routes[op],v):
                return "잔액 부족"
            return dict(deposit="입금 완료",withdraw="출금 완료",save="저축 완료",load="충전 완료")[op]
        if op in ("send","delay","lost","fail"):
            case=self.desk.submit(seq,v,t.minute,b.balance["friend"]==0)
            return t.request(seq,v,op,case["hold"],self.move)["state"]
        if op=="advance":
            t.advance(self.move)
            return "15분 경과"
        if op in ("approve","reject"):
            return t.decide(k,op=="approve",self.move)
        if op=="confirm":
            return t.confirm(k,lambda key,n:b.keys.get(key)==("reserve","friend",n))
        if op=="qr":
            self.qr=dict(id=seq,won=v)
            return "실습 QR 발급"
        if op=="redeem":
            check(self.qr and self.qr["id"]==k)
            if ("qr",k) in w.sales:
                return "중복 결제 차단"
            return w.capture(("qr",k),"qr",k,self.qr["won"],self.move)["state"]
        if op=="refund":
            return self.refund(self.item(k))
        if op=="retry":
            return w.pay(self.item(k),self.move)["state"]
        if op=="settle":
            return self.batch.settle(w.sales.values(),b.balance["holding"],b.post)
        self.batch.gap=100 if op=="drift" else 0
        return "대사 불일치 재현" if self.batch.gap else "대사표 재조회"

    def sync(self,data):
        """기존 주문에는 홀드나 취소를 전파하지 않는다. 증분을 먼저 반영한 뒤 수동 처리를 받는다."""
        orders,city,power,lots,tickets=(data[k] for k in ("orders","city","power","lots","tickets"))
        check(isinstance(orders,list) and len(orders)<=500 and integer(city) and integer(power))
        check(isinstance(lots,list) and len(lots)<=40 and isinstance(tickets,list) and len(tickets)<=100)
        check(city>=self.city and len(lots)>=self.lots)
        for shop,no,won in orders:
            check(integer(shop,0,1) and integer(no,1,999999) and integer(won))
            kind=("cafe","food")[shop]
            old=self.wallet.sales.get((kind,no))
            if old:
                check(old["won"]==won)
            else:
                self.append([kind,no,won])
        if city>self.city:
            self.append(["city",self.city,city-self.city])
        for key,status,amount in tickets:
            check(integer(key,1,2**48-1) and integer(status,0,1) and integer(amount,1))
            old=self.wallet.sales.get(("ticket",key))
            if old:
                check(old["won"]==amount)
                if status==0 and old["state"] in ("충전 필요","결제 완료"):
                    self.append(["void",key,amount])
            elif status:
                self.append(["ticket",key,amount])
        for index,(bean,noodle) in enumerate(lots,1):
            check(integer(bean,0,34000) and integer(noodle,0,34000) and bean+noodle>0)
            # 실습용 원두 3원/g, 면 2원/g. 공급사 지급은 입고가 확정된 차수만 허용한다.
            amount=bean*3+noodle*2
            if index<=self.lots:
                check(self.book.keys["lot"+str(index)]==("merchant","supplier",amount))
            elif self.book.balance["merchant"]>=amount:
                self.append(["supply",index,amount])
            else:
                break
        if power!=self.power and power-self.power<=self.book.balance["merchant"]:
            self.append(["factory",self.power,power])
        self.arrears=len(lots)-self.lots+int(power!=self.power)

    def result(self):
        audit=self.book.audit()
        settlement=self.batch.report(self.wallet.sales.values(),self.book.balance["holding"])
        wallet=self.wallet.snapshot()
        check(settlement["difference"]==self.batch.gap and self.book.balance["reserve"]==0)
        check(self.book.balance["fee"]==settlement["totalFee"])
        check(wallet["points"]==sum(r["points"] for r in wallet["sales"] if r["state"]=="결제 완료"))
        tx=[dict(**r,**{k:c[k] for k in ("path","score","count","hold")}) for r,c in
            zip(self.transfers.rows.values(),self.desk.cases)]
        return dict(events=self.history,message=self.message,balance=self.book.balance,audit=audit,
                    lines=self.book.history[-24:],wallet=wallet,qr=self.qr,settlement=settlement,tx=tx,
                    minute=self.transfers.minute,city=self.city,lots=self.lots,arrears=self.arrears)


def calculate(data):
    check(isinstance(data,dict) and set(data)=={"events","orders","city","power","lots","tickets","action"})
    session=Session()
    check(isinstance(data["events"],list) and len(data["events"])<=1600)
    for event in data["events"]:
        session.append(event)
    previous=len(session.history)
    session.sync(data)
    event=data["action"]
    if event is not None:
        check(isinstance(event,list) and len(event)==3 and event[0] in CUSTOM)
        # 정산 버튼을 누른 뒤 새 주문까지 조용히 포함하지 않는다.
        if previous!=len(session.history):
            session.message="새 내역 반영 · 다시 선택하세요"
        else:
            session.append(event)
    return session.result()


def handler(event,context):
    """가상 숫자 표본 이외의 필드는 거부하고 요청 원문을 기록하지 않는다."""
    def respond(status,body):
        return dict(statusCode=status,headers={"content-type":"application/json","cache-control":"no-store"},
                    body=json.dumps(body,ensure_ascii=False,separators=(",",":")))
    if event.get("headers",{}).get("origin")!="https://ryucho7.github.io" or event.get("rawPath")!="/finance/v1":
        return respond(403,{})
    try:
        raw=event["body"]
        check(isinstance(raw,str) and len(raw)<=100000 and not event.get("isBase64Encoded"))
        return respond(200,calculate(json.loads(raw)))
    except (KeyError,ValueError,TypeError,IndexError,StopIteration,RecursionError):
        return respond(400,dict(error="금융 실습 장부를 확인하세요."))
