"""한 장부에 확정된 마트 명령만 순서대로 적용한다. 가격과 판매 당시 LOT를 함께 보존한다."""
from collections import Counter
from product import Catalog
from pricing import quote,after_return
from checkout import Checkout,split,refund,parking
from shelf import Shelf,replenish
from fresh import Lots,discount,eligible
from warehouse import allocate
from purchase import purchase
from trace import recall
from factory import material
from forecast import forecast
from dispatch import plan
from risk import classify
from clearing import fee


def guard(ok):
    if not ok:
        raise ValueError("마트 이력 확인")


class Market:
    def __init__(self,finance):
        self.bank=finance
        self.catalog=Catalog()
        self.shelf=Shelf(len(self.catalog.items))
        self.stock=Lots()
        self.checkout=Checkout()
        self.cart=Counter()
        self.destination=0
        self.member=self.joined=self.delivery=False
        self.points=self.mode=self.used=self.sequence=self.rejected=0
        self.review=None
        self.last="마트 개장"
        self.factory=[]
        self.paid_cost=0
        self.returns=[]
        self.stale=0
        self.sales=[]
        self.log=[]
        self.next_supply=1
        for p in self.catalog.items:
            i=p["id"]
            self.stock.add(str(i+1)+"A",i,6 if i!=1 else 12,0,p["life"])
            self.stock.add(str(i+1)+"B",i,0,8,p["life"]+6)

    def balance(self):
        # 한 장부에서 한 번만 지급하는 행사 포인트다. 적립 부족분은 후속 적립에서 상계한다.
        return self.bank.wallet.points+2000*int(self.joined)-self.used

    def lots(self,i):
        return eligible([r for r in self.stock.rows.values() if r["sku"]==i],self.stock.hour)

    def available(self,i,key="on"):
        return sum(r[key] for r in self.lots(i))

    def pick(self,i,n,key):
        """WarehouseFlow의 FEFO를 매대와 창고에 각각 적용한다. 이 단계에서는 예약만 계산한다."""
        rows=[dict(r,qty=r[key]) for r in self.lots(i)]
        return allocate(rows,n,self.stock.hour)

    def units(self):
        units=[]
        for i,n in sorted(self.cart.items()):
            p=self.catalog.items[i]
            for lot in self.pick(i,n,"on"):
                mark=discount(lot["expires"]-self.stock.hour)
                for _ in range(lot["qty"]):
                    units.append(dict(id=len(units)+1,code=lot["code"],sku=i,price=p["price"],
                                      cost=p["cost"],version=p["version"],mark=mark))
        return units

    def price(self,units,member):
        """주문 이후 단가가 바뀌어도 최초 결제 시점의 버전과 할인율을 재사용한다."""
        lines=[]
        for sku in sorted({u["sku"] for u in units}):
            group=[u for u in units if u["sku"]==sku]
            result=quote(sku,group[0]["price"],[u["mark"] for u in group],member)
            lines.append(dict(sku=sku,qty=len(group),marks=[u["mark"] for u in group],**result))
        return dict(lines=lines,amount=sum(r["amount"] for r in lines),before=sum(r["before"] for r in lines))

    def preview(self):
        for i,n in self.cart.items():
            if i in self.shelf.frozen:
                return dict(error="실사 필요",amount=0,lines=[],before=0)
            if self.shelf.tags[i]!=self.catalog.items[i]["version"]:
                return dict(error="가격표 동기화 필요",amount=0,lines=[],before=0)
            if self.available(i)<n:
                return dict(error="판매 가능한 재고 부족",amount=0,lines=[],before=0)
        result=self.price(self.units(),self.member)
        b=self.bank.book.balance
        spend=min(max(0,self.balance()),self.points)
        result["tender"]=split(result["amount"],spend,b["wallet"],b["bank"],self.mode)
        return result

    def capture(self,n,rev,tender):
        """계좌분을 지갑으로 넘긴 뒤 동일 금융 원장에서 결제와 적립을 한 번만 처리한다."""
        f=self.bank
        code=str(n)+"-"+str(rev)
        if tender["bank"]:
            f.book.post("fund"+code,"bank","wallet",tender["bank"])
        amount=tender["total"]-tender["points"]
        item=f.wallet.capture(("mart",code),"mart",n,amount,f.move)
        guard(item["state"]=="결제 완료")
        self.used+=tender["points"]
        return item

    def pay(self,op,n,expected):
        if n in self.checkout.bills:
            return "이미 발행된 영수증"
        preview=self.preview()
        if not self.cart:
            return "장바구니가 비었습니다"
        if "error" in preview:
            return preview["error"]
        if n!=len(self.checkout.bills)+1 or preview["amount"]!=expected:
            return "결제 금액 재확인"
        if not preview["tender"]:
            return "잔액 부족 · 금융센터에서 충전하세요"
        # 같은 영수증을 다시 심사하지 않도록 보류 중에는 카트와 결제 조건을 잠근다.
        risk=classify([expected,0,1])
        tender=preview["tender"]
        if op=="approve":
            if not self.review or self.review["n"]!=n or tender!=self.review["tender"]:
                return "심사 조건 변경 · 반려 후 재확인"
        elif risk["hold"]:
            self.review=dict(n=n,total=expected,tender=tender,**risk)
            return "위험 심사 보류"
        self.review=None
        if op=="decline":
            return "승인 거절 · 재고와 잔액 유지"
        units=self.units()
        item=self.capture(n,0,tender)
        for u in units:
            r=self.stock.rows[u["code"]]
            r["on"]-=1
            r["sold"]+=1
        bill=dict(id=n,member=self.member,units=units,original=expected,tender=tender,rev=0,sale=item,
                  route=plan(0,self.destination,"normal",10,0) if self.delivery else None,
                  dest=self.destination if self.delivery else 0,stage=0)
        self.checkout.record(n,bill,op=="lost")
        self.cart.clear()
        self.points=0
        self.sales.append([self.stock.hour,expected])
        return "결과 미확인 · 전표 조회 필요" if op=="lost" else "결제 완료"

    def take_back(self,n,unit):
        """원결제 전체를 역분개하고 남은 순액만 다시 기록한다. 장부 저장은 두 단계가 모두 끝난 뒤다."""
        bill=self.checkout.bills[n]
        row=next((u for u in bill["units"] if u["id"]==unit),None)
        if not row:
            return "이미 반품한 상품"
        if bill["route"] and bill["stage"] in (1,2):
            return "배송 중 반품 보류"
        rest=[u for u in bill["units"] if u["id"]!=unit]
        net=self.price(rest,bill["member"])["amount"]
        old=bill["tender"]
        # 묶음 해제 뒤 낱개 합계가 원 결제액보다 커도 그 차이를 추가 청구하지 않는다.
        net=min(old["total"],net)
        amount=after_return(old["total"],net)
        retained,back=refund(old,net)
        if amount:
            f=self.bank
            if f.refund(bill["sale"])!="환불 완료":
                return "환불 보류 · 가맹점 잔액 확인"
            self.used-=old["points"]
            rev=bill["rev"]+1
            if old["bank"]:
                f.book.post("restore"+str(n)+"-"+str(rev),"wallet","bank",old["bank"])
            if rest:
                bill["sale"]=self.capture(n,rev,retained)
            bill.update(rev=rev,tender=retained)
        bill["units"]=rest
        state=self.stock.restore(row["code"])
        self.returns.append(dict(bill=n,sku=row["sku"],amount=amount,stock=state,**back))
        self.sales.append([self.stock.hour,-amount])
        return "반품 완료 · "+format(amount,",")+"원"

    def demand(self,i,weekday,rush):
        # 원두·제면 모델을 포장 단위로 환산한다. 나머지는 가상 매장 판매량으로 보정한다.
        line=int(i in (1,2,6))
        baseline=forecast(line,weekday,rush)["count"]
        sold=sum(r["sold"] for r in self.stock.rows.values() if r["sku"]==i)
        count=max(2,(baseline+19)//20)+sold
        grams=500 if line else 250
        amount=self.available(i)+self.available(i,"rack")
        pending=self.shelf.pending.get(i,{}).get("qty",0)
        plan=purchase(line,amount*grams,count*grams,pending=pending*grams)
        return dict(count=count,qty=min(20,plan["quantity"]//grams),line=line,grams=grams,supplier=plan["supplier"])

    def supply(self,op,i,k,day,rush):
        rows=self.lots(i)
        on=self.available(i)
        if op in ("sensor","late","count"):
            seq=self.shelf.sequence[i]+int(op!="late")
            if not self.shelf.sense(i,seq,on+int(op=="sensor"),on):
                self.stale+=1
                return "과거 센서값 무시"
            return "실사 필요" if i in self.shelf.frozen else "실사 일치"
        if i in self.shelf.frozen:
            return "먼저 실사하세요"
        if op=="fill":
            amount=replenish(max(0,14-on),self.available(i,"rack"),8)
            for part in self.pick(i,amount,"rack"):
                lot=self.stock.rows[part["code"]]
                lot["rack"]-=part["qty"]
                lot["on"]+=part["qty"]
            return "매대 보충 "+str(amount)+"개"
        d=self.demand(i,day,rush)
        if op=="order":
            if i in self.shelf.pending:
                return "기존 발주 확인"
            if not self.shelf.request(i,d["qty"],self.next_supply):
                return "추가 발주 불필요"
            self.next_supply+=1
            return "자동 발주 생성"
        ticket=self.shelf.pending.get(i)
        if not ticket or ticket["no"]!=k:
            return "추가 입고 없음"
        cost=ticket["qty"]*self.catalog.items[i]["cost"]
        if self.bank.book.balance["merchant"]<cost:
            return "매입 자금 부족"
        if not ticket.get("ready"):
            return "생산 검사 필요"
        amount=self.shelf.receive(i,k)
        self.bank.book.post("supplyM"+str(k),"merchant","supplier",cost)
        self.paid_cost+=cost
        self.stock.add("M"+str(k),i,0,amount,self.catalog.items[i]["life"]+6)
        return "창고 입고 완료"

    def apply(self,op,i,k,day,rush):
        if self.checkout.pending is not None:
            if op!="confirm":
                return "기존 승인부터 확인하세요"
            bill=self.checkout.bills[self.checkout.pending]
            matched=bill["sale"]["state"]=="결제 완료" and all(self.stock.rows[u["code"]]["sold"]>0 for u in bill["units"])
            return "전표 확인 완료" if self.checkout.confirm(i,matched) else "확인 보류"
        if self.review and op not in ("approve","reject"):
            return "심사 결과가 필요합니다"
        if op in ("scan","remove","revise","label","sensor","count","late","fill","order","produce","receive","recall"):
            guard(0<=i<len(self.catalog.items))
        if op=="scan":
            p=self.catalog.scan(str(k))
            guard(p["id"]==i)
            if self.cart[i]>=min(20,self.available(i)) or sum(self.cart.values())>=40:
                return "재고 또는 카트 한도"
            self.cart[i]+=1
            return "상품 담기"
        if op=="remove":
            if self.cart[i]>1:
                self.cart[i]-=1
            else:
                self.cart.pop(i,None)
            return "수량 변경"
        if op=="reset":
            self.cart.clear()
            return "장바구니 비움"
        if op=="sample":
            self.cart=Counter({0:2,1:5,2:1})
            return "행사 상품 8개 담기"
        if op=="revise":
            p=self.catalog.items[i]
            return "상품 가격 변경" if self.catalog.revise(i,k,p["version"]) else "기존 가격 유지"
        if op=="label":
            self.shelf.label(i,self.catalog.items[i]["version"])
            return "가격표 동기화"
        if op=="join":
            self.joined=True
            return "회원 혜택 적용 · 1회 한정"
        if op=="member":
            self.member=not self.member
            return "회원가 비교"
        if op=="points":
            guard(k<=500000)
            self.points=k
            return "포인트 선택"
        if op=="mode":
            guard(i in (0,1,2))
            self.mode=i
            return "결제 수단 변경"
        if op=="delivery":
            guard(i in (0,1,2,3))
            self.delivery=i>0
            self.destination=max(0,i-1)
            return "수령 방법 변경"
        if op=="ship":
            b=self.checkout.bills[i]
            guard(b["route"] and b["units"] and k<=3)
            b["stage"]=max(k,b["stage"])
            return "배송 상태 반영"
        if op in ("pay","lost","decline","approve"):
            return self.pay(op,i,k)
        if op=="reject":
            self.review=None
            self.rejected+=1
            return "결제 반려"
        if op=="confirm":
            return "추가 승인 없음"
        if op=="return":
            return self.take_back(i,k)
        if op=="settle":
            return self.bank.batch.settle(self.bank.wallet.sales.values(),self.bank.book.balance["holding"],self.bank.book.post)
        if op=="time":
            guard(i in (1,2,6,24))
            return "기간 경과 · 폐기 "+str(self.stock.advance(i))+"개"
        if op=="recall":
            lot=list(self.stock.rows.values())[k]
            guard(lot["sku"]==i)
            lot["hold"]=True
            return "해당 LOT 격리"
        if op=="produce":
            ticket=self.shelf.pending[i]
            if ticket["no"]!=k or ticket.get("ready"):
                return "추가 생산 없음"
            d=self.demand(i,day,rush)
            # 마트 자체 브랜드의 가상 생산 지시다. 기존 매장 생산분을 가져오지 않는다.
            result=material(d["line"],ticket["qty"]*d["grams"],["start","inspect","pass"])
            ticket.update(ready=True,raw=result["raw"],good=result["good"])
            return "생산 검사 통과"
        guard(op in ("sensor","count","late","fill","order","receive"))
        return self.supply(op,i,k,day,rush)

    def append(self,event):
        guard(type(event)==list and len(event)==6 and len(self.log)<300)
        offset,op,i,k,day,rush=event
        guard(type(op)==str and all(type(v)==int and v>=0 for v in (offset,i,k,day,rush)))
        guard(i<=1000 and k<=9999999999999 and day<7 and rush<=1)
        self.last=self.apply(op,i,k,day,rush)
        # 임계치에 이른 품목만 자동 발주하고 입고 전까지 같은 SKU의 주문을 유지한다.
        if op in ("pay","approve","confirm","time","recall") and not self.checkout.pending:
            for sku in range(len(self.catalog.items)):
                if self.available(sku)+self.available(sku,"rack")<=4 and sku not in self.shelf.pending:
                    self.supply("order",sku,0,day,rush)
        self.log.append(event)

    def result(self,day,rush):
        waste=self.stock.audit()
        rows=list(self.stock.rows.values())
        bills=list(self.checkout.bills.values())
        # 회수 범위는 원판매 LOT에 남은 단위로 추적하고 반품분은 제외한다.
        lots=[]
        for r in rows:
            orders=[[b["id"],sum(u["code"]==r["code"] for u in b["units"])] for b in bills]
            node=dict(code=r["code"],orders=[pair for pair in orders if pair[1]],remaining=r["on"]+r["rack"])
            affected=recall({"lots":[node]},r["code"])
            guard(sum(q for _,q in affected["orders"])==r["sold"])
            lots.append(dict(**r,orders=affected["orders"]))
        items=[]
        for p in self.catalog.items:
            i=p["id"]
            items.append(dict(**p,available=self.available(i),rack=self.available(i,"rack"),
                tag=self.shelf.tags[i],frozen=i in self.shelf.frozen,forecast=self.demand(i,day,rush),
                pending=self.shelf.pending.get(i),measured=self.shelf.measured[i]))
        # 동일 품목과 할인율의 반품 견적은 한 번만 계산한다. 실제 처리 시에는 원 판매 기록으로 다시 계산한다.
        for b in bills:
            cache={}
            for u in b["units"]:
                key=(u["sku"],u["mark"])
                if key not in cache:
                    kept=self.price([r for r in b["units"] if r!=u],b["member"])["amount"]
                    cache[key]=max(0,b["tender"]["total"]-kept)
                u["back"]=cache[key]
        gross=sum(b["tender"]["total"] for b in bills)
        cost=sum(u["cost"] for b in bills for u in b["units"])
        expired=sum(r["waste"]*self.catalog.items[r["sku"]]["cost"] for r in rows)
        fees=sum(fee(b["tender"]["total"]-b["tender"]["points"]) for b in bills)
        guard(sum(b["tender"]["points"] for b in bills)==self.used)
        guard(sum(sum(b["tender"][s] for s in ("bank","wallet")) for b in bills)==
              sum(r["won"] for r in self.bank.wallet.sales.values() if r["shop"]=="mart" and r["state"]=="결제 완료"))
        return dict(rush=rush,merchant=self.bank.book.balance["merchant"],items=items,lots=lots,cart=self.cart,preview=self.preview(),mode=self.mode,member=self.member,
                    joined=self.joined,points=self.points,used=self.used,available=self.balance(),changes=self.catalog.changes,
                    review=self.review,pending=self.checkout.pending,returns=self.returns,bills=bills,
                    delivery=self.destination+1 if self.delivery else 0,stale=self.stale,
                    stock=sum(r["available"] for r in items),waste=waste,gross=gross,cost=cost,expired=expired,
                    fees=fees,margin=gross-self.used-cost-expired-fees,parking=parking(gross),hour=self.stock.hour,
                    purchase=self.paid_cost,message=self.last,log=self.log,series=self.stock.series,sales=self.sales)
