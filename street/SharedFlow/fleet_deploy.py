"""개인 실습 계정만 대상으로 예산과 제어기를 먼저 설치한 다음 확인된 시각에 감시를 전환한다."""
import argparse
from datetime import datetime,timedelta,timezone
import io
import json
import time
import zipfile
from infra import HERE, REGION, NAME, SESSION, account, client, check, role, table
from deploy import attach, gateway, publish
from ledger import KST,day
import observer
import meter

FLEET='ryucho7-fleet46'
OLD='ryucho7-power19'
BUDGET=FLEET+'-monthly'
TABLE=NAME+'-data'
NAMES=dict(order='flow-lab',ticket='ticketflow',six='sixflow',square='square-compute',stream='stream-worker')
RELAYS=dict(order='flow-play-13',ticket='ticketflow',six='sixflow')
UTC=timezone.utc


def package():
    data=io.BytesIO()
    with zipfile.ZipFile(data,'w') as out:
        for name in ['fleet.py','ledger.py','meter.py','observer.py']:
            body=(HERE/name).read_bytes()
            compile(body,name,'exec')
            out.writestr(zipfile.ZipInfo(name),body,compress_type=zipfile.ZIP_DEFLATED)
    return data.getvalue()


def find():
    ec,fn=client('ec2'),client('lambda')
    rows=ec.describe_instances(Filters=[dict(Name='instance-state-name',Values=['running','pending','stopped','stopping'])])
    hosts={next((t['Value'] for t in i.get('Tags',[]) if t['Key']=='Name'),''):i
           for r in rows['Reservations'] for i in r['Instances']}
    nodes={a:hosts['ryucho7-'+v] for a,v in NAMES.items()}
    ids={a:i['InstanceId'] for a,i in nodes.items()}
    old=fn.get_function_configuration(FunctionName=OLD)['Environment']['Variables']['HOSTS'].split(',')
    check(set(old)=={ids[a] for a in RELAYS})
    funcs=[f for p in fn.get_paginator('list_functions').paginate() for f in p['Functions']]
    relays={}
    for a,v in RELAYS.items():
        relay,=[f for f in funcs if f['FunctionName'].startswith('ryucho7-'+v+'-Relay-')]
        check(relay['Environment']['Variables']['HOST']==nodes[a]['PrivateIpAddress'],'중계 대상 확인 필요 '+a)
        relays[a]=relay['FunctionArn']
    volumes=ec.describe_volumes(VolumeIds=[d['Ebs']['VolumeId'] for i in nodes.values() for d in i['BlockDeviceMappings']])['Volumes']
    check(all(v['VolumeType']=='gp3' for v in volumes) and sum(v['Size'] for v in volumes)==116)
    return ids,nodes,relays


def alerts(acct):
    """기존 소유자가 구독을 확인한 운영 메일만 재사용한다. 주소는 로그에 남기지 않는다."""
    sns=client('sns')
    topic,=[t['TopicArn'] for t in sns.list_topics()['Topics'] if ':ryucho7-flow-play-13-Alerts-' in t['TopicArn']]
    mail,=[s['Endpoint'] for s in sns.list_subscriptions_by_topic(TopicArn=topic)['Subscriptions']
           if s['Protocol']=='email' and s['SubscriptionArn'].startswith(topic+':')]
    budgets=SESSION.client('budgets',region_name='us-east-1')
    kwargs=dict(AccountId=acct,BudgetName=BUDGET)
    try:
        budgets.describe_budget(**kwargs)
    except budgets.exceptions.NotFoundException:
        target=dict(BudgetName=BUDGET,BudgetLimit=dict(Amount='23.52',Unit='USD'),TimeUnit='MONTHLY',
                    BudgetType='COST',CostTypes=dict(IncludeCredit=False,IncludeRefund=False,IncludeTax=True))
        notify=[dict(Notification=dict(NotificationType='ACTUAL',ComparisonOperator='GREATER_THAN',
                   Threshold=t,ThresholdType='PERCENTAGE'),Subscribers=[dict(SubscriptionType='EMAIL',Address=mail)])
                for t in (80,100)]
        budgets.create_budget(AccountId=acct,Budget=target,NotificationsWithSubscribers=notify)
    b=budgets.describe_budget(**kwargs)['Budget']
    check(float(b['BudgetLimit']['Amount'])==23.52 and b['BudgetLimit']['Unit']=='USD' and not b.get('CostFilters')
          and b['TimeUnit']=='MONTHLY' and not b['CostTypes']['IncludeCredit'])
    check({n['Threshold'] for n in budgets.describe_notifications_for_budget(**kwargs)['Notifications']
           if n['NotificationType']=='ACTUAL'}=={80,100})
    print('계정 월 예산 및 알림 확인',b['BudgetLimit'],b.get('CalculatedSpend',{}).get('ActualSpend'),flush=True)
    return topic


def setup(acct,ids,nodes,relays):
    topic=alerts(acct)
    info=table()
    db=client('dynamodb')
    now=int(time.time()*1000)
    if not meter.read(db,TABLE,meter.KEY):
        # 도입월에는 최초 디스크 연결 이후의 중지 시간도 포함해 보수적으로 합산한다.
        minutes={a:max(0,(now-int(i['BlockDeviceMappings'][0]['Ebs']['AttachTime'].timestamp()*1000))//60000)+34
                 for a,i in nodes.items()}
        check(meter.total(minutes)<meter.MONTH_CAP)
        db.put_item(**meter.put(TABLE,meter.KEY,{},dict(enabled=True,months={day(now)[:7]:minutes})))
    print('월 선점',meter.summary(meter.read(db,TABLE,meter.KEY),now)['reserved'],flush=True)
    arn='arn:aws:ec2:'+REGION+':'+acct+':instance/'
    def allow(action,resource):
        return dict(Effect='Allow',Action=action,Resource=resource)
    policies=[allow(['dynamodb:GetItem','dynamodb:PutItem'],info['TableArn']),
              allow(['ec2:DescribeInstances','freetier:GetAccountPlanState'],'*'),
              allow('ec2:StartInstances',[arn+ids[a] for a in RELAYS]),
              allow('ec2:StopInstances',[arn+i for i in ids.values()]),
              allow('lambda:InvokeFunction',list(relays.values())),allow('sns:Publish',topic),
              allow('budgets:ViewBudget','arn:aws:budgets::'+acct+':budget/'+BUDGET)]
    # 역할에는 지정된 메모리 조회 문서와 기존 3대만 허용한다. 일반 셸 실행 문서는 허용하지 않는다.
    ssm=client('ssm')
    try:
        ssm.create_document(Name=observer.DOC,Content=json.dumps(observer.DOCUMENT),DocumentType='Command',
                            DocumentFormat='JSON',Tags=[dict(Key='Project',Value=NAME)])
    except ssm.exceptions.DocumentAlreadyExists:
        pass
    check(json.loads(ssm.get_document(Name=observer.DOC,DocumentVersion='1',DocumentFormat='JSON')['Content'])==observer.DOCUMENT)
    policies.extend([allow('cloudwatch:GetMetricStatistics','*'),allow('ssm:GetCommandInvocation','*'),
                     allow('ssm:SendCommand',['arn:aws:ssm:'+REGION+':'+acct+':document/'+observer.DOC]
                            +[arn+ids[a] for a in RELAYS])])
    names=dict(order='ryucho7-flow-play-13',ticket='ticketflow',six='sixflow',square=NAME+'-http',fleet=FLEET+'-http')
    apis={x['Name']:x['ApiId'] for p in client('apigatewayv2').get_paginator('get_apis').paginate() for x in p['Items']}
    execution=role(FLEET+'-app','lambda',policies)
    fn=client('lambda')
    env=dict(TABLE=TABLE,MACHINES=json.dumps(ids),RELAYS=json.dumps(relays),OWNER=acct,BUDGET=BUDGET,ALERTS=topic,
             PUBLIC_APIS=json.dumps({a:apis[n] for a,n in names.items() if n in apis}))
    alias=publish(fn,package(),execution,env,FLEET,True)
    api=client('apigatewayv2')
    gw=gateway(api,False,FLEET)
    attach(api,fn,acct,gw,alias,False,FLEET,'/fleet/v1')
    role(FLEET+'-timer','scheduler',[allow('lambda:InvokeFunction',alias)])
    print(gw['ApiEndpoint']+'/fleet/v1')


def control(command,nodes):
    """기존 예약은 감시 실행을 확인한 뒤에만 해제한다. 기존 예약의 대상과 시간은 그대로 보존한다."""
    sc=client('scheduler')
    db=client('dynamodb')
    opts=dict(GroupName=OLD,Name='fleet-tick')
    now=datetime.now(KST)
    stamp=int(now.timestamp()*1000)
    fn=client('lambda')
    target=fn.get_alias(FunctionName=FLEET,Name='live')['AliasArn']
    if command=='timer':
        invoke=client('iam').get_role(RoleName=FLEET+'-timer')['Role']['Arn']
        start=now.replace(second=0,microsecond=0)+timedelta(minutes=2)
        utc=start.astimezone(UTC)
        check(utc.astimezone(KST)==start)
        print('요청 첫 실행',start.isoformat(),utc.isoformat(),flush=True)
        sc.create_schedule(**opts,ScheduleExpression='rate(1 minute)',StartDate=utc,
            ScheduleExpressionTimezone='Asia/Seoul',FlexibleTimeWindow={'Mode':'OFF'},State='ENABLED',
            Target=dict(Arn=target,RoleArn=invoke,RetryPolicy=dict(MaximumRetryAttempts=0),
                        Input=json.dumps(dict(job='tick',due='<aws.scheduler.scheduled-time>'))))
    tick=sc.get_schedule(**opts)
    first=tick['StartDate'].astimezone(KST)
    check(tick['ScheduleExpressionTimezone']=='Asia/Seoul' and tick['State']=='ENABLED' and
          tick['ScheduleExpression']=='rate(1 minute)' and tick['Target']['Arn']==target and
          tick['FlexibleTimeWindow']['Mode']=='OFF' and not tick.get('EndDate'))
    passed=(now-first)//timedelta(minutes=1)
    upcoming=first+timedelta(minutes=max(0,passed+1))
    print('저장 첫 실행',first.isoformat(),'다음 기준',upcoming.isoformat(),upcoming.astimezone(UTC).isoformat())
    if command=='timer':
        check(upcoming==first==start and tick['StartDate']==utc)
        return
    last=meter.read(db,TABLE,'fleet:last')
    print('최근 점검',last.get('due'),last.get('errors'),'청구 갱신',bool(meter.read(db,TABLE,meter.KEY).get('billAt')))
    names=('start','guard','stop')
    previous=[sc.get_schedule(Name=name,GroupName=OLD) for name in names]
    if command=='switch':
        check(0<=stamp-last.get('at',0)<150000 and last.get('errors')==0)
        check(all(s['Target']['Arn'].endswith(':function:'+OLD) for s in previous))
        for a in RELAYS:
            if nodes[a]['State']['Name']=='running' and not meter.read(db,TABLE,'fleet:'+a):
                # 이전 시간제 서버를 인수한다. 방문자가 없으면 첫 15분 뒤 종료한다.
                lease=dict(start=stamp,updated=stamp,until=stamp+900000,hard=stamp+1800000,uses=0,day=day(stamp))
                meter.commit(db,TABLE,a,stamp,33,meter.put(TABLE,'fleet:'+a,{},lease))
        supported=sc.meta.service_model.operation_model('UpdateSchedule').input_shape.members
        for old in previous:
            if old['State']=='ENABLED':
                args={k:v for k,v in old.items() if k in supported}
                args['State']='DISABLED'
                sc.update_schedule(**args)
    for name in names:
        state=sc.get_schedule(Name=name,GroupName=OLD)['State']
        print(name,state)
        if command=='switch':
            check(state=='DISABLED')


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('command',choices=['check','setup','timer','switch','admin','status'])
    parser.add_argument('--app',choices=list(RELAYS))
    parser.add_argument('--minutes',type=int)
    args=parser.parse_args()
    acct=account()
    if args.command=='admin':
        check(args.app and args.minutes and 15<=args.minutes<=240)
        result=client('lambda').invoke(FunctionName=FLEET+':live',
            Payload=json.dumps(dict(job='admin',app=args.app,minutes=args.minutes)).encode())
        data=json.load(result['Payload'])
        check(not result.get('FunctionError'),data.get('errorMessage','관리자 권한 및 예산 확인 필요'))
        print(args.app,data['state'],datetime.fromtimestamp(data['until']/1000,KST).isoformat())
        return
    ids,nodes,relays=find()
    print({a:i['State']['Name'] for a,i in nodes.items()},len(package()),flush=True)
    if args.command=='setup':
        setup(acct,ids,nodes,relays)
    elif args.command!='check':
        control(args.command,nodes)


if __name__=='__main__':
    main()
