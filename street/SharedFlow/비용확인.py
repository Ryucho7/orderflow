"""소유자 전용 조회. AWS 계정 잔액은 공개 API와 정적 사이트로 전송하지 않는다."""
import argparse
from datetime import datetime
import time
from infra import SESSION, account, client, NAME
from ledger import KST
from stream_infra import locate
import stream


def show(server):
    now=datetime.now(KST)
    status=stream.status(client('dynamodb'),NAME+'-data',int(now.timestamp()*1000))
    plan=SESSION.client('freetier',region_name='us-east-1').get_account_plan_state()
    balance=plan['accountPlanRemainingCredits']
    print(now.isoformat(timespec='seconds'),'시드니',stream.instance(client('ec2'),server))
    print('계정 크레딧',round(float(balance['amount']),2),balance['unit'],'플랜 만료 예정',
          plan['accountPlanExpirationDate'].astimezone(KST).isoformat(timespec='seconds'))
    print('분산 처리 추정액',status['estimate'],'원 · 예약 포함',status['reserved'],'원 · 목표',status['budget'],'원')
    print('이번 달 예약',status['minutes'],'분 /',status['limit'],'분 · 오늘 남은 기동',status['left'],'회',flush=True)


if __name__=='__main__':
    parser=argparse.ArgumentParser()
    parser.add_argument('--watch',action='store_true',help='60초마다 조회')
    args=parser.parse_args()
    account()
    server=locate()
    while True:
        show(server)
        if not args.watch:
            break
        time.sleep(60)
