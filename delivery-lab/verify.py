"""배포 파일 자체에서 다섯 모듈을 불러와 연결과 실패 전파를 검증한다."""
import json, os, sys, pathlib, unittest
sys.path.insert(0,str(pathlib.Path(os.getenv('DC_OUT','build'))/'delivery.zip'))
from runner import replay, handler


class Pipeline(unittest.TestCase):
    def setUp(self):
        self.data={"mode":["member","auto","normal","deadline","normal"],"shop":0,"home":2,
                   "rows":[[0,i+1,i*1000,3500,1,0,0,0,0,0] for i in range(3)]}

    def test_flow(self):
        for option in ("normal","reject","timeout","empty","bundle"):
            self.data["mode"][4]=option
            d=replay(self.data)["delivery"]
            if option=="bundle":
                self.assertGreater(d["saved"],0)
            if option=="empty":
                self.assertIsNone(d["winner"])
        self.data["mode"][0]="expired"
        self.assertIsNone(replay(self.data)["delivery"])

    def test_review(self):
        self.data["mode"][2]="large"
        r=replay(self.data)
        self.assertTrue(r["fraud"]["decisions"][-1]["reasons"])
        self.assertEqual(len(r["jobs"]),3)
        self.data["mode"][2]="duplicate"
        self.assertEqual(len(replay(self.data)["jobs"]),3)

    def test_reject(self):
        self.assertEqual(handler({},None)["statusCode"],403)
        for bad in ({"token":"test"},dict(self.data,rows=self.data["rows"]*10),dict(self.data,shop=True)):
            e={"headers":{"origin":"https://ryucho7.github.io"},"rawPath":"/delivery/v1","body":json.dumps(bad)}
            self.assertEqual(handler(e,None)["statusCode"],400)


if __name__=="__main__":
    unittest.main()
