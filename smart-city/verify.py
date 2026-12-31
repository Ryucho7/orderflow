"""실제 ZIP에서 장부 격리와 주차·충전·검표·이동 경계를 확인한다."""
import os,sys,pathlib,unittest
sys.path.insert(0,str(pathlib.Path(os.getenv("DC_OUT","build"))/"city.zip"))
from runner import calculate,handler


def run(actions):
    return calculate(dict(events=[[k,1] for k in actions.split()],rows=[[0,1,3500,1]],energy=250))


class TestCity(unittest.TestCase):
    def test_parking(self):
        self.assertEqual(run("fill park")["last"],"만차")
        self.assertEqual(run("park connect drop tick stop leave")["last"],"충전 종료 필요")
        r=run("park connect drop tick recover recover stop tick tick leave leave")
        self.assertEqual(r["charge"]["confirmed"],1800)
        self.assertEqual(r["charge"]["combinedWon"],628)
        self.assertEqual(r["parking"]["last"]["won"],500)
        self.assertEqual(r["last"],"추가 정산 없음")

    def test_venue(self):
        r=run("wait scan scan exit spread extra")
        self.assertEqual(r["access"],dict(admitted=1,waiting=0,duplicate=1))
        self.assertEqual(sum(map(sum,r["crowd"]["grid"])),181)
        self.assertEqual(r["transit"]["overflow"],0)
        self.assertGreater(run("jam")["transit"]["headway"],run("detour")["transit"]["headway"])

    def test_malformed(self):
        self.assertEqual(handler({},None)["statusCode"],403)
        for bad in [[["scan",True]],[["spread",0]],[["bad",4]]]:
            with self.assertRaises(ValueError):
                calculate(dict(rows=[],energy=0,events=bad))
        with self.assertRaises(ValueError):
            calculate(dict(rows=[[0,1,3500,1],[0,1,4200,1]],events=[],energy=0))


if __name__=="__main__":
    unittest.main()
