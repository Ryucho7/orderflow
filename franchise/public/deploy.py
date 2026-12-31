"""개인 실습 계정의 전용 스택만 만든다. 기존 상점가와 홈페이지 권한은 변경하지 않는다."""
import argparse
import base64
import hashlib
import json
from pathlib import Path
import boto3
from botocore.config import Config
from botocore.exceptions import ClientError

NAME = 'ryucho7-flow-city'
TAG = {'Key':'Project', 'Value':NAME}
REGION = 'ap-southeast-2'
HERE = Path(__file__).resolve().parent


def template(bucket, key, digest):
    """Java에는 AWS 접근 권한을 주지 않는다. 입구에는 방 단건 조회·조건부 쓰기와 지정 버전 호출만 허용한다."""
    resources = {}
    def add(name,kind,**props):
        resources[name] = {'Type':'AWS::'+kind,'Properties':props}
        return {'Ref':name}
    def arn(name):
        return {'Fn::GetAtt':[name,'Arn']}
    trust = {'Version':'2012-10-17','Statement':[dict(Effect='Allow',Principal={'Service':'lambda.amazonaws.com'},Action='sts:AssumeRole')]}
    add('EngineRole','IAM::Role', AssumeRolePolicyDocument=trust)
    function=add('Engine','Lambda::Function', Runtime='java21', Handler='flow.CityHandler::handleRequest',
                 Role=arn('EngineRole'),Timeout=14,MemorySize=1536,Code={'S3Bucket':bucket,'S3Key':key})
    version=add('Release','Lambda::Version', FunctionName=function, CodeSha256=digest)
    table=add('Rooms','DynamoDB::Table',BillingMode='PAY_PER_REQUEST',
              AttributeDefinitions=[dict(AttributeName='id',AttributeType='S')],
              KeySchema=[dict(AttributeName='id',KeyType='HASH')],
              TimeToLiveSpecification=dict(AttributeName='ttl',Enabled=True))
    add('EdgeRole','IAM::Role',AssumeRolePolicyDocument=trust,
        Policies=[dict(PolicyName='RoomsOnly',PolicyDocument={'Version':'2012-10-17','Statement':[
          dict(Effect='Allow',Action=['dynamodb:GetItem','dynamodb:PutItem'],Resource=arn('Rooms')),
          dict(Effect='Allow',Action=['lambda:InvokeFunction'],Resource=version)]})])
    add('Edge','Lambda::Function',Runtime='python3.13',Handler='index.handler',Timeout=21,MemorySize=256,
        Role=arn('EdgeRole'),Code={'ZipFile':(HERE/'edge.py').read_text(encoding='utf-8')},
        Environment={'Variables':{'ENGINE':version,'ROOMS':table}})
    api=add('Http','ApiGatewayV2::Api',Name=NAME,ProtocolType='HTTP',
            CorsConfiguration=dict(AllowOrigins=['https://ryucho7.github.io'],AllowMethods=['POST'],
                                   AllowHeaders=['content-type'],MaxAge=600))
    proxy=add('Proxy','ApiGatewayV2::Integration',ApiId=api,IntegrationType='AWS_PROXY',
              IntegrationUri=arn('Edge'),PayloadFormatVersion='2.0',TimeoutInMillis=22500)
    add('Access','Lambda::Permission',FunctionName=arn('Edge'),Principal='apigateway.amazonaws.com',
        Action='lambda:InvokeFunction',SourceArn={'Fn::Sub':'arn:aws:execute-api:${AWS::Region}:${AWS::AccountId}:${Http}/*/POST/city/v1'})
    add('Route','ApiGatewayV2::Route',ApiId=api,RouteKey='POST /city/v1',Target={'Fn::Join':['',['integrations/',proxy]]})
    add('Live','ApiGatewayV2::Stage',ApiId=api,StageName='$default',AutoDeploy=True,
        DefaultRouteSettings=dict(ThrottlingBurstLimit=12,ThrottlingRateLimit=6))
    resources['Live']['DependsOn']=['Route','Access']
    return {'Resources':resources,'Outputs':{'Endpoint':{'Value':{'Fn::GetAtt':['Http','ApiEndpoint']}}}}


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('--zip',type=Path,required=True)
    parser.add_argument('--apply',action='store_true')
    args=parser.parse_args()
    binary=args.zip.read_bytes()
    sha=hashlib.sha256(binary)
    key='flow-city/java/'+sha.hexdigest()+'.zip'
    digest=base64.b64encode(sha.digest()).decode()
    if not args.apply:
        print('함수 크기',len(binary),'템플릿 크기',len(json.dumps(template('preview',key,digest))))
        return
    session=boto3.Session(profile_name='ryucho7-lab',region_name=REGION)
    def client(service):
        return session.client(service,config=Config(ignore_configured_endpoint_urls=True,retries={'total_max_attempts':1}))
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
        current=cfn.describe_stacks(StackName=NAME)['Stacks'][0]
        if TAG not in current['Tags'] or current['StackStatus'] not in ['CREATE_COMPLETE','UPDATE_COMPLETE','UPDATE_ROLLBACK_COMPLETE']:
            raise ValueError('스택 소유와 상태 확인 필요')
    except ClientError as e:
        if e.response['Error']['Code']!='ValidationError' or 'does not exist' not in str(e):
            raise
        current=None
    try:
        s3.head_object(Bucket=bucket,Key=key)
    except ClientError as e:
        if e.response['Error']['Code']!='404':
            raise
        s3.put_object(Bucket=bucket,Key=key,Body=binary,IfNoneMatch='*',ChecksumSHA256=digest)
    params=dict(StackName=NAME,TemplateBody=json.dumps(template(bucket,key,digest),ensure_ascii=False),
                Capabilities=['CAPABILITY_IAM'],Tags=[TAG])
    action='update' if current else 'create'
    try:
        getattr(cfn,action+'_stack')(**params)
        print('Flow City 변경 요청 수락',action,flush=True)
        cfn.get_waiter('stack_'+action+'_complete').wait(StackName=NAME,WaiterConfig={'Delay':5,'MaxAttempts':90})
    except ClientError as e:
        if 'No updates are to be performed' not in str(e):
            raise
    result=cfn.describe_stacks(StackName=NAME)['Stacks'][0]
    print(result['StackStatus'],result['Outputs'][0]['OutputValue']+'/city/v1')


if __name__=='__main__':
    main()
