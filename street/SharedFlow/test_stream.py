"""공동 주문, 월간 예산, 정지 경로를 실제 서버 기동 없이 검증한다."""
import json
import os
import unittest
from datetime import datetime
from unittest.mock import Mock,patch
from botocore.exceptions import ClientError
import ledger
import stream

with patch.dict(os.environ,TABLE='fake',NOTIFY='https://example.invalid'),patch('boto3.client'):
    import edge


def at(stamp):
    return int(datetime.fromisoformat(stamp).replace(tzinfo=ledger.KST).timestamp()*1000)


T=at('2026-12-31T23:50:00')


class Budget(unittest.TestCase):
    def test_month(self):
        """월 한도를 채우면 다음 시작을 거절한다. 월말 자정을 넘기는 실행도 양쪽에 선점한다."""
        old=dict(months={'2026-12':2368})
        lease=stream.reserve(old,T)
        self.assertEqual(lease['months'],{'2026-12':2400,'2027-01':32})
        self.assertEqual(stream.cost(2400),14395)
        self.assertLessEqual(stream.cost(2400),15000)
        with self.assertRaises(ledger.Refused):
            stream.reserve(dict(months={'2026-12':2400}),T)
        with self.assertRaises(ledger.Refused):
            stream.reserve(dict(months={'2027-01':2400}),T)
        self.assertEqual(stream.elapsed(lease,T+13*60000),180000)

    def test_day(self):
        """한국 자정 이후에만 하루 한도가 복구된다."""
        old=dict(day=ledger.day(T),uses=4,months={'2026-12':128})
        with self.assertRaises(ledger.Refused):
            stream.reserve(old,T)
        self.assertEqual(stream.reserve(old,T+600000)['uses'],1)

    @patch.object(stream,'SERVER','dedicated')
    @patch.object(stream,'QUEUE','queue')
    def test_race(self):
        """다른 창이 먼저 선점하면 시작 API는 호출하지 않는다."""
        ec=Mock()
        db=Mock()
        db.put_item.side_effect=ClientError({'Error':{'Code':'ConditionalCheckFailedException'}},'PutItem')
        with patch.object(stream,'item',return_value={}),patch.object(stream,'credit',return_value=True), \
             patch.object(stream,'instance',return_value='stopped'),patch.object(stream,'watch'),patch('boto3.client',return_value=ec):
            with self.assertRaises(ledger.Refused):
                stream.request(db,'test',T,'boot')
            ec.start_instances.assert_not_called()

    @patch.object(stream,'SERVER','dedicated')
    @patch.object(stream,'QUEUE','queue')
    def test_credit(self):
        """잔액 부족 때는 EC2에 접근하지 않으며 공개 응답에 금액을 추가하지 않는다."""
        with patch.object(stream,'item',return_value={}),patch.object(stream,'credit',return_value=False), \
             patch('boto3.client') as factory:
            db=Mock()
            with self.assertRaises(ledger.Refused):
                stream.request(db,'test',T,'boot')
            self.assertEqual(json.loads(db.put_item.call_args.kwargs['Item']['doc']['S'])['credit'],'low')
            factory.assert_not_called()

    @patch.object(stream,'SERVER','dedicated')
    @patch.object(stream,'QUEUE','queue')
    def test_pulse(self):
        """자동 참여 연장은 최대 30분이다. 조회와 장애 실습은 현재 기한을 연장하지 않는다."""
        lease=stream.reserve({},T)
        lease.update(until=T+1700000)
        now=T+1500000
        def item(db,table,key):
            return dict(lease) if key==stream.LEASE else {'at':now,'host':now,'flink':'RUNNING'}
        with patch.object(stream,'item',side_effect=item):
            db=Mock()
            stream.status(db,'test',now)
            db.put_item.assert_not_called()
            stream.request(db,'test',now,'drill')
            drill=json.loads(db.put_item.call_args.kwargs['Item']['doc']['S'])
            self.assertEqual(drill['until'],lease['until'])
            lease.update(drill)
            with self.assertRaises(ledger.Refused):
                stream.request(db,'test',now+500,'drill')
            stream.request(db,'test',now,'pulse')
            updated=json.loads(db.put_item.call_args.kwargs['Item']['doc']['S'])
            self.assertEqual(updated['until'],T+1800000)
            self.assertEqual(updated['months'],lease['months'])

    @patch.object(stream,'SERVER','dedicated')
    def test_guard(self):
        """과거 메시지는 현재 임대를 존중하고 정지 관측 전에는 정지 완료를 표시하지 않는다."""
        lease=stream.reserve({},T)
        ec=Mock()
        with patch('time.time',return_value=T/1000),patch.object(stream,'item',return_value=lease), \
             patch.object(stream,'watch') as watch,patch.object(stream,'instance',return_value='running'), \
             patch('boto3.client',return_value=ec):
            stream.guard(None,'test')
            watch.assert_called_once()
            ec.stop_instances.assert_not_called()
            lease['until']=T
            self.assertEqual(stream.status(None,'test',T)['state'],'stopping')
            stream.guard(None,'test')
            ec.stop_instances.assert_called_once_with(InstanceIds=['dedicated'])


class Packet(unittest.TestCase):
    @patch.dict(os.environ,STREAM_SERVER='dedicated')
    def test_batch(self):
        """한 번의 트랜잭션에 원장·영수증·발행 대기를 함께 넣고 재시도는 저장하지 않는다."""
        rows={}
        db=Mock()
        db.get_item.side_effect=lambda **kw:dict(Item=rows.get(kw['Key']['id']['S']))
        def commit(**kw):
            for tx in kw['TransactItems']:
                row=tx['Put']['Item']
                rows[row['id']['S']]=row
        db.transact_write_items.side_effect=commit
        data=dict(key='1'*64,command=dict(type='order',shop=0,delivery=True,items=[2,0,0,0,0,0],token='2'*32,at=T))
        with patch.object(edge,'DB',db),patch.object(edge,'broadcast'),patch('time.time_ns',return_value=T*1000000):
            edge.board('join',data,'cid')
            result=edge.board('act',data,None)
            self.assertEqual(len(db.transact_write_items.call_args.kwargs['TransactItems']),3)
            self.assertEqual(edge.board('act',data,None),dict(result,replay=True))
            self.assertEqual(db.transact_write_items.call_count,2)
            with self.assertRaises(ledger.Refused):
                edge.board('stream',dict(data,action='boot'),None)
            with patch('time.time_ns',return_value=(T+70000)*1000000):
                edge.board('state',data,None)
        events=[event for i in [1,2] for event in json.loads(rows['flow:batch:'+str(i)]['doc']['S'])]
        self.assertEqual([e['stage'] for e in events],['placed','accepted','cooking','dispatch','road','done'])
        self.assertEqual(len({e['id'] for e in events}),6)
        self.assertEqual(events[-1]['amount'],7000)
        self.assertEqual(set(events[0]),{'id','no','stage','at','amount','shop','items'})

    def test_pruned(self):
        """화면 이력이 먼저 정리된 주문도 마지막 전달 이벤트를 잃지 않는다."""
        w=ledger.fresh(T)
        last=dict(no=1,shop=1,history=[[T,'done','a']],items=[1]*6,sum=10)
        batch=stream.packet(w,{},[last])
        self.assertEqual(json.loads(batch['doc']['S'])[0]['id'],'1-done')
        self.assertIsNone(stream.packet(w,{1:1},[last]))


if __name__=='__main__':
    unittest.main()
