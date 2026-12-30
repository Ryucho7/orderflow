"""공개 API의 허용 범위와 합성 자료 투영, 실패 시 상태를 검증한다."""
import unittest
from unittest.mock import patch
import json
import edge
import public_demo


class PublicDemoTest(unittest.TestCase):
    def event(self,path="order",method="GET",**kwargs):
        return dict(headers={"origin":edge.ORIGIN,"x-visit":"a"*64,"content-type":"application/json"},
                    rawPath="/demo/v1/"+path,requestContext={"http":{"method":method}},**kwargs)

    def test_allow_list(self):
        # 관리, 파일 다운로드 및 일반 주문 경로는 공개 계약에 없다.
        for path in ("issues.xlsx","api/v1/orders","login","actuator","summary/"):
            self.assertEqual(edge.handler(self.event(path),None)["statusCode"],400)
        e=self.event()
        e["headers"].pop("origin")
        self.assertEqual(edge.handler(e,None)["statusCode"],403)
        for body in ['{}','{"cups":2,"cups":3}','{"cups":1,"price":0}',"null"]:
            self.assertEqual(edge.handler(self.event(method="POST",body=body),None)["statusCode"],400)

    def test_limit_fields(self):
        # 내부 데이터 모델에 새 필드가 생겨도 공개 응답에 자동으로 포함하지 않는다.
        row=dict(store_id=1,business_day="2026-01-02",order_id=42,expected=7000,actual=None,
                 reason="NO_PAYMENT",internal="private")
        self.assertEqual(edge.project("/issues",[row]),[[2,1,42,7000,None,0]])
        with self.assertRaises(ValueError):
            edge.project("/issues",[row]*21)

    def test_timeout_is_not_retried(self):
        # 전달 여부가 확인되지 않으면 오류를 반환하고 두 번째 POST를 만들지 않는다.
        req=self.event(method="POST",body=json.dumps(dict(cups=2,id="12345678-1234-4000-8888-123456789012")))
        with patch.dict("os.environ",HOST="localhost"),patch("edge.http.client.HTTPConnection") as client:
            client.return_value.getresponse.side_effect=TimeoutError
            self.assertEqual(edge.handler(req,None)["statusCode"],503)
            client.return_value.request.assert_called_once()

    def test_private_route(self):
        # AWS 경로별 한도와 전용 보안 그룹을 검사한다.
        vm=dict(InstanceId="vm",VpcId="vpc",PrivateIpAddress="10.0.0.1",SubnetId="subnet",
                SecurityGroups=[{"GroupId":"group"}])
        resources=public_demo.template(vm)["Resources"]
        self.assertNotIn("CidrIp",resources["RelayIngress"]["Properties"])
        self.assertEqual(resources["Live"]["Properties"]["RouteSettings"][public_demo.ROUTES[0]]["ThrottlingRateLimit"],1)
        self.assertEqual(len(public_demo.ROUTES),7)
        self.assertNotIn("GET /demo/v1/feed", public_demo.ROUTES)
        self.assertEqual(len(resources["Live"]["Properties"]["RouteSettings"]),3)
        # 장애와 정상 복귀 모두 같은 주제로 보내되 구독자 주소는 템플릿에 남기지 않는다.
        alarms={k:v["Properties"] for k,v in resources.items() if v["Type"]=="AWS::CloudWatch::Alarm"}
        self.assertEqual(set(alarms),{"ServerErrors","ClientBurst","LambdaErrors","HostHealth"})
        for alarm in alarms.values():
            self.assertEqual(alarm["AlarmActions"],[{"Ref":"Alerts"}])
            self.assertEqual(alarm["OKActions"],alarm["AlarmActions"])
        self.assertNotIn("Subscription",resources["Alerts"]["Properties"])
        rule=resources["AlertsPolicy"]["Properties"]["PolicyDocument"]["Statement"][0]
        self.assertEqual(rule["Principal"],{"Service":"cloudwatch.amazonaws.com"})
        self.assertEqual(rule["Condition"]["StringEquals"]["aws:SourceAccount"],{"Ref":"AWS::AccountId"})
        self.assertCountEqual(rule["Condition"]["ArnEquals"]["aws:SourceArn"],
                              [{"Fn::GetAtt":[key,"Arn"]} for key in alarms])


    def test_cafe(self):
        # 외부에서 다른 방문자를 지정하거나 마감 금액을 조작하지 못하게 한다.
        uid="12345678-1234-4000-8888-123456789012"
        for path in ("statement","refund"):
            for payload in (dict(id=uid,amount=0),dict(id=uid,cups=1,owner="x"),dict(id=uid,refunded=-1)):
                self.assertEqual(edge.handler(self.event(path,"POST",body=json.dumps(payload)),None)["statusCode"],400)
        self.assertEqual(edge.handler(self.event("feed"),None)["statusCode"],400)
        self.assertEqual(edge.project("/statement",dict(entries=[],periods=[],owner="private")),
                         dict(entries=[],periods=[]))
        with self.assertRaises(ValueError):
            edge.project("/statement",dict(entries=[{}]*21,periods=[]))


if __name__=="__main__":
    unittest.main()
