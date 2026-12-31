"""기존 공동 주문·지갑에 대한 운영 센터의 경합, 중복, 권한 경계를 검증한다."""
import hmac
import secrets
import unittest
from unittest.mock import patch,Mock
import city
import evolve as e
import partner
from test_payflow import MemoryTable


class OperationsTest(unittest.TestCase):
    def setUp(self):
        self.db=MemoryTable()
        self.now=city.clock()
        self.send=Mock()
        self.timers=[]
        for obj,name,fn in [(city,'clock',lambda:self.now),(e.pay,'deliver',lambda *args:'received'),
                            (e,'enqueue',self.schedule)]:
            mock=patch.object(obj,name,fn)
            mock.start()
            self.addCleanup(mock.stop)

    def schedule(self,actor,s,now):
        s.update(ticket=e.pay.token(),due=now+60000)
        self.timers.append('renew:'+actor+':'+s['ticket'])

    def call(self,task='state',user='a',**kw):
        p=dict(key=user*64,task=task,at=self.now,token=secrets.token_hex(16))
        if task!='state':
            p['rev']=self.call(user=user)['rev']
        p.update(kw)
        return e.handle(self.db,p,self.send)

    def test_adapter(self):
        """세 문법은 같은 SKU로 변환되며 중복 필드와 XML 선언은 거부한다."""
        for fmt,v,p in [('json','v1','{"sku":2,"qty":1}'),('xml','v2','<order><product>2</product><count>1</count></order>'),('fixed','v1','00201')]:
            self.assertEqual(partner.normalize(fmt,v,p),[2,1,0])
        for fmt,p in [('json','{"sku":0,"sku":1,"qty":1}'),('xml','<!DOCTYPE order><order/>'),('fixed','00199')]:
            with self.assertRaises(e.Refused):
                partner.normalize(fmt,'v1',p)

    def test_market(self):
        """인증과 타임아웃은 재고를 차감하지 않고 한 업체의 차단이 다른 업체로 번지지 않는다."""
        self.call('rotate')
        def order(fmt,body,**kw):
            sig=hmac.digest(self.call()['secret'].encode(),f'{fmt}\nv1\nmarket\n{self.now}\n{body}'.encode(),'sha256').hex()
            return self.call('partner',format=fmt,version='v1',external='market',payload=body,sign=sig,**kw)
        self.assertEqual(self.call('partner',format='fixed',version='v1',external='none',payload='00201',sign='')['outcome'],'invalid')
        for _ in range(3):
            self.assertEqual(order('fixed','00201',fault=True)['outcome'],'timeout')
        self.assertEqual(order('fixed','00201')['outcome'],'isolated')
        self.assertFalse(city.keydoc(self.db,city.MAIN))
        out=order('json','{"sku":2,"qty":1}')
        self.assertEqual(out['ack'],'received')
        self.assertIsNone(self.call('delivery',event=out['event'])['received'])
        with self.assertRaises(e.Refused):
            self.call('delivery','b',event=out['event'])
        self.assertEqual(order('json','{"sku":2,"qty":1}')['outcome'],'duplicate')
        self.assertEqual(order('json','{"sku":2,"qty":1}',fault=True)['outcome'],'duplicate')
        self.assertEqual(self.call()['vendors']['json']['failures'],0)
        with self.assertRaises(e.Refused):
            order('json','{"sku":2,"qty":2}')
        with self.assertRaises(e.Refused):
            self.call('resend','b',event=out['event'])
        w=city.keydoc(self.db,city.MAIN)
        self.assertEqual((w['stock'][2],w['net'],w['rev']),(17,0,1))
        self.assertNotIn('actor',w['traces'][0])

    def test_rollback(self):
        """기본값 변경은 과거 호출을 차단하고 신구 금액 차이는 즉시 0%로 복구한다."""
        self.call('schema',mode='default')
        self.assertEqual(self.call()['contract']['blocked'],20)
        with self.assertRaises(e.Refused):
            self.call('shift')
        self.call('schema',mode='v2')
        for expected in (5,20,50,100):
            self.call('shift')
            self.assertEqual(self.call()['phase'],expected)
        self.call('shift',fault=True)
        self.assertEqual(self.call()['phase'],0)

    def test_bank(self):
        """같은 이체는 재전송해도 한 번만 기록하며 동의 철회는 즉시 적용한다."""
        self.call('link',account=0,consent=True)
        kw=dict(src=0,dst=2,amount=5000,token='c'*32,rev=1)
        self.call('transfer',**kw)
        self.assertTrue(self.call('transfer',**kw)['replay'])
        with self.assertRaises(e.Refused):
            self.call('transfer',**dict(kw,amount=9000))
        self.assertEqual(self.call()['cash'],5000)
        self.call('transfer',src=2,dst=0,amount=5000)
        self.call('link',account=0,consent=False)
        with self.assertRaises(e.Refused):
            self.call('transfer',src=0,dst=2,amount=100)
        self.assertEqual(self.call()['accounts'],[30000,50000])

    def test_renew(self):
        """첫 회 실패 후 재시도, 중복 SQS, 해지 후 늦은 도착에도 한 번만 출금된다."""
        self.call('link',account=0,consent=True)
        self.call('transfer',src=0,dst=2,amount=5000)
        self.call('subscribe',fault=True)
        for value in (5000,4000):
            self.now+=60000
            msg=self.timers.pop(0)
            e.renew(self.db,msg)
            e.renew(self.db,msg)
            self.assertEqual(self.call()['cash'],value)
        self.call('unsubscribe')
        self.now+=60000
        e.renew(self.db,self.timers.pop(0))
        self.assertEqual(self.call()['cash'],4000)

    def test_room(self):
        """일회 초대, 본인 결재 금지, 알림 본문 배제 및 퇴장 후 권한 회수."""
        code=self.call('openRoom')['invite']
        self.call('join','b',invite=code)
        with self.assertRaises(e.Refused):
            self.call('join','c',invite=code)
        room=self.call()['room']
        e.watch(self.db,dict(key='b'*64),'cid')
        self.call('chat',text='문의 010-1234-5678',room=room)
        self.send.assert_called_with('cid',dict(notice=3))
        self.assertNotIn('010',self.call(user='b')['thread']['talk'][0]['text'])
        self.call('request',room=room,text='대사',version=0)
        with self.assertRaises(e.Refused):
            self.call('decide',room=room,version=1,approve=True)
        self.call('decide','b',room=room,version=1,approve=False)
        self.call('request',room=room,text='수정',version=1)
        with self.assertRaises(e.Refused):
            self.call('decide','b',room=room,version=1,approve=True)
        self.call('decide','b',room=room,version=2,approve=True)
        self.assertEqual(self.call()['thread']['doc']['state'],'승인')
        self.call('leave',room=room)
        self.assertFalse(self.call(user='b')['thread'])
