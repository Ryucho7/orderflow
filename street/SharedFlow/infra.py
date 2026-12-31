"""개인 실습용 별도 장부와 분석기. 기존 세 서버와 개인 장부는 수정하지 않는다."""
import base64
import json
import time
from pathlib import Path

import boto3
from botocore.config import Config

NAME='ryucho7-square'
REGION='ap-southeast-2'
TAG={'Key':'Project','Value':NAME}
TAGS={'Project':NAME}
HERE=Path(__file__).resolve().parent
SESSION=boto3.Session(profile_name='ryucho7-lab',region_name=REGION)


def client(service):
    return SESSION.client(service,config=Config(ignore_configured_endpoint_urls=True,retries={'total_max_attempts':1}))


def check(ok,msg='전용 리소스 소유와 상태 확인 필요'):
    if not ok:
        raise RuntimeError(msg)


def account():
    identity=client('sts').get_caller_identity()
    base='ryucho7-flow-lab-07'
    check(not identity['Arn'].endswith(':root') and {'Key':'Project','Value':base} in
          client('cloudformation').describe_stacks(StackName=base)['Stacks'][0]['Tags'])
    return identity['Account']


def role(name,service,rules):
    iam=client('iam')
    trust=dict(Version='2012-10-17',Statement=[dict(Effect='Allow',Action='sts:AssumeRole',
                                                 Principal={'Service':service+'.amazonaws.com'})])
    try:
        current=iam.get_role(RoleName=name)['Role']
        check(TAG in current.get('Tags',[]) and current['AssumeRolePolicyDocument']==trust)
    except iam.exceptions.NoSuchEntityException:
        current=iam.create_role(RoleName=name,AssumeRolePolicyDocument=json.dumps(trust),Tags=[TAG])['Role']
    iam.put_role_policy(RoleName=name,PolicyName='SharedOnly',PolicyDocument=json.dumps(
        dict(Version='2012-10-17',Statement=rules)))
    return current['Arn']


def table():
    db=client('dynamodb')
    name=NAME+'-data'
    try:
        info=db.describe_table(TableName=name)['Table']
    except db.exceptions.ResourceNotFoundException:
        db.create_table(TableName=name,BillingMode='PAY_PER_REQUEST',Tags=[TAG],
                        AttributeDefinitions=[dict(AttributeName='id',AttributeType='S')],
                        KeySchema=[dict(AttributeName='id',KeyType='HASH')])
        db.get_waiter('table_exists').wait(TableName=name,WaiterConfig={'Delay':2,'MaxAttempts':50})
        info=db.describe_table(TableName=name)['Table']
    check(TAG in db.list_tags_of_resource(ResourceArn=info['TableArn'])['Tags'])
    expiry=db.describe_time_to_live(TableName=name)['TimeToLiveDescription']
    if expiry['TimeToLiveStatus']=='DISABLED':
        db.update_time_to_live(TableName=name,TimeToLiveSpecification=dict(Enabled=True,AttributeName='ttl'))
    else:
        check(expiry.get('AttributeName')=='ttl')
    return info


def bootstrap():
    # 부팅마다 시스템 서비스가 임대 기한을 확인한다. 설치 실패 시에도 첫 부팅은 정지한다.
    source=base64.b64encode((HERE/'analyzer.py').read_bytes()).decode()
    return """#!/bin/bash
# 분석기는 외부 연결을 받지 않으며 매번 임대와 자원 상한을 확인한다.
set -eu
trap 'systemctl poweroff' ERR
echo '"""+source+"""' | base64 -d > /opt/square.py
cat >/etc/systemd/system/square.service <<'UNIT'
[Unit]
Description=Shared ledger sample
After=network-online.target
Wants=network-online.target
[Service]
ExecStart=/usr/bin/python3 /opt/square.py
RuntimeMaxSec=1860
ExecStopPost=/usr/bin/systemctl --no-block poweroff
[Install]
WantedBy=multi-user.target
UNIT
systemctl daemon-reload
systemctl enable --now square.service
"""


def machine(info):
    """고정 이름과 프로젝트 태그를 검사하고 최초 설치에서만 한 대를 생성한다."""
    ec,iam=client('ec2'),client('iam')
    name=NAME+'-compute'
    role(name,'ec2',[
        dict(Effect='Allow',Action='dynamodb:GetItem',Resource=info['TableArn'],
             Condition={'ForAllValues:StringEquals':{'dynamodb:LeadingKeys':['lease']}}),
        dict(Effect='Allow',Action='dynamodb:PutItem',Resource=info['TableArn'],
             Condition={'ForAllValues:StringEquals':{'dynamodb:LeadingKeys':['sample']}})])
    try:
        profile=iam.get_instance_profile(InstanceProfileName=name)['InstanceProfile']
        check(TAG in profile.get('Tags',[]))
    except iam.exceptions.NoSuchEntityException:
        profile=iam.create_instance_profile(InstanceProfileName=name,Tags=[TAG])['InstanceProfile']
    if not profile['Roles']:
        iam.add_role_to_instance_profile(InstanceProfileName=name,RoleName=name)
        time.sleep(10)
    else:
        check([r['RoleName'] for r in profile['Roles']]==[name])
    rows=[i for r in ec.describe_instances(Filters=[{'Name':'tag:Project','Values':[NAME]},
          {'Name':'instance-state-name','Values':['running','stopping','stopped','pending']}])['Reservations'] for i in r['Instances']]
    check(len(rows)<=1)
    if rows:
        instance=rows[0]
        check(instance['InstanceType']=='t3.micro' and instance['IamInstanceProfile']['Arn']==profile['Arn'])
        return instance['InstanceId']
    subnet=next(s for s in ec.describe_subnets()['Subnets'] if s.get('DefaultForAz') and s['MapPublicIpOnLaunch'])
    groups=ec.describe_security_groups(Filters=[dict(Name='group-name',Values=[name]),dict(Name='vpc-id',Values=[subnet['VpcId']])])['SecurityGroups']
    if groups:
        check(TAG in groups[0]['Tags'] and not groups[0]['IpPermissions'])
        sg=groups[0]['GroupId']
    else:
        sg=ec.create_security_group(GroupName=name,Description='No public ingress for isolated ledger worker',
            VpcId=subnet['VpcId'],TagSpecifications=[dict(ResourceType='security-group',Tags=[TAG])])['GroupId']
    images=ec.describe_images(Owners=['amazon'],Filters=[dict(Name='name',Values=['al2023-ami-2023.*-kernel-6.1-x86_64']),
                              dict(Name='state',Values=['available'])])['Images']
    image=max(images,key=lambda i:i['CreationDate'])
    check(image['RootDeviceName']=='/dev/xvda')
    plan=SESSION.client('freetier',region_name='us-east-1').get_account_plan_state()
    check(plan['accountPlanType']=='FREE' and plan['accountPlanStatus']=='ACTIVE' and
          plan['accountPlanRemainingCredits']['unit']=='USD' and float(plan['accountPlanRemainingCredits']['amount'])>=20)
    # 최초 기동은 프로그램 설치 후 유효한 임대가 없으면 스스로 정지한다.
    launch=ec.run_instances(ImageId=image['ImageId'],InstanceType='t3.micro',MinCount=1,MaxCount=1,
        ClientToken=NAME+'-install-v1',IamInstanceProfile={'Name':name},UserData=bootstrap(),
        MetadataOptions=dict(HttpTokens='required',HttpPutResponseHopLimit=1),CreditSpecification={'CpuCredits':'standard'},
        InstanceInitiatedShutdownBehavior='stop',
        NetworkInterfaces=[dict(DeviceIndex=0,AssociatePublicIpAddress=True,SubnetId=subnet['SubnetId'],Groups=[sg])],
        BlockDeviceMappings=[dict(DeviceName='/dev/xvda',Ebs=dict(Encrypted=True,VolumeSize=8,VolumeType='gp3',DeleteOnTermination=True))],
        TagSpecifications=[dict(ResourceType=t,Tags=[TAG,dict(Key='Name',Value=name)]) for t in ('instance','volume')])
    print('전용 분석기 최초 설치 시작',flush=True)
    return launch['Instances'][0]['InstanceId']


def watchdog():
    sqs=client('sqs')
    name=NAME+'-watch'
    try:
        url=sqs.get_queue_url(QueueName=name)['QueueUrl']
    except sqs.exceptions.QueueDoesNotExist:
        url=sqs.create_queue(QueueName=name,Attributes=dict(VisibilityTimeout='90',MessageRetentionPeriod='86400'),
                             tags=TAGS)['QueueUrl']
    check(sqs.list_queue_tags(QueueUrl=url)['Tags']==TAGS)
    return url,sqs.get_queue_attributes(QueueUrl=url,AttributeNames=['QueueArn'])['Attributes']['QueueArn']


if __name__=='__main__':
    import sys
    check(sys.argv[1:]==['--apply'])
    account()
    info=table()
    watchdog()
    machine(info)
    print('공동 매장 전용 장부, 중지 확인 큐, 분석기 확인')
