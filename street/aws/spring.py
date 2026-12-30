"""상점가 전용 Spring Boot 함수의 불변 버전을 만든다. 공개 API 연결은 검증 이후 별도 단계다."""
import argparse
import base64
import hashlib
import json
import time
from pathlib import Path

import boto3
from botocore.config import Config
from botocore.exceptions import ClientError

NAME='ryucho7-street-3d-spring'
TAG={'Key':'Project','Value':NAME}
CFG=Config(ignore_configured_endpoint_urls=True,retries={'total_max_attempts':1})


def release(cfn):
    """동일한 프로젝트의 정상 스택이 출력한 버전만 공개 입구에 연결한다."""
    stack=cfn.describe_stacks(StackName=NAME)['Stacks'][0]
    if TAG not in stack['Tags'] or stack['StackStatus'] not in ('CREATE_COMPLETE','UPDATE_COMPLETE'):
        raise ValueError('상점가 Spring 배포 상태 확인 필요')
    arn=next(v['OutputValue'] for v in stack['Outputs'] if v['OutputKey']=='Release')
    if not arn.split(':')[-1].isdigit():
        raise ValueError('고정 버전 필요')
    return arn


def template(bucket,key,digest):
    """함수에는 DB 자격, 인터넷 수신 경로, 다른 AWS 서비스에 대한 실행 권한을 부여하지 않는다."""
    return {'Resources':{
        'RuntimeRole':{'Type':'AWS::IAM::Role','Properties':{
            'AssumeRolePolicyDocument':{'Version':'2012-10-17','Statement':[
                dict(Effect='Allow',Principal={'Service':'lambda.amazonaws.com'},Action='sts:AssumeRole')]}}},
        'Spring':{'Type':'AWS::Lambda::Function','Properties':{
            'Runtime':'java21','Handler':'io.github.ryucho7.store.PublicHandler::handleRequest',
            'Timeout':12,'MemorySize':1769,'Role':{'Fn::GetAtt':['RuntimeRole','Arn']},
            'Code':{'S3Bucket':bucket,'S3Key':key}}},
        'Release':{'Type':'AWS::Lambda::Version','UpdateReplacePolicy':'Retain','Properties':{
            'FunctionName':{'Ref':'Spring'},'CodeSha256':digest}}},
        'Outputs':{'Release':{'Value':{'Ref':'Release'}}}}


def check(client,arn):
    """공개 경로를 전환하기 전에 실제 함수로 네 프로젝트의 원장과 정산을 검증한다."""
    state=None
    points=[]
    def invoke(op,**fields):
        nonlocal state
        start=time.monotonic()
        response=client.invoke(FunctionName=arn,Payload=json.dumps(dict(db=state,op=op,**fields)).encode())
        result=json.load(response['Payload'])
        if response.get('FunctionError'):
            raise RuntimeError('함수 실행 실패 '+str(result.get('errorType'))+' '+str(result.get('errorMessage',''))[:180])
        if 'status' in result:
            raise RuntimeError('함수 검증 실패 '+str(result['status']))
        if op=='open':
            print('Spring 최초 확인 소요',round(time.monotonic()-start,2),'초')
        state=result.get('db',state)
        points.extend(result.get('points',[]))
        return result
    invoke('open')
    visit='1'*32
    order='2'*32
    def event(kind,id=visit,**details):
        return invoke('event',event=dict(shop=1,id=id,type=kind,**details))
    event('mode',auto=False)
    event('wait',people=2)
    event('call')
    event('seat',seat=1)
    fields=dict(id=order,items=[1,0,0,0,1,0],seat=1,visit=visit,channel='table')
    event('order',**fields)
    if event('order',**fields)['result']['created'] or invoke('statement')['reply']:
        raise RuntimeError('중복 또는 미전달 정산')
    for i in range(3):
        event('advance',order,step=i)
    event('leave')
    trace=invoke('trace',shop=1,id=order,points=points)['reply']
    if len(trace['points'])!=10 or trace['settlement']!='confirmed' or trace['sale']['net']!=15035:
        raise RuntimeError('개발자 모드 처리 이력 확인 필요')
    if invoke('statement')['reply'][0]['net']!=15035 or state['queue'][0]['status']!='퇴장':
        raise RuntimeError('퇴장과 정산 확인 필요')
    print('비공개 Spring 버전',arn.split(':')[-1],'웨이팅, 테이블 주문, 중복 방지, 전달, 정산 검증 성공')


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('--zip',type=Path,required=True)
    parser.add_argument('--apply',action='store_true')
    args=parser.parse_args()
    payload=args.zip.read_bytes()
    sha=hashlib.sha256(payload)
    digest=base64.b64encode(sha.digest()).decode()
    key='street/spring/'+sha.hexdigest()+'.zip'
    if not args.apply:
        print('검증 대상',len(payload),'바이트')
        return
    session=boto3.Session(profile_name='ryucho7-lab',region_name='ap-southeast-2')
    def client(service):
        return session.client(service,config=CFG)
    cfn=client('cloudformation')
    lab='ryucho7-flow-lab-07'
    parent=cfn.describe_stacks(StackName=lab)['Stacks'][0]
    if client('sts').get_caller_identity()['Arn'].endswith(':root') or {'Key':'Project','Value':lab} not in parent['Tags']:
        raise ValueError('개인 실습 환경 확인 필요')
    bucket=next(v['OutputValue'] for v in parent['Outputs'] if v['OutputKey']=='Bucket')
    s3=client('s3')
    if not all(s3.get_public_access_block(Bucket=bucket)['PublicAccessBlockConfiguration'].values()):
        raise ValueError('비공개 버킷 필요')
    try:
        s3.head_object(Bucket=bucket,Key=key)
    except ClientError as e:
        if e.response['Error']['Code']!='404':
            raise
        s3.put_object(Bucket=bucket,Key=key,Body=payload,IfNoneMatch='*',ChecksumSHA256=digest)
    params=dict(StackName=NAME,TemplateBody=json.dumps(template(bucket,key,digest)),
                Capabilities=['CAPABILITY_IAM'],Tags=[TAG])
    try:
        current=cfn.describe_stacks(StackName=NAME)['Stacks'][0]
    except ClientError as e:
        if e.response['Error']['Code']!='ValidationError' or 'does not exist' not in e.response['Error']['Message']:
            raise
        current=None
    if current is None:
        cfn.create_stack(**params)
        action='create'
    else:
        if TAG not in current['Tags'] or current['StackStatus'] not in ['CREATE_COMPLETE','UPDATE_COMPLETE','UPDATE_ROLLBACK_COMPLETE']:
            raise ValueError('기존 스택 확인 필요')
        try:
            cfn.update_stack(**params)
            action='update'
        except ClientError as e:
            if 'No updates are to be performed' not in e.response['Error']['Message']:
                raise
            action=None
    if action:
        print('비공개 함수 변경 요청 수락',action,flush=True)
        cfn.get_waiter('stack_'+action+'_complete').wait(StackName=NAME,WaiterConfig={'Delay':5,'MaxAttempts':80})
    check(client('lambda'),release(cfn))


if __name__=='__main__':
    main()
