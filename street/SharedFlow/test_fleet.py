"""공동 예산·동시 기동·거래 재전송 금지와 점검 경계를 AWS 쓰기 없이 검증한다."""
from unittest import TestCase
from unittest.mock import patch,Mock
from datetime import datetime
import json
from ledger import KST,Refused
import meter
with patch('boto3.client'):
    import fleet

NOW=int(datetime(2026,12,31,23,55,tzinfo=KST).timestamp()*1000)


class FleetCase(TestCase):
    def setUp(self):
        self.records={meter.KEY:dict(enabled=True,months={})}
        self.ec=Mock()
        for p in [patch.object(fleet,'ec',self.ec),patch.object(fleet,'HOSTS',{'order':'one'}),
                  patch.object(fleet,'eligible'),patch.object(fleet,'read',lambda k:self.records.get(k,{})),
                  patch.object(fleet,'save',self.save),patch.object(fleet,'notice')]:
            p.start()
            self.addCleanup(p.stop)

    def save(self,k,old,new):
        if self.records.get(k,{})!=old:
            return False
        self.records[k]=new
        return True

    def test_midnight(self):
        # 한국시간 월말 예약이 다음 달 첫 기동 뒤에도 남아야 한다.
        record=meter.plan(self.records[meter.KEY],'order',NOW,33)
        self.assertEqual(record['months'],{'2026-12':{'order':33},'2027-01':{'order':33}})
        result=meter.plan(record,'six',NOW+600000,33)
        self.assertEqual(result['months'],{'2027-01':{'order':33,'six':33}})

    def test_limits(self):
        # 다음 달 예산 초과나 실제 청구 경고 차단 중에는 이번 달도 예약하지 않는다.
        for budget in [dict(enabled=True,months={'2027-01':{'stream':4600}}),
                       dict(enabled=True,months={},block=True),{}]:
            with self.assertRaises(Refused):
                meter.plan(budget,'order',NOW,33)

    def test_atomic(self):
        # 사용권과 예산 변경이 한 트랜잭션에 들어가야 한다.
        db=Mock()
        db.get_item.return_value={}
        with patch.object(meter,'read',return_value=self.records[meter.KEY]):
            meter.commit(db,'t','ticket',NOW,33,{'lease':1})
        rows=db.transact_write_items.call_args.kwargs['TransactItems']
        self.assertEqual(len(rows),2)
        self.assertEqual(rows[1],{'Put':{'lease':1}})
        self.assertIn('ConditionExpression',rows[0]['Put'])

    def test_no_replay(self):
        # 조회와 만료된 참여 갱신은 절대로 서버를 시작하지 않는다.
        fleet.view('order','stopped',NOW)
        with self.assertRaises(Refused):
            fleet.request('order','pulse',NOW,'stopped')
        self.ec.start_instances.assert_not_called()

    def test_permission(self):
        # 공개 HTTP 요청은 내부 스케줄러나 관리자 명령으로 승격할 수 없다.
        for data in [dict(job='tick'),dict(app='six',op='admin'),dict(app='order',op='wake',minutes=90),
                     dict(app='stream',op='wake')]:
            event=dict(requestContext={},routeKey='POST /fleet/v1',job='admin',body=json.dumps(data),
                       headers={'origin':fleet.ORIGIN,'content-type':'application/json'})
            self.assertEqual(fleet.handler(event,None)['statusCode'],400)
        self.ec.start_instances.assert_not_called()

    def test_repair_and_stop(self):
        # 장애 복구는 한 번으로 제한하고 기한이 지나면 해당 서버만 중지한다.
        self.records['fleet:order']=dict(start=NOW-100000,until=NOW+300000)
        for step in [0,10000]:
            fleet.inspect('order','stopped',NOW+step)
        self.ec.start_instances.assert_called_once_with(InstanceIds=['one'])
        fleet.inspect('order','running',NOW+310000)
        self.ec.stop_instances.assert_called_once_with(InstanceIds=['one'])

    def test_lease(self):
        # 두 번째 방문자는 이미 승인된 사용권만 갱신한다.
        lease=dict(start=NOW-10000,until=NOW+60000,hard=NOW+120000,updated=NOW-30000)
        self.records['fleet:order']=lease
        fleet.request('order','wake',NOW,'running')
        self.assertEqual(self.records['fleet:order']['until'],lease['hard'])
        self.ec.start_instances.assert_not_called()

    def test_late_tick(self):
        # 지연된 예약 재전송으로 나중의 세션을 끊지 않는다.
        with self.assertRaises(Refused):
            fleet.sweep(dict(due='2026-12-31T14:52:00Z'),NOW)
