"""배포 ZIP에서 실제 코드와 모델 자료를 함께 읽고 공개 처리 경계를 확인한다."""
import os, sys, pathlib, unittest
from datetime import date
sys.path.insert(0,str(pathlib.Path(os.getenv("DC_OUT","build"))/"industry.zip"))
from runner import replay, handler


class Pipeline(unittest.TestCase):
    def setUp(self):
        self.data=dict(rows=[[0,101,1],[1,201,2]],mode=["normal"]*5,receipts=[])

    def test_arrive(self):
        before=replay(self.data)
        self.data["receipts"].append(before["receipt"])
        after=replay(self.data)
        self.assertEqual(after["shops"][0]["left"],882+before["receipt"][3])
        self.assertIsNone(after["receipt"])
        self.data["rows"].append([0,102,2])
        self.assertEqual(replay(self.data)["shops"][0]["left"],after["shops"][0]["left"]-36)

    def test_hold(self):
        for i,key in [(1,"unknown"),(1,"delayed"),(2,"wrong"),(2,"short"),(3,"broken"),(4,"recall")]:
            data=dict(self.data,mode=["normal"]*5)
            data["mode"][i]=key
            self.assertIsNone(replay(data)["receipt"])
        self.data["mode"][2]="double"
        self.assertEqual(replay(self.data,date(2026,12,31))["date"],"2027-01-01")

    def test_large_receipt(self):
        """여러 회차로 나간 면 30kg 초과분도 입고 내역으로 다시 읽는다."""
        data=dict(self.data,rows=[[1,n,10] for n in range(1,30)])
        before=replay(data,date(2026,12,28))
        self.assertGreater(before["receipt"][4],30000)
        data["receipts"]=[before["receipt"]]
        self.assertIsNone(replay(data,date(2026,12,28))["receipt"])

    def test_input(self):
        self.assertEqual(handler({},None)["statusCode"],403)
        for bad in [dict(self.data,rows=[[0,1,1],[0,1,2]]),dict(self.data,token=1),dict(self.data,rows=[[True,1,1]])]:
            with self.assertRaises(ValueError):
                replay(bad)


if __name__=="__main__":
    unittest.main()
