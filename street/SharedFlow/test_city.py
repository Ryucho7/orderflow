"""June City 다중 단말, 승인 및 격리 경계의 회귀 검사."""
import base64
import hashlib
import secrets
from unittest import TestCase
from unittest.mock import patch
from test_payflow import MemoryTable
import city
import payflow as pay


class CityTest(TestCase):
    def setUp(self):
        self.db=MemoryTable()
        self.params=dict(channel='table',table=2,region=1,items=[[0,1,0]],catalog=1,method='card')
        self.owner='a'*64
        self.kitchen='b'*64

    def call(self,task,key=None,**fields):
        self.last=dict(op='city',task=task,at=city.clock(),key=key or self.owner,token=secrets.token_hex(16),**fields)
        return city.handle(self.db,self.last)

    def test_channels_and_replay(self):
        for c in city.CHANNELS:
            result=self.call('order',**dict(self.params,channel=c,lines=[dict(sku=0,count=1,extra=0)],confirm=True))
            self.assertTrue(city.handle(self.db,self.last)['replay'])
            with self.assertRaises(pay.Refused):
                city.handle(self.db,dict(self.last,table=4))
            for stage in ['paid','cooking','ready']:
                self.call('next',self.kitchen,id=result['id'],stage=stage)
                with self.assertRaises(pay.Refused):
                    self.call('next',id=result['id'],stage=stage)
        board=self.call('state')['board']
        self.assertEqual(board['net'],21000)
        self.assertEqual(board['stock'][0],12)
        self.assertEqual(len(self.call('lab')['actual']),6)
        self.assertNotIn('bill',board['orders'][0])
        self.assertNotIn('actor',board['orders'][0])

    def test_cancel(self):
        o=self.call('order',**self.params)
        with self.assertRaises(pay.Refused):
            self.call('cancel',self.kitchen,id=o['id'],stage='paid')
        ref=self.call('state')['board']['orders'][0]
        self.assertTrue(ref['mine'])
        self.call('cancel',id=o['id'],stage='paid')
        self.assertEqual(self.call('lab')['actual'][0][1:],[0]*4)
        self.assertEqual(self.call('state')['board']['stock'][0],18)

    def test_expired(self):
        r=self.call('reserve',**self.params)
        with patch.object(city,'clock',return_value=city.clock()+310000):
            with self.assertRaises(pay.Refused):
                self.call('confirm',id=r['id'],stage='reserved',method='card')
            self.assertEqual(self.call('state')['board']['stock'][0],18)

    def test_denied(self):
        with self.assertRaises(pay.Refused):
            self.call('order',**dict(self.params,method='wallet'))
        with self.assertRaises(pay.Refused):
            self.call('order',**dict(self.params,items=[[0,1,0],[0,1,1]]))
        self.assertEqual(self.call('state')['board']['net'],0)
        self.assertFalse(self.call('state')['board']['orders'])

    def test_pkce(self):
        verifier=secrets.token_hex(32)
        challenge=base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).decode().rstrip('=')
        app=dict(redirect=city.ISSUER,client='pos')
        code=self.call('authorize',**app,challenge=challenge,consent=True)['code']
        with self.assertRaises(pay.Refused):
            self.call('token',**app,code=code,verifier='1'*64)
        token=self.call('token',**app,code=code,verifier=verifier)['access_token']
        with self.assertRaises(pay.Refused):
            self.call('token',**app,code=code,verifier=verifier)
        with self.assertRaises(pay.Refused):
            self.call('claim',self.kitchen,access=token)
        self.call('claim',access=token)
        self.call('order',**self.params,access=token,coupon=True)
        with self.assertRaises(pay.Refused):
            self.call('order',**self.params,access=token,coupon=True)
        self.assertEqual(self.call('state')['board']['net'],2500)

    def test_migrate(self):
        for i,step in enumerate(['init','snapshot','write']):
            self.call('practice',action='migrate',step=step,labRev=i)
        with self.assertRaises(pay.Refused):
            self.call('practice',action='migrate',step='switch',labRev=3)
        self.call('practice',action='migrate',step='sync',labRev=3)
        self.call('practice',action='migrate',step='switch',labRev=4)
        self.assertEqual(self.call('lab')['lab']['move']['active'],'v2')
        self.assertEqual(self.call('lab',self.kitchen)['lab']['move']['active'],'v1')

    def test_review(self):
        for i,action in enumerate(['check','repair','request']):
            result=self.call('practice',action=action,i=2,labRev=i)
        args=dict(action='allow',i=2,labRev=3,target=result['target'],proof=result['proof'])
        with self.assertRaises(pay.Refused):
            self.call('practice',**args)
        self.call('practice',self.kitchen,**args)
        self.assertEqual(self.call('lab')['lab']['recon'][2],[8000]*4)
        with self.assertRaises(pay.Refused):
            self.call('practice',self.kitchen,**args)
