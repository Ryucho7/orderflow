"""June Pay 원장·멱등성·권한 회귀. 외부 지갑이나 실제 AWS 자원을 호출하지 않는다."""
import json
import secrets
import time
import unittest
from unittest.mock import patch
from botocore.exceptions import ClientError
import payflow as pay


class MemoryTable:
    """DynamoDB 조건식과 다중 항목 일괄 확정만 모의한다."""
    def __init__(self):
        self.data={}

    def get_item(self,Key,**_):
        return dict(Item=self.data.get(Key['id']['S']))

    def transact_write_items(self,TransactItems):
        pending={}
        for change in TransactItems:
            spec=change['Put']
            item=spec['Item']
            key=item['id']['S']
            old=self.data.get(key,{}).get('doc')
            expected=spec.get('ExpressionAttributeValues',{}).get(':old')
            if old!=expected or key in pending:
                raise ClientError({'Error':{'Code':'TransactionCanceledException'}},'write')
            pending[key]=item
        self.data.update(pending)


class PayTest(unittest.TestCase):
    def setUp(self):
        self.db=MemoryTable()
        self.a='a'*64
        self.b='b'*64
        self.code=pay.digest(self.a)[:16]
        mock=patch.object(pay,'deliver',return_value='received')
        mock.start()
        self.addCleanup(mock.stop)

    def call(self,task,key=None,target='',**kw):
        actor=key or self.a
        book=pay.meter.read(self.db,pay.TABLE,pay.BOOK+(target or pay.digest(actor)[:16]))
        msg=dict(op='pay',key=actor,task=task,target=target,token=secrets.token_hex(16),
                 at=int(time.time()*1000),rev=book.get('rev',0))
        msg.update(kw)
        self.last=msg
        return pay.handle(self.db,msg)

    def view(self,key=None):
        return self.call('state',key,rev=-1)['book']

    def bill(self,n,**kw):
        ref=self.call('prepare',shop='cafe',amount=n)['ref']
        self.call('approve',ref=ref,method='wallet',confirm=True,**kw)
        return ref

    def invite(self,role='review'):
        invite=self.call('invite',role=role)['invite']
        self.call('join',self.b,self.code,rev=0,invite=invite)
        with self.assertRaises(pay.Refused):
            self.call('join','c'*64,self.code,invite=invite)

    def decide(self,ref,**kw):
        return self.call('decide',self.b,self.code,ref=ref,yes=True,**kw)

    def test_replay_and_changed_input(self):
        # 응답 유실 및 같은 번호로 금액을 바꾸는 요청을 구분한다.
        self.call('charge',amount=30000)
        self.assertTrue(pay.handle(self.db,self.last)['replay'])
        with self.assertRaises(pay.Refused):
            pay.handle(self.db,dict(self.last,amount=50000))
        with self.assertRaises(pay.Refused):
            self.call('charge',rev=0,amount=50000)
        self.assertEqual(self.view()['cash'],30000)

    def test_reverse_rounding(self):
        # 소수점이 남는 수수료와 포인트를 분할 환불해도 원상 복원한다.
        self.call('charge',amount=30000)
        self.bill(7000)
        before=self.view()
        ref=self.bill(5999,points=67,coupon=True)
        for n in (1,3011,1987):
            self.call('refund',ref=ref,amount=n)
        after=self.view()
        for k in ('cash','coupon','points'):
            self.assertEqual(before[k],after[k])
        self.assertEqual(pay.owed(after['bills'][ref]),0)
        self.assertEqual(pay.rebuild(after,2),before['balances'])
        with self.assertRaises(pay.Refused):
            self.call('refund',ref=ref,amount=1)
        after['journal'][0]['lines'][0][1]+=1
        with self.assertRaises(pay.Refused):
            pay.rebuild(after)

    def test_send(self):
        # 동시 송금에 오래된 잔액이 사용되면 양쪽 모두 갱신하지 않는다.
        self.call('charge',amount=5000)
        self.call('open',self.b)
        peer=pay.digest(self.b)[:16]
        self.call('send',amount=3000,peer=peer)
        pay.handle(self.db,self.last)
        with self.assertRaises(pay.Refused):
            self.call('send',amount=3000,peer=peer,rev=1)
        with self.assertRaises(pay.Refused):
            self.call('send',amount=3000,peer=peer)
        self.assertEqual((self.view()['cash'],self.view(self.b)['cash']),(2000,3000))

    def test_qr(self):
        # 청구자와 지불자를 구분하고 한 장의 청구서를 두 번 쓰지 못하게 한다.
        ref=self.call('prepare',shop='show',amount=3500)['ref']
        self.call('charge',self.b,amount=4000)
        self.call('approve',self.b,ref=ref,issuer=self.code,method='wallet')
        with self.assertRaises(pay.Refused):
            self.call('approve',ref=ref,method='card')
        self.assertEqual(self.view(self.b)['cash'],500)
        self.assertEqual(self.view()['bills'][ref]['state'],'external')
        self.assertEqual(self.view()['cash'],0)

    def test_hold_and_retry(self):
        self.call('charge',amount=100000)
        ref=self.bill(50000)
        self.call('advance',days=2)
        with self.assertRaises(pay.Refused):
            self.call('propose',what='settle',shop='cafe')
        x=self.call('propose',what='release',ref=ref)['ref']
        with self.assertRaises(pay.Refused):
            self.call('decide',ref=x,yes=True)
        self.invite()
        self.decide(x)
        y=self.call('propose',what='settle',shop='cafe')['ref']
        self.decide(y,fail=True)
        self.assertFalse(self.view()['batches'])
        self.decide(y)
        with self.assertRaises(pay.Refused):
            self.decide(y)
        # 고액 원승인에서 소액으로 나누어도 반드시 결재를 거친다.
        with self.assertRaises(pay.Refused):
            self.call('refund',amount=2000,ref=ref)
        self.decide(self.call('propose',what='refund',amount=2000,ref=ref)['ref'])
        book=self.view()
        self.assertEqual(book['settlements'][0]['total'],-1940)
        self.assertEqual(book['batches'][0]['amount'],48500)
        self.assertEqual(sum(book['balances'].values()),0)

    def test_read_only(self):
        self.call('charge',amount=50000)
        ref=self.bill(5000)
        self.invite('read')
        view=self.call('state',self.b,self.code,rev=-1)['book']
        self.assertNotIn(self.view()['bills'][ref]['auth'],json.dumps(view))
        self.assertNotIn('owner',view)
        for task in ('charge','invite','send','decide','approve'):
            with self.assertRaises(pay.Refused) as ex:
                self.call(task,self.b,self.code)
            self.assertEqual(ex.exception.status,403)
        self.call('revoke',peer=pay.digest(self.b)[:16])
        with self.assertRaises(pay.Refused):
            self.call('state',self.b,self.code)

    def test_decline_and_signals(self):
        for shop in pay.SHOPS:
            ref=self.call('prepare',shop=shop,amount=7000)['ref']
            self.call('approve',ref=ref,method='wallet')
        self.assertEqual(self.view()['bills'][ref]['score'],75)
        self.assertFalse(self.view()['journal'])
        self.assertEqual(pay.due('2026-12-31','week'),'2027-01-04')

    def test_notification(self):
        self.call('charge',amount=7000)
        ref=self.bill(7000)
        event=self.view()['bills'][ref]['event']
        msg=pay.meter.read(self.db,pay.TABLE,'pay:notify:'+event)
        with self.assertRaises(pay.Refused):
            pay.hook(self.db,dict(event=event,secret='x'),1)
        data=dict(event=event,secret=msg['secret'])
        self.assertFalse(pay.hook(self.db,data,1)['duplicate'])
        self.assertTrue(pay.hook(self.db,data,2)['duplicate'])
