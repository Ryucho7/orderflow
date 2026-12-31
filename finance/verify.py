"""배포 파일에서 동일 주문, 송금 불명, 사후 환불과 대사 오류를 재현한다."""
import os,sys,pathlib,unittest,json
sys.path.insert(0,str(pathlib.Path(os.getenv("DC_OUT","build"))/"finance.zip"))
from runner import calculate,handler


def sample(**extra):
    return dict(dict(events=[],orders=[],city=0,power=0,lots=[],tickets=[],action=None),**extra)


class Verification(unittest.TestCase):
    def test_bill(self):
        """중복 수신, 동시 주문, 미정산 및 사후 환불의 원 단위 보존을 검사한다."""
        data=sample(orders=[[0,101,3500]]*2,action=["settle",0,0])
        result=calculate(data)
        self.assertEqual(result["balance"]["wallet"],46500)
        self.assertEqual(result["wallet"]["points"],35)
        self.assertEqual(result["settlement"]["runs"],0)
        data["events"]=result["events"]
        paid=calculate(data)
        self.assertEqual(paid["balance"]["fee"],70)
        self.assertEqual(paid["settlement"]["paid"],3430)
        data.update(events=paid["events"]+[["refund",1,0]]*2,action=None)
        final=calculate(data)
        self.assertEqual(final["balance"]["wallet"],50000)
        self.assertEqual(final["wallet"]["points"],0)
        self.assertEqual(final["settlement"]["adjustments"],1)
        self.assertEqual(final["balance"]["merchant"],2000000)
        self.assertEqual(final["audit"]["difference"],0)

    def test_flow(self):
        """미확정 응답의 재조회와 실패 보상, 예약 지급과 심사를 구분한다."""
        events=[["lost",0,10000],["confirm",1,0],["confirm",1,0],["fail",0,20000],
                ["delay",0,5000],["advance",0,0],["send",0,120000]]
        result=calculate(sample(events=events))
        self.assertEqual(result["balance"]["friend"],15000)
        self.assertEqual(result["tx"][-1]["state"],"심사 보류")
        result=calculate(sample(events=events+[["approve",7,0]]*2))
        self.assertEqual(result["balance"]["friend"],135000)
        self.assertEqual(result["balance"]["bank"],165000)

    def test_integrations(self):
        """예매의 명시적 취소와 도시·입고·공장 비용을 재조회해도 중복되지 않는다."""
        data=sample(tickets=[[23,1,60000]],power=966,city=540,lots=[[100,250]])
        result=calculate(data)
        self.assertEqual(result["wallet"]["waiting"],1)
        data.update(events=result["events"]+[["load",0,20000],["retry",2,0],["settle",0,0]])
        data["tickets"]=[[23,0,60000]]
        data["power"]=900
        result=calculate(data)
        self.assertEqual(result["balance"]["wallet"],69460)
        self.assertEqual(result["balance"]["supplier"],800)
        self.assertEqual(result["balance"]["energy"],900)
        data.update(events=result["events"])
        self.assertEqual(calculate(data),result)

    def test_gate(self):
        """QR 중복과 대사 차이로 인한 지급 중단을 확인한다."""
        result=calculate(sample(events=[["qr",0,3500],["redeem",1,0],["redeem",1,0],
                                         ["drift",0,0],["settle",0,0]]))
        self.assertEqual(result["balance"]["holding"],3500)
        self.assertEqual(result["settlement"]["difference"],100)
        self.assertEqual(result["settlement"]["runs"],0)

    def test_contract(self):
        """거짓 정수와 알 수 없는 필드, 제어할 수 없는 외부 명령은 거부한다."""
        self.assertEqual(handler({},None)["statusCode"],403)
        for change in (dict(action=["deposit",0,True]),dict(action=["city",0,3500]),
                       dict(action=["refund",90,0]),dict(extra="X"),dict(orders=[[0,1,100],[0,1,101]])):
            request=dict(headers=dict(origin="https://ryucho7.github.io"),rawPath="/finance/v1",
                         body=json.dumps(sample(**change)))
            self.assertEqual(handler(request,None)["statusCode"],400)


if __name__=="__main__":
    unittest.main()
