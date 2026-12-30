"""상점가 전용 임시 장부와 HTTPS 입구를 기존 앱과 독립적으로 배포한다."""
from pathlib import Path
import argparse
import json
import boto3
from botocore.config import Config
from botocore.exceptions import ClientError
import spring

NAME = 'ryucho7-street-3d'
REGION = 'ap-southeast-2'
HERE = Path(__file__).resolve().parent
TAG = {'Key':'Project','Value':NAME}


def template(menu,version):
    """방별 단건 읽기·쓰기와 검증된 상점가 Spring 버전 호출만 허용한다."""
    code = menu.split('if(typeof module!==')[0] + '\n' + (HERE/'room.cjs').read_text(encoding='utf-8')
    resources = {}

    def add(name, kind, **props):
        resources[name] = {'Type':'AWS::'+kind,'Properties':props}
        return {'Ref':name}

    def arn(name):
        return {'Fn::GetAtt':[name,'Arn']}

    table=add('Rooms','DynamoDB::Table',BillingMode='PAY_PER_REQUEST',
              AttributeDefinitions=[dict(AttributeName='id',AttributeType='S')],
              KeySchema=[dict(AttributeName='id',KeyType='HASH')],
              TimeToLiveSpecification=dict(AttributeName='ttl',Enabled=True))
    add('ServiceRole','IAM::Role',AssumeRolePolicyDocument={'Version':'2012-10-17','Statement':[
        dict(Effect='Allow',Principal={'Service':'lambda.amazonaws.com'},Action='sts:AssumeRole')]},
        Policies=[dict(PolicyName='TemporaryRooms',PolicyDocument={'Version':'2012-10-17','Statement':[
            dict(Effect='Allow',Action=['dynamodb:GetItem','dynamodb:PutItem'],Resource=arn('Rooms')),
            dict(Effect='Allow',Action=['lambda:InvokeFunction'],Resource=version)]})])
    add('Guest','Lambda::Function',Runtime='nodejs22.x',Handler='index.handler',Timeout=7,
        MemorySize=256,Role=arn('ServiceRole'),Code={'ZipFile':code},
        Environment={'Variables':{'ROOMS':table,'SPRING_VERSION':version}})
    api=add('Public','ApiGatewayV2::Api',Name=NAME,ProtocolType='HTTP',
            CorsConfiguration=dict(AllowOrigins=['https://ryucho7.github.io','http://127.0.0.1:4188','http://127.0.0.1:14188'],
                                   AllowMethods=['POST'],AllowHeaders=['content-type'],MaxAge=600))
    proxy=add('Proxy','ApiGatewayV2::Integration',ApiId=api,IntegrationType='AWS_PROXY',
              IntegrationUri=arn('Guest'),PayloadFormatVersion='2.0',TimeoutInMillis=7500)
    add('Invoke','Lambda::Permission',FunctionName=arn('Guest'),Principal='apigateway.amazonaws.com',
        Action='lambda:InvokeFunction',SourceArn={'Fn::Sub':'arn:aws:execute-api:${AWS::Region}:${AWS::AccountId}:${Public}/*/POST/street/v1'})
    add('RoomRoute','ApiGatewayV2::Route',ApiId=api,RouteKey='POST /street/v1',
        Target={'Fn::Join':['',['integrations/',proxy]]})
    add('Live','ApiGatewayV2::Stage',ApiId=api,StageName='$default',AutoDeploy=True,
        DefaultRouteSettings=dict(ThrottlingBurstLimit=30,ThrottlingRateLimit=15))
    resources['Live']['DependsOn']=['RoomRoute','Invoke']
    return {'Resources':resources,'Outputs':{'Endpoint':{'Value':{'Fn::GetAtt':['Public','ApiEndpoint']}}}}


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('--apply',action='store_true')
    parser.add_argument('--menu',type=Path,default=HERE.parents[2]/'ryucho7.github.io/cafe-3d/shops.js')
    args=parser.parse_args()
    menu=args.menu.read_text(encoding='utf-8')
    if not args.apply:
        print('검토용 템플릿 크기',len(json.dumps(template(menu,'preview')).encode()))
        return
    session=boto3.Session(profile_name='ryucho7-lab',region_name=REGION)
    cfg=Config(ignore_configured_endpoint_urls=True,retries={'total_max_attempts':1})
    cfn=session.client('cloudformation',config=cfg)
    identity=session.client('sts',config=cfg).get_caller_identity()
    lab='ryucho7-flow-lab-07'
    parent=cfn.describe_stacks(StackName=lab)['Stacks'][0]
    if identity['Arn'].endswith(':root') or {'Key':'Project','Value':lab} not in parent['Tags']:
        raise ValueError('개인 실습 계정 확인 필요')
    # 기존 체험 API가 있는 개인 환경에서만 새 스택을 만든다.
    session.client('apigatewayv2',config=cfg).get_api(ApiId='gdwnnq5393')
    version=spring.release(cfn)
    spring.check(session.client('lambda',config=cfg),version)
    body=json.dumps(template(menu,version),ensure_ascii=False)
    params=dict(StackName=NAME,TemplateBody=body,Capabilities=['CAPABILITY_IAM'],Tags=[TAG])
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
            raise ValueError('기존 스택 소유 또는 상태 확인 필요')
        try:
            cfn.update_stack(**params)
            action='update'
        except ClientError as e:
            if 'No updates are to be performed' not in e.response['Error']['Message']:
                raise
            action=None
    if action:
        print('상점가 전용 스택 변경 요청 수락',action,flush=True)
        cfn.get_waiter('stack_'+action+'_complete').wait(StackName=NAME,WaiterConfig={'Delay':5,'MaxAttempts':100})
    result=cfn.describe_stacks(StackName=NAME)['Stacks'][0]
    print(result['StackStatus'],result['Outputs'][0]['OutputValue'])


if __name__=='__main__':
    main()
