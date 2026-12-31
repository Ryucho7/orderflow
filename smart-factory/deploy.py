# 공개 체험 API 전용 리소스만 다룬다. 생성 요청이 미확정이면 멈추고 다음 실행에서 소유 태그부터 다시 확인한다.
import argparse, base64, hashlib, json, time
from pathlib import Path
import boto3
from botocore.config import Config

NAME = 'ryucho7-smart-factory'
REGION = 'ap-southeast-2'
TAG = {'Project': NAME}
ORIGIN = 'https://ryucho7.github.io'
ROUTE = 'POST /smart-factory/v1'


def main():
    """사용자 데이터에 접근할 권한이 없는 별도 Lambda와 제한된 HTTP API를 배포한다."""
    parser = argparse.ArgumentParser()
    parser.add_argument('--zip', type=Path, required=True)
    parser.add_argument('--apply', action='store_true')
    args = parser.parse_args()
    code = args.zip.read_bytes()
    digest = base64.b64encode(hashlib.sha256(code).digest()).decode()
    if not args.apply:
        print('배포 후보', len(code), digest)
        return
    session = boto3.Session(profile_name='ryucho7-lab', region_name=REGION)
    def client(service):
        return session.client(service, config=Config(retries={'total_max_attempts': 1}))
    identity = client('sts').get_caller_identity()
    lab = 'ryucho7-flow-lab-07'
    parent = client('cloudformation').describe_stacks(StackName=lab)['Stacks'][0]
    if identity['Arn'].endswith(':root') or {'Key':'Project','Value':lab} not in parent['Tags']:
        raise ValueError('개인 실습 환경 확인 필요')
    iam, fn, http = map(client, ['iam','lambda','apigatewayv2'])
    role_name = NAME+'-compute'
    trust = {'Version':'2012-10-17','Statement':[dict(Effect='Allow',Principal={'Service':'lambda.amazonaws.com'},Action='sts:AssumeRole')]}
    try:
        role = iam.get_role(RoleName=role_name)['Role']
        if {'Key':'Project','Value':NAME} not in role.get('Tags',[]):
            raise ValueError('역할 소유 확인 필요')
    except iam.exceptions.NoSuchEntityException:
        role = iam.create_role(RoleName=role_name, AssumeRolePolicyDocument=json.dumps(trust),
                               Tags=[{'Key':'Project','Value':NAME}])['Role']
        print('역할 생성',flush=True)
        time.sleep(14)
    if iam.list_role_policies(RoleName=role_name)['PolicyNames'] or iam.list_attached_role_policies(RoleName=role_name)['AttachedPolicies']:
        raise ValueError('실행 역할에 추가 권한이 있습니다')
    try:
        current = fn.get_function(FunctionName=NAME)
    except fn.exceptions.ResourceNotFoundException:
        fn.create_function(FunctionName=NAME,Runtime='python3.12',Handler='runner.handler',
            Role=role['Arn'],Timeout=14,MemorySize=256,Code={'ZipFile':code},Tags=TAG)
        print('함수 생성',flush=True)
        fn.get_waiter('function_active_v2').wait(FunctionName=NAME)
        current = fn.get_function(FunctionName=NAME)
    conf = current['Configuration']
    if current.get('Tags')!=TAG or conf['Role']!=role['Arn'] or conf['State']!='Active':
        raise ValueError('함수 소유 또는 상태 확인 필요')
    if conf['CodeSha256']!=digest:
        fn.update_function_code(FunctionName=NAME,ZipFile=code,RevisionId=conf['RevisionId'])
        fn.get_waiter('function_updated_v2').wait(FunctionName=NAME)
    if fn.get_function_configuration(FunctionName=NAME)['CodeSha256']!=digest:
        raise ValueError('함수 버전 확인 필요')
    apis = [a for p in http.get_paginator('get_apis').paginate() for a in p['Items'] if a['Name']==NAME]
    if not apis:
        apis.append(http.create_api(Name=NAME,ProtocolType='HTTP',Tags=TAG,
            CorsConfiguration=dict(AllowOrigins=[ORIGIN],AllowMethods=['POST'],AllowHeaders=['content-type'],MaxAge=600)))
    if len(apis)!=1 or apis[0].get('Tags')!=TAG:
        raise ValueError('API 소유 확인 필요')
    api = apis[0]['ApiId']
    integrations = http.get_integrations(ApiId=api).get('Items',[])
    if not integrations:
        integrations.append(http.create_integration(ApiId=api,IntegrationType='AWS_PROXY',
            IntegrationUri=conf['FunctionArn'],PayloadFormatVersion='2.0',TimeoutInMillis=22500))
    if len(integrations)!=1 or integrations[0]['IntegrationUri']!=conf['FunctionArn']:
        raise ValueError('연결 대상 확인 필요')
    try:
        policy = json.loads(fn.get_policy(FunctionName=NAME)['Policy'])['Statement']
    except fn.exceptions.ResourceNotFoundException:
        policy = []
    if not policy:
        fn.add_permission(FunctionName=NAME,StatementId='FactoryInvoke',Principal='apigateway.amazonaws.com',
            Action='lambda:InvokeFunction',SourceArn=f"arn:aws:execute-api:{REGION}:{identity['Account']}:{api}/*/POST/smart-factory/v1")
    target = 'integrations/'+integrations[0]['IntegrationId']
    routes = http.get_routes(ApiId=api).get('Items',[])
    if not routes:
        routes.append(http.create_route(ApiId=api,RouteKey=ROUTE,Target=target))
    if len(routes)!=1 or routes[0]['RouteKey']!=ROUTE or routes[0]['Target']!=target:
        raise ValueError('경로 확인 필요')
    if not http.get_stages(ApiId=api).get('Items',[]):
        http.create_stage(ApiId=api,StageName='$default',AutoDeploy=True,
            DefaultRouteSettings=dict(ThrottlingBurstLimit=12,ThrottlingRateLimit=3))
    print(apis[0]['ApiEndpoint']+'/smart-factory/v1')


if __name__=='__main__':
    main()
