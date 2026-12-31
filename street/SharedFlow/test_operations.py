"""공동 매장 실습의 격리·중복 방지·원본 재조회·마감 규칙 회귀 검증."""
import asyncio
from unittest import TestCase
from unittest.mock import Mock,patch
from ledger import Refused
import operations as lab

NOW=1798706760809


class OperationsTest(TestCase):
    def test_unknown_never_resubmits(self):
        # 미확정 거래는 재승인하거나 취소하지 않고 원 PG 조회만 가능하다.
        b=lab.fixtures(NOW)
        self.assertEqual(lab.report(b)['rows'][1]['pg'],[])
        for action in ('void','hold','close'):
            with self.assertRaises(Refused):
                lab.reconcile(b,102,action,NOW)
        lab.reconcile(b,102,'lookup',NOW)
        self.assertEqual(lab.report(b)['rows'][1]['paid'],6000)

    def test_one_refund(self):
        b=lab.fixtures(NOW)
        lab.reconcile(b,103,'void',NOW)
        with self.assertRaises(Refused):
            lab.reconcile(b,103,'void',NOW)
        self.assertEqual(lab.report(b)['rows'][2]['paid'],3500)
        self.assertEqual(b['rows'][2]['pg'][-1]['origin'],'P103-1')

    def test_close(self):
        b=lab.fixtures(NOW)
        for no,action in [(102,'lookup'),(103,'void'),(104,'hold'),(105,'hold'),(0,'close')]:
            lab.reconcile(b,no,action,NOW)
        report=lab.report(b)
        self.assertEqual((report['gross'],report['net'],report['held']),(14000,13580,13000))
        self.assertTrue(report['closed'])
        with self.assertRaises(Refused):
            lab.reconcile(b,0,'close',NOW)

    def test_synthetic(self):
        for mode in ['ack','duplicate','stock','slow']:
            r=lab.incident(mode)
            self.assertEqual((r['count'],r['gross']),(1,4500))

    def test_matching_benchmark(self):
        # 인덱스 유무에 관계없이 두 처리의 주문 합계와 성공 건수가 일치한다.
        for size in (10,50,100):
            a,b=(asyncio.run(lab.batch(size,x)) for x in (True,False))
            self.assertEqual(a['gross'],b['gross'])
            self.assertEqual(a['errors']+b['errors'],0)
            self.assertLessEqual(a['p95'],a['p99'])

    def test_invalid_input(self):
        db=Mock()
        person=dict(seen=NOW,role='guest')
        board=dict(people={'a':person})
        with patch.object(lab.meter,'read',return_value={}):
            for role,size in [('guest',10),('dev',-1),('dev',101),('dev',True)]:
                person['role']=role
                with self.assertRaises(Refused):
                    lab.handle(db,'t',board,'a',dict(task='bench',size=size,rev=0),NOW)
            for seat in ['Z9','A1;','A0','A1/']:
                with self.assertRaises(Refused):
                    lab.journey(db,'t',NOW,dict(mode='pay',seat=seat,cups=1))
        db.put_item.assert_not_called()

    def test_budget(self):
        # 예산 소진·집계 만료·실행 횟수 초과 시 부하 시험 시작을 거부한다.
        budget=dict(enabled=True,months={},billAt=NOW)
        for state,previous in [(dict(budget,block=True),{}),(dict(budget,billAt=0),{}),
                               (budget,dict(count=2,minute=NOW//60000))]:
            with patch.object(lab.meter,'read',side_effect=[state,previous]):
                with self.assertRaises(Refused):
                    lab.quota(Mock(),'t',NOW,'bench')

    def test_owner_and_copy(self):
        # 원주문은 금액과 번호만 옮기고 취소·조회가 원주문을 수정하지 않는다.
        order=dict(no=112,sum=5000,owner='secret',stage='done')
        book=lab.fixtures(NOW,order)
        self.assertNotIn('secret',str(book))
        lab.reconcile(book,100112,'lookup',NOW)
        self.assertEqual(order['stage'],'done')
        self.assertEqual(lab.report(book)['rows'][-1]['paid'],5000)
