"""통신 장애·재고 경합·영업일 변경을 외부 호출 없이 재현한다."""
import json
import os
import unittest
from datetime import datetime
from unittest.mock import patch, Mock

import ledger
import power

# 로컬 시험은 계정이나 실제 DynamoDB에 연결하지 않는다.
with patch.dict(os.environ, TABLE='mock', NOTIFY='https://example.invalid'), patch('boto3.client'):
    import edge

T = int(datetime(2026,12,31,23,59,45,tzinfo=ledger.KST).timestamp()*1000)
ORDER = dict(type='order', shop=0, items=[1,0,0,0,0,0], delivery=True)


class Counter(unittest.TestCase):
    def setUp(self):
        self.w = ledger.fresh(T)
        ledger.advance(self.w,T)
        for actor in ['a','b','c']:
            ledger.join(self.w,actor,'socket-'+actor,T)

    def act(self,actor,command,delta=0):
        return ledger.act(self.w,actor,command,T+delta)

    def test_midnight(self):
        """자정을 넘겨 자동 전달되면 다음 날에 한 번만 정산한다."""
        self.act('a',ORDER)
        ledger.advance(self.w,T+120000)
        ledger.advance(self.w,T+150000)
        self.assertEqual(self.w['days']['2026-12-31'][0]['gross'],0)
        self.assertEqual(self.w['days']['2027-01-01'][0],dict(gross=3500,fee=105,count=1))
        self.assertEqual(self.w['counts']['completed'],1)
        self.assertEqual(self.w['counts']['auto'],5)
        self.assertEqual(self.w['people'],{})

    def test_conflict(self):
        """늦게 온 동시 접수, 타인의 취소와 배달 완료를 차단한다."""
        n=self.act('a',ORDER)['no']
        cmd=dict(type='next',shop=0,no=n,stage='placed')
        with self.assertRaises(ledger.Refused):
            self.act('b',dict(cmd,type='cancel'))
        with self.assertRaises(ledger.Refused):
            self.act('b',cmd)
        a,b,c=self.w['people'].values()
        b['role']=c['role']='cashier'
        self.act('b',cmd)
        with self.assertRaises(ledger.Refused):
            self.act('c',cmd)
        b['role']='kitchen'
        self.act('b',dict(cmd,stage='accepted'))
        self.act('b',dict(cmd,stage='cooking'))
        b['role']=c['role']='rider'
        self.act('b',dict(cmd,stage='dispatch'))
        with self.assertRaises(ledger.Refused):
            self.act('c',dict(cmd,stage='road'))
        self.act('b',dict(cmd,stage='road'))
        self.assertEqual(self.w['days'][ledger.day(T)][0]['gross'],3500)
        snapshot=ledger.visible(self.w,'b',T)
        self.assertTrue(snapshot['orders'][0]['assigned'])
        for k in ['cid','driver','owner','seen','away']:
            self.assertNotIn('"'+k+'"',json.dumps(snapshot))

    def test_reconnect(self):
        """같은 키의 재접속은 역할을 복원하되 예전 연결 식별자는 폐기한다."""
        self.act('a',dict(type='move',role='hq',shop=1,pos=2))
        ledger.leave(self.w,'a',T)
        self.assertEqual(len(ledger.visible(self.w,'a',T)['people']),2)
        p=ledger.join(self.w,'a','new',T+1000)
        self.assertEqual((p['n'],p['role'],p['shop'],p['pos'],p['cid']),(1,'hq',1,2,'new'))

    def test_supply(self):
        """마지막 재고 경합과 입고 재시도는 수량을 음수나 두 배로 만들지 않는다."""
        self.w['stock'][0][0]=1
        self.act('a',ORDER)
        with self.assertRaises(ledger.Refused):
            self.act('b',ORDER)
        self.w['people']['b']['role']='hq'
        cmd=dict(type='receive',slot=0,shop=0,due=T+120000)
        with self.assertRaises(ledger.Refused):
            self.act('b',dict(cmd,due=T))
        self.act('b',cmd)
        with self.assertRaises(ledger.Refused):
            self.act('b',cmd)
        ledger.advance(self.w,T+130000)
        self.assertEqual(self.w['stock'][0][0],24)

    def test_cancel(self):
        """접수 전 본인 취소 시 재고를 복구하고 불필요한 자동 입고를 철회한다."""
        self.w['stock'][0][0]=6
        n=self.act('a',ORDER)['no']
        self.assertEqual(self.w['supply'][0][0],T+120000)
        self.act('a',dict(type='cancel',shop=0,no=n,stage='placed'))
        ledger.advance(self.w,T+130000)
        self.assertEqual(self.w['stock'][0][0],6)
        self.assertEqual(self.w['counts']['completed'],0)

    def test_input(self):
        """잘못된 단위와 불리언을 거절하고 합계는 서버 메뉴 가격으로만 결정한다."""
        for q in [0,-1,7,True,1.1,'3']:
            with self.assertRaises(ledger.Refused):
                self.act('a',dict(ORDER,items=[q,0,0,0,0,0]))
        self.act('a',dict(ORDER,sum=10))
        self.assertEqual(self.w['orders'][0]['sum'],3500)

    def test_wait(self):
        """대기열 선두만 호출 가능하며 5분 후에는 자동 만료된다."""
        for p in self.w['people'].values():
            p['shop']=1
        for person in ['a','b']:
            self.act(person,dict(type='wait',shop=1))
        self.w['people']['c']['role']='cashier'
        with self.assertRaises(ledger.Refused):
            self.act('c',dict(type='call',shop=1,no=2))
        self.act('c',dict(type='call',shop=1,no=1))
        self.assertEqual(self.w['line'][0]['owner'],'b')
        ledger.advance(self.w,T+300000)
        self.assertFalse(self.w['line'])


class Transactions(unittest.TestCase):
    def test_receipt(self):
        """이미 반영한 명령의 응답 유실 후 재시도해도 거래와 영수증이 하나만 기록된다."""
        rows={}
        def save(**kw):
            for tx in kw['TransactItems']:
                row=tx['Put']['Item']
                rows[row['id']['S']]=row
        db=Mock()
        db.get_item.side_effect=lambda **kw:dict(Item=rows.get(kw['Key']['id']['S']))
        db.transact_write_items.side_effect=save
        data=dict(key='1'*64,command=dict(ORDER,token='2'*32,at=T))
        with patch.object(edge,'DB',db),patch.object(edge,'broadcast'),patch('time.time_ns',return_value=T*1000000):
            edge.board('join',data,'socket')
            r=edge.board('act',data,None)
            replay=edge.board('act',data,None)
            self.assertEqual(replay,dict(r,replay=True))
            data['command']['delivery']=False
            with self.assertRaises(ledger.Refused):
                edge.board('act',data,None)
            self.assertEqual(db.transact_write_items.call_count,2)
            self.assertEqual(len(rows),2)
            self.assertEqual(edge.board('state',data,None)['stock'][0][0],23)

    def test_boundary(self):
        """허용하지 않은 출처의 주문과 외부 정지 요청은 원장에 접근할 수 없다."""
        event=dict(requestContext={'routeKey':'POST /square/v1'},headers={'content-type':'application/json'},
                   body=json.dumps(dict(op='act',key='a'*64)))
        with patch.object(edge,'board') as board:
            self.assertEqual(edge.handler(event,None)['statusCode'],403)
            event['headers']['origin']=edge.ORIGIN
            event['body']='{"op":"stop"}'
            self.assertEqual(edge.handler(event,None)['statusCode'],400)
            board.assert_not_called()


@patch.object(power,'ID','dedicated')
@patch.object(power,'QUEUE','test')
class Lease(unittest.TestCase):
    def test_budget(self):
        """한국 날짜별 네 번 한도와 자동 재기동 금지를 확인한다."""
        with patch.object(power,'item',return_value=dict(day=ledger.day(T),uses=4,until=T-100000)),patch('boto3.client') as factory:
            for op in ['analyze','keep']:
                with self.assertRaises(ledger.Refused):
                    power.request(None,'table',{},T,op)
            factory.assert_not_called()

    def test_monitor(self):
        """조회로는 만료 시각이 변하지 않고, 참여하더라도 절대 종료선을 넘지 않는다."""
        w=ledger.fresh(T)
        w['rev']=2
        start=T-1700000
        old=dict(start=start,until=T+5000,hard=start+power.HARD,day=ledger.day(T),updated=T-30000,
                 data=dict(rev=1),uses=1)
        db=Mock()
        with patch.object(power,'item',side_effect=lambda db,table,key:dict(old) if key=='lease' else {}):
            power.status(db,'table',T,w)
            value=json.loads(db.put_item.call_args.kwargs['Item']['doc']['S'])
            self.assertEqual(value['until'],old['until'])
            self.assertEqual(value['data']['rev'],2)
            power.request(db,'table',w,T,'keep')
            lease=json.loads(db.put_item.call_args.kwargs['Item']['doc']['S'])
            self.assertEqual(lease['until'],start+power.HARD)
            self.assertEqual(lease['uses'],1)

    def test_guard(self):
        """지연 메시지가 일찍 도착하면 연기하고 만료 후에는 전용 서버만 정지한다."""
        ec=Mock()
        ec.describe_instances.return_value={'Reservations':[{'Instances':[{'State':{'Name':'running'}}]}]}
        with patch('boto3.client',return_value=ec),patch('time.time',return_value=T/1000),patch.object(power,'watch') as wait:
            with patch.object(power,'item',return_value={'until':T+40000}):
                power.guard(None,'table')
                wait.assert_called_once_with(41)
                ec.stop_instances.assert_not_called()
            with patch.object(power,'item',return_value={'until':T}):
                power.guard(None,'table')
                ec.stop_instances.assert_called_once_with(InstanceIds=['dedicated'])


if __name__=='__main__':
    unittest.main()
