"""배포 ZIP에서 실제 장부 규격과 생산 차단, 입고 이후 소비를 검증한다."""
import sys,os,pathlib,unittest
sys.path.insert(0,str(pathlib.Path(os.getenv("DC_OUT","build"))/"plant.zip"))
from runner import calculate,handler


class Plant(unittest.TestCase):
    def setUp(self):
        self.p=dict(view="plant",job=None,supply=dict(mode=["normal"]*5,rows=[[0,1,1],[1,1,2]],receipts=[]))
        self.p["job"]=calculate(self.p)["job"]

    def test_release(self):
        for step in "start pause resume gap recover fault service resume inspect reject replace pass".split():
            self.p["job"]["events"].append(step)
            result=calculate(self.p)
            dock=calculate(dict(self.p,view="dock"))
            if step!="pass":
                self.assertIsNone(dock["receipt"])
            if step=="reject":
                self.assertGreater(result["quality"]["held"],0)
            if step=="gap":
                self.assertIsNone(result["risk"])
            if step=="fault":
                self.assertTrue(result["risk"]["stop"])
        self.assertEqual(dock["receipt"][3:5],self.p["job"]["loads"])
        for i,key in [(2,"wrong"),(2,"short"),(3,"broken"),(4,"recall")]:
            self.p["supply"]["mode"][i]=key
            self.assertIsNone(calculate(dict(self.p,view="dock"))["receipt"])
            self.p["supply"]["mode"][i]="normal"
        self.p["supply"]["receipts"].append(dock["receipt"])
        with self.assertRaises(ValueError):
            calculate(self.p)
        self.p["job"]=None
        self.assertEqual(calculate(self.p)["stocks"][0],882+dock["receipt"][3])

    def test_frozen(self):
        self.p["job"]["events"]="start fault backup inspect pass".split()
        before=calculate(self.p)
        self.p["supply"]["rows"].append([0,2,10])
        after=calculate(self.p)
        self.assertEqual(after["job"],before["job"])
        self.assertEqual(after["stocks"][0],before["stocks"][0]-180)
        self.assertEqual(calculate(dict(self.p,view="dock"))["receipt"][0],2)

    def test_denied(self):
        self.assertEqual(handler({},None)["statusCode"],403)
        for actions in [["pass"],["start","inspect","reject","pass"],["start","gap","inspect"]]:
            self.p["job"]["events"]=actions
            with self.assertRaises(ValueError):
                calculate(self.p)


if __name__=="__main__":
    unittest.main()
