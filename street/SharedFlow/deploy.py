"""공동 매장 전용 Lambda, HTTPS, WSS와 기동 제한을 배포한다. 기존 운영실의 별칭은 건드리지 않는다."""
import argparse
import os
import sys
import subprocess
import tempfile
from pathlib import Path
import base64
import hashlib
import io
import json
import time
import zipfile
from infra import HERE, REGION, NAME, TAGS, account, client, check, role, table, machine, watchdog


def bundle():
    data=io.BytesIO()
    with zipfile.ZipFile(data,'w') as out:
        for name in ['edge.py','ledger.py','power.py','stream.py','meter.py','operations.py','payflow.py','city.py','citylab.py','evolve.py','partner.py']:
            path=HERE/name
            check(path.is_file() and not path.is_symlink())
            body=path.read_text(encoding='utf8').encode()
            compile(body,name,'exec')
            out.writestr(zipfile.ZipInfo(name),body,compress_type=zipfile.ZIP_DEFLATED)
        # 검증한 순수 Python JWT 배포본만 Lambda 패키지에 포함한다.
        wheel=Path(os.environ.get('STREAM_OUT',tempfile.gettempdir()))/'PyJWT-2.10.1-py3-none-any.whl'
        if not wheel.exists():
            subprocess.run([sys.executable,'-m','pip','download','--no-deps','--only-binary=:all:',
                            '--dest',str(wheel.parent),'PyJWT==2.10.1'],check=True)
        check(hashlib.sha256(wheel.read_bytes()).hexdigest()=='dcdd193e30abefd5debf142f9adfcdd2b58004e644f25406ffaebd50bd98dacb')
        with zipfile.ZipFile(wheel) as package:
            for entry in sorted(package.namelist()):
                if entry.startswith('jwt/') and entry.endswith('.py') or entry.endswith('/LICENSE'):
                    out.writestr(zipfile.ZipInfo(entry),package.read(entry),compress_type=zipfile.ZIP_DEFLATED)
    return data.getvalue()


def gateway(api,socket,NAME=NAME):
    name=NAME+('-ws' if socket else '-http')
    kind='WEBSOCKET' if socket else 'HTTP'
    found=[v for page in api.get_paginator('get_apis').paginate() for v in page['Items'] if v['Name']==name]
    check(len(found)<=1)
    opts=dict(RouteSelectionExpression='$request.body.action') if socket else dict(
        CorsConfiguration=dict(AllowOrigins=['https://ryucho7.github.io'],AllowMethods=['POST'],AllowHeaders=['content-type'],MaxAge=600))
    entry=found[0] if found else api.create_api(Name=name,ProtocolType=kind,Tags=TAGS,**opts)
    check(entry.get('Tags')==TAGS and entry['ProtocolType']==kind)
    return entry


def publish(fn,data,arn,env,NAME=NAME,fleet=False):
    digest=base64.b64encode(hashlib.sha256(data).digest()).decode()
    opts=dict(Runtime='python3.12',Handler='fleet.handler' if fleet else 'edge.handler',Timeout=40 if fleet else 12,MemorySize=384,Environment={'Variables':env},Role=arn)
    changed=False
    try:
        existing=fn.get_function(FunctionName=NAME)
        cfg=existing['Configuration']
        check(existing.get('Tags')==TAGS and cfg['Role']==arn)
        if cfg['Environment']['Variables']!=env:
            fn.update_function_configuration(FunctionName=NAME,RevisionId=cfg['RevisionId'],**opts)
            fn.get_waiter('function_updated_v2').wait(FunctionName=NAME)
            cfg=fn.get_function_configuration(FunctionName=NAME)
            changed=True
        if cfg['CodeSha256']!=digest:
            fn.update_function_code(FunctionName=NAME,ZipFile=data,RevisionId=cfg['RevisionId'])
            changed=True
    except fn.exceptions.ResourceNotFoundException:
        for n in range(10):
            try:
                fn.create_function(FunctionName=NAME,Code={'ZipFile':data},Tags=TAGS,**opts)
                changed=True
                break
            except fn.exceptions.InvalidParameterValueException as error:
                if 'cannot be assumed' not in str(error) or n==9:
                    raise
                time.sleep(3)
    fn.get_waiter('function_active_v2').wait(FunctionName=NAME)
    fn.get_waiter('function_updated_v2').wait(FunctionName=NAME)
    cfg=fn.get_function_configuration(FunctionName=NAME)
    check(cfg['CodeSha256']==digest)
    versions=fn.list_versions_by_function(FunctionName=NAME)['Versions']
    last=versions[-1]
    if changed or not last['Version'].isdigit() or last['CodeSha256']!=digest:
        version=fn.publish_version(FunctionName=NAME,CodeSha256=digest,RevisionId=cfg['RevisionId'])['Version']
    else:
        version=last['Version']
    fn.get_waiter('function_active_v2').wait(FunctionName=NAME,Qualifier=version)
    probe=dict(requestContext=dict(routeKey='POST /square/v1'),headers={'origin':'https://ryucho7.github.io','content-type':'application/json'},
               body=json.dumps(dict(op='state',key='0'*64,monitor=True)))
    if fleet:
        probe.update(routeKey='POST /fleet/v1',body=json.dumps(dict(op='view')))
    result=fn.invoke(FunctionName=NAME,Qualifier=version,Payload=json.dumps(probe).encode())
    reply=json.load(result['Payload'])
    check(reply.get('statusCode')==200 and ('nodes' if fleet else 'machine') in json.loads(reply['body']),'비공개 장부 검증 실패')
    print('공동 매장 버전 검증',version,flush=True)
    try:
        alias=fn.get_alias(FunctionName=NAME,Name='live')
        if alias['FunctionVersion']!=version:
            print('이전 버전',alias['FunctionVersion'],flush=True)
            alias=fn.update_alias(FunctionName=NAME,Name='live',FunctionVersion=version,RevisionId=alias['RevisionId'])
    except fn.exceptions.ResourceNotFoundException:
        alias=fn.create_alias(FunctionName=NAME,Name='live',FunctionVersion=version)
    return alias['AliasArn']


def attach(api,fn,acct,gw,alias,socket,NAME=NAME,path='/square/v1'):
    aid=gw['ApiId']
    stage='live' if socket else '$default'
    uri='arn:aws:apigateway:'+REGION+':lambda:path/2015-03-31/functions/'+alias+'/invocations' if socket else alias
    opts=dict(IntegrationMethod='POST') if socket else dict(PayloadFormatVersion='2.0')
    targets=api.get_integrations(ApiId=aid)['Items']
    check(len(targets)<=1)
    target=targets[0] if targets else api.create_integration(ApiId=aid,IntegrationUri=uri,IntegrationType='AWS_PROXY',TimeoutInMillis=13000,**opts)
    check(target['IntegrationUri']==uri)
    source='arn:aws:execute-api:'+REGION+':'+acct+':'+aid+('/live/*' if socket else '/*/POST'+path)
    sid='Square'+aid
    try:
        fn.add_permission(FunctionName=NAME,Qualifier='live',StatementId=sid,Action='lambda:InvokeFunction',
                          Principal='apigateway.amazonaws.com',SourceArn=source)
    except fn.exceptions.ResourceConflictException:
        statements=json.loads(fn.get_policy(FunctionName=NAME,Qualifier='live')['Policy'])['Statement']
        check(any(s['Sid']==sid and source in json.dumps(s['Condition']) for s in statements))
    routes={r['RouteKey']:r for r in api.get_routes(ApiId=aid)['Items']}
    endpoint='integrations/'+target['IntegrationId']
    for route in (['$connect','$default','$disconnect'] if socket else ['POST '+path]):
        if route in routes:
            check(routes[route]['Target']==endpoint)
        else:
            api.create_route(ApiId=aid,RouteKey=route,Target=endpoint,AuthorizationType='NONE')
    if not api.get_stages(ApiId=aid)['Items']:
        deploy=dict(DeploymentId=api.create_deployment(ApiId=aid)['DeploymentId']) if socket else dict(AutoDeploy=True)
        api.create_stage(ApiId=aid,StageName=stage,DefaultRouteSettings=dict(ThrottlingBurstLimit=20 if path=='/fleet/v1' else 65,ThrottlingRateLimit=8 if path=='/fleet/v1' else 30),
                         Tags=TAGS,**deploy)


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('--apply',action='store_true')
    data=bundle()
    if not parser.parse_args().apply:
        print('패키지 바이트',len(data))
        return
    acct=account()
    info=table()
    watch,queue=watchdog()
    instance=machine(info)
    api,fn=client('apigatewayv2'),client('lambda')
    ws,http=gateway(api,True),gateway(api,False)
    callback='https://'+ws['ApiId']+'.execute-api.'+REGION+'.amazonaws.com/live'
    def allow(actions,resource,**other):
        return dict(Effect='Allow',Action=actions,Resource=resource,**other)
    from stream_infra import locate, PROJECT
    worker=locate()
    rules=[
        allow(['dynamodb:GetItem','dynamodb:PutItem'],info['TableArn']),
        allow('execute-api:ManageConnections','arn:aws:execute-api:'+REGION+':'+acct+':'+ws['ApiId']+'/live/POST/@connections/*'),
        allow(['sqs:SendMessage','sqs:GetQueueAttributes','sqs:ReceiveMessage','sqs:DeleteMessage'],queue),
        allow(['ec2:DescribeInstances','freetier:GetAccountPlanState'],'*'),
        allow(['ec2:StartInstances','ec2:StopInstances'],'arn:aws:ec2:'+REGION+':'+acct+':instance/'+instance,
              Condition={'StringEquals':{'ec2:ResourceTag/Project':NAME}})]
    env=dict(NOTIFY=callback,TABLE=info['TableName'],ANALYZER=instance,GUARD=watch,WATCH_ARN=queue)
    # 46단계 배포 이후의 시작은 기존 분석기 두 대도 통합 예산을 통과해야 한다.
    import meter
    if meter.read(client('dynamodb'),info['TableName'],meter.KEY):
        env['FLEET_METER']='1'
    if worker:
        rules.append(allow(['ec2:StartInstances','ec2:StopInstances'],'arn:aws:ec2:'+REGION+':'+acct+':instance/'+worker,
                     Condition={'StringEquals':{'ec2:ResourceTag/Project':PROJECT}}))
        env['STREAM_SERVER']=worker
    arn=role(NAME+'-edge','lambda',rules)
    alias=publish(fn,data,arn,env)
    if not fn.list_event_source_mappings(EventSourceArn=queue,FunctionName=alias)['EventSourceMappings']:
        fn.create_event_source_mapping(EventSourceArn=queue,FunctionName=alias,BatchSize=1,Enabled=True)
    for _ in range(30):
        mappings=fn.list_event_source_mappings(EventSourceArn=queue,FunctionName=alias)['EventSourceMappings']
        if len(mappings)==1 and mappings[0]['State']=='Enabled':
            break
        time.sleep(2)
    else:
        raise RuntimeError('자동 정지 큐 연결 확인 필요')
    attach(api,fn,acct,ws,alias,True)
    attach(api,fn,acct,http,alias,False)
    print('HTTP',http['ApiEndpoint']+'/square/v1')
    print('WS',callback.replace('https://','wss://'))


if __name__=='__main__':
    main()
