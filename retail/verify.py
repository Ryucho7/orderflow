"""배포 ZIP에서 주문·가격·입고·금융 취소의 경계 조건을 함께 검사한다."""
import unittest,os,sys,pathlib,json
sys.path.insert(0,str(pathlib.Path(os.getenv("DC_OUT","build"))/"retail.zip"))
from runner import calculate,handler
from product import barcode


def initial():
    return dict(book=dict(events=[],orders=[],tickets=[],lots=[],city=0,power=0,action=None),log=[],command=None,rush=0)


class Integration(unittest.TestCase):
    def setUp(self):
        self.data=initial()

    def act(self,op,k=0,v=0,finance=False):
        """서버 응답을 브라우저와 같은 순서로 저장한 뒤 다음 호출에서 재생한다."""
        cmd=[op,k,v]
        self.data["command"]=None if finance else cmd
        self.data["book"]["action"]=cmd if finance else None
        self.full=calculate(self.data)
        self.data["log"]=self.full["market"]["log"]
        self.data["book"]["events"]=self.full["events"]
        self.assertEqual(self.full["audit"]["difference"],0)
        return self.full["market"]

    def test_combo(self):
        """1+1을 먼저 반품해 차액이 없고 이후 낱개 가격과 포인트를 대조한다."""
        self.act("join")
        self.act("points",0,2000)
        m=self.act("sample")
        self.assertEqual((m["preview"]["amount"],m["preview"]["before"]),(12600,19000))
        m=self.act("pay",1,12600)
        self.assertEqual(m["wallet"],39400)
        self.assertEqual((m["parking"],m["due"],m["available"]),(30,10388,106))
        m=self.act("settle",finance=True)
        self.assertEqual(m["paid"],10388)
        m=self.act("return",1,1)
        self.assertEqual((m["wallet"],m["items"][0]["available"]),(39400,5))
        self.assertEqual(self.act("return",1,1)["message"],"이미 반품한 상품")
        self.assertEqual(self.act("return",1,2)["parking"],0)
        for i in range(3,9):
            m=self.act("return",1,i)
        self.assertEqual((m["wallet"],m["bank"],m["available"]),(50000,300000,2000))
        self.assertEqual((m["gross"],m["paid"],m["due"]),(0,0,0))

    def test_interleave(self):
        """기존 주문과 입금, 복합결제와 입금 이후의 취소를 같은 금융 장부에 섞는다."""
        self.data["book"]["orders"]=[[0,101,3500]]
        self.assertEqual(self.act("sample")["message"],"새 기록 반영 · 다시 선택하세요")
        self.act("sample")
        self.act("mode",2)
        m=self.act("lost",1,12600)
        self.assertEqual((m["wallet"],m["bank"],m["pending"]),(41500,292400,1))
        self.assertEqual(self.act("pay",1,12600)["pending"],1)
        self.assertIsNone(self.act("confirm",1)["pending"])
        self.act("deposit",0,10000,True)
        self.act("settle",finance=True)
        self.assertEqual(self.act("return",1,8)["bank"],308000)
        self.assertEqual(self.act("return",1,1)["wallet"],41500)
        with self.assertRaises(ValueError):
            self.act("refund",3,0,True)

    def test_stock(self):
        """가격표 지연과 센서 역순은 결제를 막고 만료 상품은 다시 진열하지 않는다."""
        self.act("scan",2,int(barcode(2)))
        self.act("revise",2,7000)
        self.assertIn("동기화",self.act("pay",1,5600)["message"])
        self.act("label",2)
        self.act("sensor",2)
        self.assertEqual(self.act("late",2)["stale"],1)
        self.assertEqual(self.act("pay",1,4900)["message"],"실사 필요")
        self.act("count",2)
        self.act("pay",1,4900)
        self.assertEqual(self.act("time",2)["waste"],5)
        m=self.act("return",1,1)
        self.assertEqual((m["waste"],m["items"][2]["available"]),(6,0))
        self.assertEqual(self.act("fill",2)["items"][2]["available"],8)
        self.assertEqual(self.act("recall",2,5)["items"][2]["available"],0)

    def test_order(self):
        """같은 입고 확인이 매입과 입고를 두 번 만들지 않는다."""
        self.act("recall",1,2)
        m=self.act("recall",1,3)
        self.assertEqual(m["items"][1]["pending"]["no"],1)
        self.assertEqual(self.act("order",1)["message"],"기존 발주 확인")
        self.assertEqual(self.act("receive",1,1)["message"],"생산 검사 필요")
        self.act("produce",1,1)
        first=self.act("receive",1,1)
        again=self.act("receive",1,1)
        self.assertGreater(first["purchase"],0)
        self.assertEqual((first["stock"],first["purchase"]),(again["stock"],again["purchase"]))

    def test_risk(self):
        """고액은 심사 전 잔액을 건드리지 않는다."""
        self.act("revise",4,25000)
        self.act("label",4)
        self.act("mode",1)
        for _ in range(5):
            self.act("scan",4,int(barcode(4)))
        m=self.act("pay",1,125000)
        self.assertTrue(m["review"]["hold"])
        self.assertEqual(m["bank"],300000)
        self.assertEqual(self.act("approve",1,125000)["bank"],175000)

    def test_traffic(self):
        """구매 혜택을 해제해도 이미 출차한 차량에 차액을 추가로 청구하지 않는다."""
        city=dict(rows=[],events=[["park",0],["tick",0],["tick",0]],energy=0)
        self.assertEqual(calculate(dict(city=city,bonus=30))["parking"]["current"]["won"],0)
        city["events"].append(["leave",501])
        self.assertEqual(calculate(dict(city=city,bonus=0))["parking"]["settled"],0)


    def test_points(self):
        """포인트로 전액 결제한 전표도 지급과 취소 시 지갑 금액을 바꾸지 않는다."""
        self.act("join")
        self.act("points",0,2000)
        self.act("scan",5,int(barcode(5)))
        m=self.act("pay",1,800)
        self.assertEqual((m["available"],m["wallet"],m["due"]),(1200,50000,0))
        self.act("settle",finance=True)
        m=self.act("return",1,1)
        self.assertEqual((m["gross"],m["available"],m["wallet"]),(0,2000,50000))

    def test_expensive_single(self):
        """묶음 해제로 합계가 올라도 원 결제액을 넘지 않으며 모든 단위 반환 후 차이가 없다."""
        self.act("revise",1,2000)
        self.act("label",1)
        for i in range(5):
            self.act("scan",1,int(barcode(1)))
        self.act("pay",1,4000)
        for i in range(1,6):
            m=self.act("return",1,i)
            self.assertLessEqual(m["gross"],4000)
        self.assertEqual(m["wallet"],50000)

    def test_pending_settlement(self):
        """승인 응답 유실 상태는 금융센터 정산도 차단한다."""
        self.act("sample")
        self.act("lost",1,12600)
        self.assertEqual(self.act("settle",finance=True)["paid"],0)
        self.act("confirm",1)
        self.assertEqual(self.act("settle",finance=True)["paid"],12348)

    def test_reverse_delivery(self):
        """늦은 배송 단계는 진행 상태를 되돌리지 않고 이동 중 반품을 허용하지 않는다."""
        self.act("sample")
        self.act("delivery",3)
        self.act("pay",1,12600)
        self.act("ship",1,2)
        self.assertEqual(self.act("ship",1,1)["bills"][0]["stage"],2)
        self.assertEqual(self.act("return",1,8)["message"],"배송 중 반품 보류")
        self.act("ship",1,3)
        self.assertEqual(self.act("return",1,8)["gross"],7000)

    def test_bounds(self):
        """외부 명령, 방문 키와 이력 상한 초과를 거부한다."""
        for change in (dict(command=["bogus",0,0]),dict(visit="X"),dict(log=[[]]*301)):
            event=dict(rawPath="/retail/v1",headers=dict(origin="https://ryucho7.github.io"),
                       body=json.dumps({**initial(),**change}))
            self.assertEqual(handler(event,None)["statusCode"],400)


if __name__=="__main__":
    unittest.main()
