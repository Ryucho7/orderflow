"""공개 체험의 주문 전이. 서버 시각과 장부만으로 중단된 시점부터 다시 계산한다."""
from datetime import datetime, timedelta, timezone
from hashlib import sha256
import json
import re

from kitchen import schedule
from dispatch import plan

KST = timezone(timedelta(hours=9))
PRICES = ((3500, 4200, 4800, 4500, 3200, 5900), (11500, 12500, 10500, 7500, 4000, 5900))
FAULTS = ("NONE", "LOSS", "HOLD", "DECLINE", "BLOCK", "FAIL", "CACHE", "DELAY")
FIELDS = dict(order="items version fault delivery", refund="id amount", recover="id", cancel="id",
              release="id", close="day", pause="", resume="", price="amount", receive="slot")


class Reject(Exception):
    """확정된 입력·업무 거절만 반환한다. 통신 실패는 별도로 처리한다."""

    def __init__(self, reason, status=409):
        super().__init__(reason)
        self.status = status


def check(ok, message="명령과 입력을 확인하세요.", status=409):
    if not ok:
        raise Reject(message, status)


def key(value):
    return isinstance(value, str) and re.fullmatch("[a-f0-9]{32}", value)


def fresh():
    return [dict(shop=i, version=1, surcharge=0, accepting=True, tickets=[], events=[],
                 stock=[dict(slot=j, qty=8, pending=0) for j in range(6)],
                 closes=[], requests={}, serial=100*(i+1)) for i in range(2)]


def emit(b, t, at, text, delta=0):
    # 지연 승인만 늦게 도착한다. 원래 발생 시각과 처리 가능 시각을 보존한다.
    snapshot = dict(stage=t["stage"], paid=t["paid"], refunded=t["refunded"], pos=t["number"],
                    attempts=t["attempts"], step=t["step"], stock=[s["qty"] for s in b["stock"]])
    available = at + (12000 if delta > 0 and t["fault"] == "DELAY" else 0)
    b["events"].insert(0, dict(seq=len(b["events"])+1, id=t["id"], at_ms=at, detail=text,
                               delta=delta, available=available, snapshot=json.dumps(snapshot)))


def reserve(b, t, sign):
    for stock, qty in zip(b["stock"], t["counts"]):
        stock["qty"] += sign*qty
        if stock["qty"] <= 2 and not stock["pending"]:
            stock["pending"] = 10


def compensate(b, t, at):
    # 접수가 미확정이면 환불과 자동 취소를 모두 막는다.
    check(not t["number"] and t["stage"] in ("RESERVED", "BLOCK"), "접수된 주문은 취소할 수 없습니다.")
    reserve(b, t, 1)
    t.update(stage="VOID", refunded=t["paid"])
    emit(b, t, at, "접수 전 승인 취소 · 재고 복원", -t["paid"])


def order(b, c, now):
    counts, fault = c["items"], c["fault"]
    check(isinstance(counts, list) and len(counts) == 6 and
          all(type(x) is int and 0 <= x <= 10 for x in counts) and 1 <= sum(counts) <= 10
          and type(c["delivery"]) is bool and fault in FAULTS and type(c["version"]) is int)
    check(b["accepting"], "본사가 접수를 중단했습니다.")
    check(c["version"] == b["version"], "가격이 바뀌었습니다. 새 가격을 확인하세요.")
    check(len(b["tickets"]) < 30, "매장별 주문 한도 30건에 도달했습니다.", 422)
    prices = [n+b["surcharge"] for n in PRICES[b["shop"]]]
    amount = sum(q*p for q, p in zip(counts, prices))
    t = dict(id=c["token"], items=",".join(map(str, counts)), counts=counts, amount=amount,
             unit_prices=prices, stage="NEW", fault=fault, delivery=c["delivery"], created=now,
             attempts=0, number=None, step=None, paid=0, refunded=0, due=None, day=None)
    b["tickets"].insert(0, t)
    emit(b, t, now, "AWS Lambda · 주문 요청 접수")
    if fault == "CACHE":
        emit(b, t, now, "캐시 장애 실습 · 원장 키 확인")
    shortage = [s for s, q in zip(b["stock"], counts) if s["qty"] < q]
    if shortage or fault == "DECLINE":
        for s in shortage:
            s["pending"] = 10
        t.update(stage="REJECT")
        emit(b, t, now, "재고 부족 · 자동 발주" if shortage else "카드 승인 거절 · 재고 유지")
        return
    reserve(b, t, -1)
    t.update(stage="BLOCK" if fault == "BLOCK" else "RESERVED", paid=amount,
             due=None if fault == "BLOCK" else now+1600)
    emit(b, t, now, "모의 카드 승인 · 재고 예약", amount)


def pos(b, t, at):
    # POS 저장과 확인을 분리한다. 접수 번호가 있으면 같은 번호로 대조한다.
    if t["fault"] == "FAIL":
        compensate(b, t, at)
        return
    t["attempts"] += 1
    if t["number"] is None:
        b["serial"] += 1
        t.update(number=b["serial"], step=0, received=at)
        emit(b, t, at, f'POS #{b["serial"]} 저장')
        if t["fault"] in ("LOSS", "HOLD"):
            hold = t["fault"] == "HOLD"
            t.update(stage="HOLD" if hold else "LOST", issue=at, due=None if hold else at+4500)
            emit(b, t, at, "POS 응답 유실 · 확인 보류")
            return
    else:
        t["recovered"] = at
        emit(b, t, at, "동일 주문 번호 확인 · 중복 접수 방지")
    # 기존 프로젝트의 메뉴별 소요 시간과 배차 함수를 그대로 사용한다.
    seconds = schedule([[b["shop"], t["number"], at, 0, *t["counts"]]], "fifo", 1)[0]["end"]
    route = plan(b["shop"], t["number"] % 3, "normal", seconds, 0)
    start = max([at] + [o["ready"] for o in b["tickets"] if "ready" in o])
    ready = start + max(3000, seconds*1000//60)
    travel = max(6000, int((route["eta"]-route["pickup"])*1000/60)) if t["delivery"] else 0
    t.update(stage="COOK", step=1, cook_start=start, ready=ready, seconds=seconds, due=ready,
             arrival=ready+travel, rider=route["winner"] if travel else None, meters=route["meters"] if travel else 0)
    emit(b, t, at, "접수 확인 · 조리 예약" + (" 및 배차" if travel else ""))


def advance(b, now):
    """탭을 닫아도 예약 순서가 달라지지 않도록 기한순으로 경과한 단계만 재생한다."""
    changed = False
    while True:
        t = min((o for o in b["tickets"] if o["due"] is not None and o["due"] <= now),
                key=lambda o: (o["due"], o["created"], o["id"]), default=None)
        if not t:
            return changed
        changed = True
        at, t["due"] = t["due"], None
        if t["stage"] in ("RESERVED", "RETRY", "LOST"):
            pos(b, t, at)
        elif t["stage"] == "COOK" and t["delivery"]:
            t.update(stage="ROAD", step=2, due=t["arrival"])
            emit(b, t, at, "조리 완료 · 기사 픽업")
        else:
            t.update(stage="DONE", step=3, day=datetime.fromtimestamp(at/1000, KST).date().isoformat(),
                     net=t["amount"]-t["amount"]*3//100)
            emit(b, t, at, "전달 완료 · 정산 원표 반영")


def sales(b):
    days = {}
    for t in b["tickets"]:
        if t["stage"] != "DONE":
            continue
        d = days.setdefault(t["day"], dict(day=t["day"], gross=0, refund=0, fee=0, net=0, count=0, gap=0))
        due = t["amount"]-t["refunded"]
        d["count"] += 1
        d["gross"] += t["amount"]
        d["refund"] += t["refunded"]
        d["gap"] += t["paid"]-t["amount"]
        d["fee"] += due*3//100
        d["net"] += due-due*3//100
    return days


def action(shops, c, now):
    check(isinstance(c, dict) and type(c.get("shop")) is int and c["shop"] in (0, 1)
          and key(c.get("token")) and isinstance(c.get("type"), str) and c["type"] in FIELDS, status=400)
    b, kind, token = shops[c["shop"]], c["type"], c["token"]
    check(set(c) == {"shop", "type", "token", *FIELDS[kind].split()}, status=400)
    digest = sha256(json.dumps(c, sort_keys=True).encode()).hexdigest()
    if token in b["requests"]:
        check(digest == b["requests"][token], "같은 요청 번호의 내용이 다릅니다.")
        return True
    check(len(b["requests"]) < 150, "매장별 명령 한도에 도달했습니다.", 422)
    if kind == "order":
        order(b, c, now)
    elif kind == "price":
        check(type(c["amount"]) is int and 0 <= c["amount"] <= 2000)
        b["version"] += 1
        b["surcharge"] = c["amount"]
    elif kind in ("pause", "resume"):
        b["accepting"] = kind == "resume"
    elif kind == "receive":
        check(type(c["slot"]) is int and c["slot"] in range(6))
        stock = b["stock"][c["slot"]]
        check(stock["pending"], "대기 중인 발주가 없습니다.")
        stock["qty"] += stock["pending"]
        stock["pending"] = 0
    elif kind == "close":
        check(isinstance(c["day"], str))
        row = sales(b).get(c["day"])
        check(row and not row["gap"], "승인과 전달 내역을 확인하세요.")
        prior = sum(v["adjustment"] for v in b["closes"] if v["day"] == c["day"])
        b["closes"].insert(0, dict(day=c["day"], at_ms=now, net=row["net"], adjustment=row["net"]-prior))
    else:
        check(key(c["id"]))
        t = next((o for o in b["tickets"] if o["id"] == c["id"]), None)
        check(t, "해당 매장 주문이 없습니다.")
        if kind == "recover":
            check(t["stage"] in ("HOLD", "LOST"), "이미 대조된 주문입니다.")
            t.update(stage="RETRY", due=now)
            emit(b, t, now, "직원 대조 요청")
        elif kind == "release":
            check(t["stage"] == "BLOCK")
            t.update(stage="RESERVED", due=now)
            emit(b, t, now, "직원 확인 · 접수 재개")
        elif kind == "cancel":
            compensate(b, t, now)
        elif kind == "refund":
            check(t["stage"] == "DONE" and type(c["amount"]) is int and 0 < c["amount"] <= t["paid"]-t["refunded"],
                  "전달 여부와 환불 잔액을 확인하세요.")
            t["refunded"] += c["amount"]
            emit(b, t, now, "모의 카드 환불", -c["amount"])
    b["requests"][token] = digest
    return False


def view(b, now):
    """분별 승인 순액과 미확인 건수를 집계한다. 로컬 전용 브로커 지표를 생성하지 않는다."""
    events, minutes = [], {}
    for raw in b["events"]:
        sent = raw["available"] <= now
        events.append(dict(raw, sent=sent))
        if sent:
            minute = datetime.fromtimestamp(raw["at_ms"]/1000, KST).strftime("%Y-%m-%d %H:%M")
            agg = minutes.setdefault(minute, dict(minute_kst=minute, amount=0, count=0))
            agg["count"] += 1
            agg["amount"] += raw["delta"]
    tickets = b["tickets"]
    metrics = dict(receipts=sum(1 for t in tickets if t["number"]),
                   unresolved=sum(t["stage"] in ("LOST", "HOLD") for t in tickets),
                   kitchen=sum(t["stage"] == "COOK" for t in tickets),
                   balance=sum(t["paid"]-t["refunded"] for t in tickets),
                   processed=sum(e["sent"] for e in events), total=len(events),
                   pending=sum(not e["sent"] for e in events),
                   late=sum(e["sent"] and e["available"] > e["at_ms"] for e in events),
                   streamed=sum(m["amount"] for m in minutes.values()))
    return dict(shop=b["shop"], version=b["version"], surcharge=b["surcharge"], accepting=b["accepting"],
                stock=b["stock"], events=events, tickets=tickets, days=list(sales(b).values()), closes=b["closes"][:20],
                minute=[minutes[k] for k in sorted(minutes, reverse=True)[:6]], metrics=metrics)
