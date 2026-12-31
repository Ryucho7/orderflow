"""38단계 전용 빌드와 호스트. 공용 장부의 프로필·연결 정보와 개인 계정 파일은 패키지에 넣지 않는다."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import subprocess
import time
import zipfile
from botocore.exceptions import ClientError
from infra import HERE, REGION, account, check, client, role, table

PROJECT='ryucho7-stream'
TAG=dict(Key='Project',Value=PROJECT)
OUT=Path(os.environ.get('STREAM_OUT','.'))
LIB=Path(os.environ.get('STREAM_LIB','.'))
NAME=PROJECT+'-worker'


def bucket(acct):
    """시드니 개인 버킷의 공개 접근을 차단하고 서명된 역할만 배포 파일을 읽는다."""
    s3=client('s3')
    name=PROJECT+'-'+hashlib.sha256((acct+PROJECT).encode()).hexdigest()[:16]
    try:
        s3.head_bucket(Bucket=name,ExpectedBucketOwner=acct)
        check(TAG in s3.get_bucket_tagging(Bucket=name)['TagSet'])
    except ClientError as e:
        if e.response['Error']['Code']!='404':
            raise
        s3.create_bucket(Bucket=name,CreateBucketConfiguration={'LocationConstraint':REGION},
                         ObjectOwnership='BucketOwnerEnforced')
        s3.put_bucket_tagging(Bucket=name,Tagging=dict(TagSet=[TAG]))
    s3.put_public_access_block(Bucket=name,PublicAccessBlockConfiguration=dict(
        BlockPublicAcls=True,IgnorePublicAcls=True,BlockPublicPolicy=True,RestrictPublicBuckets=True))
    return name


def upload(name,path,key):
    s3=client('s3')
    digest=hashlib.sha256(path.read_bytes()).hexdigest()
    try:
        old=s3.head_object(Bucket=name,Key=key)
        if old.get('Metadata',{}).get('sha256')==digest:
            return digest
    except ClientError as e:
        if e.response['Error']['Code']!='404':
            raise
    s3.upload_file(str(path),name,key,ExtraArgs={'ServerSideEncryption':'AES256','Metadata':{'sha256':digest}})
    print('배포 파일 저장',key,path.stat().st_size,flush=True)
    return digest


def libraries(name):
    """외부 라이브러리만 묶고 다른 프로젝트의 코드, 실행 파일과 설정은 제외한다."""
    check(OUT.is_absolute() and LIB.is_absolute())
    path=OUT/'libs.zip'
    with zipfile.ZipFile(path,'w') as out:
        for jar in sorted(LIB.glob('*.jar')):
            if jar.name=='operations.jar':
                continue
            check(jar.is_file() and not jar.is_symlink())
            with zipfile.ZipFile(jar) as jf:
                check(not any(f.startswith(('ops/','io/github/ryucho7/')) for f in jf.namelist()))
            out.writestr(zipfile.ZipInfo(jar.name),jar.read_bytes())
        for jar in ('flink-streaming-java-1.20.2.jar','temporal-sdk-1.27.0.jar','kafka-clients-3.9.2.jar','postgresql-42.7.11.jar'):
            check(jar in out.namelist())
    return upload(name,path,'libs.zip')


def locate():
    ec=client('ec2')
    rows=[i for r in ec.describe_instances(Filters=[{'Name':'tag:Project','Values':[PROJECT]},
          {'Name':'instance-state-name','Values':['running','stopping','stopped','pending']}])['Reservations'] for i in r['Instances']]
    check(len(rows)<=1)
    if not rows:
        return None
    i=rows[0]
    check(i['InstanceType']=='m7i-flex.large' and i['IamInstanceProfile']['Arn'].endswith('/'+NAME))
    check(all(not g['IpPermissions'] for g in ec.describe_security_groups(
        GroupIds=[v['GroupId'] for v in i['SecurityGroups']])['SecurityGroups']))
    return i['InstanceId']


def build(name):
    """검증용 코드, 키와 로그를 빼고 호스트에서 실행할 파일만 보낸다."""
    runtime=HERE/'runtime'
    check(OUT.is_absolute() and LIB.is_absolute())
    target=OUT/('release-'+str(time.time_ns()))
    target.mkdir()
    subprocess.run(['javac','--release','21','-proc:none','-encoding','UTF-8','-cp',str(LIB/'*'),
                    '-d',str(target),str(runtime/'StreamLab.java'),str(runtime/'PayPipe.java'),str(runtime/'CityPipe.java')],check=True)
    digest=hashlib.sha256((OUT/'libs.zip').read_bytes()).hexdigest()
    check(client('s3').head_object(Bucket=name,Key='libs.zip')['Metadata']['sha256']==digest)
    with zipfile.ZipFile(OUT/'runtime.zip','w',compression=zipfile.ZIP_DEFLATED) as out:
        for path in target.rglob('*.class'):
            out.write(path,'classes/'+path.relative_to(target).as_posix())
        for f in ['schema.sql','compose.yaml','agent.py','pay.sql','pay.sh','pay_agent.py']:
            out.writestr(f,(runtime/f).read_text(encoding='utf8'))
        out.writestr('libs.sha256',digest+'  libs.zip\n')
    (OUT/'boot.sh').write_bytes((runtime/'boot.sh').read_text(encoding='utf8').encode())
    upload(name,OUT/'runtime.zip','runtime.zip')
    upload(name,OUT/'boot.sh','boot.sh')


def install(name):
    """최초 설치도 한 회 예산을 확보한다. 전용 호스트가 이미 있으면 새로 만들지 않는다."""
    import stream
    from power import item
    existing=locate()
    info=table()
    db,ec,iam=client('dynamodb'),client('ec2'),client('iam')
    role(NAME,'ec2',[
        dict(Effect='Allow',Action='s3:GetObject',Resource=['arn:aws:s3:::'+name+'/'+k for k in ('runtime.zip','libs.zip','boot.sh')]),
        dict(Effect='Allow',Action='dynamodb:BatchGetItem',Resource=info['TableArn'],
             Condition={'ForAllValues:StringLike':{'dynamodb:LeadingKeys':['flow:lease','flow:batch:*']}}),
        dict(Effect='Allow',Action='dynamodb:PutItem',Resource=info['TableArn'],
             Condition={'ForAllValues:StringEquals':{'dynamodb:LeadingKeys':['flow:sample','flow:pay:stats']}})])
    if existing:
        print('기존 호스트 유지. 다음 부팅에 갱신')
        return
    try:
        profile=iam.get_instance_profile(InstanceProfileName=NAME)['InstanceProfile']
        check(TAG in profile['Tags'])
    except iam.exceptions.NoSuchEntityException:
        profile=iam.create_instance_profile(InstanceProfileName=NAME,Tags=[TAG])['InstanceProfile']
    if not profile['Roles']:
        iam.add_role_to_instance_profile(InstanceProfileName=NAME,RoleName=NAME)
        time.sleep(12)
    else:
        check([v['RoleName'] for v in profile['Roles']]==[NAME])
    zones=ec.describe_instance_type_offerings(LocationType='availability-zone',
        Filters=[dict(Name='instance-type',Values=['m7i-flex.large'])])['InstanceTypeOfferings']
    subnet=next(s for s in ec.describe_subnets()['Subnets'] if s.get('DefaultForAz') and s['MapPublicIpOnLaunch']
                and s['AvailabilityZone'] in [z['Location'] for z in zones])
    groups=ec.describe_security_groups(Filters=[dict(Name='group-name',Values=[NAME]),dict(Name='vpc-id',Values=[subnet['VpcId']])])['SecurityGroups']
    if groups:
        check(TAG in groups[0]['Tags'] and not groups[0]['IpPermissions'])
        sg=groups[0]['GroupId']
    else:
        sg=ec.create_security_group(GroupName=NAME,Description='No ingress for stream lab',
            VpcId=subnet['VpcId'],TagSpecifications=[dict(ResourceType='security-group',Tags=[TAG])])['GroupId']
    images=ec.describe_images(Owners=['amazon'],Filters=[dict(Name='name',Values=['al2023-ami-2023.*-kernel-6.1-x86_64']),
                              dict(Name='state',Values=['available'])])['Images']
    image=max(images,key=lambda i:i['CreationDate'])
    check(image['RootDeviceName']=='/dev/xvda')
    data=(HERE/'runtime'/'install.sh').read_text(encoding='utf8').replace('__BUCKET__',name)
    now=int(time.time()*1000)
    old=item(db,info['TableName'],stream.LEASE)
    lease=stream.reserve(old,now)
    check(stream.credit(now) and stream.change(db,info['TableName'],old,lease))
    ec.run_instances(ImageId=image['ImageId'],InstanceType='m7i-flex.large',MinCount=1,MaxCount=1,
        ClientToken=PROJECT+'-first',IamInstanceProfile={'Name':NAME},UserData=data,
        MetadataOptions=dict(HttpTokens='required',HttpPutResponseHopLimit=1),
        InstanceInitiatedShutdownBehavior='stop',
        NetworkInterfaces=[dict(DeviceIndex=0,AssociatePublicIpAddress=True,SubnetId=subnet['SubnetId'],Groups=[sg])],
        BlockDeviceMappings=[dict(DeviceName='/dev/xvda',Ebs=dict(Encrypted=True,VolumeSize=30,VolumeType='gp3',DeleteOnTermination=True))],
        TagSpecifications=[dict(ResourceType=t,Tags=[TAG,dict(Key='Name',Value=NAME)]) for t in ('instance','volume')])
    print('최초 설치 시작. 32분 선점',flush=True)


if __name__=='__main__':
    parser=argparse.ArgumentParser()
    parser.add_argument('--libraries',action='store_true')
    parser.add_argument('--apply',action='store_true')
    args=parser.parse_args()
    if args.libraries or args.apply:
        name=bucket(account())
        if args.libraries:
            print('의존성 SHA256',libraries(name))
        if args.apply:
            build(name)
            install(name)
