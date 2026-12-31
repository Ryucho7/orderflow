"""59단계. 감시 주기로만 승인된 대상의 지표를 모은다. 브라우저 입력을 관제 명령으로 변환하지 않는다."""
import json
import os
from datetime import datetime,timezone,timedelta
from concurrent.futures import ThreadPoolExecutor

DOC='ryucho7-fleet46-memory'
# 호스트에 파일을 저장하지 않는다. 쉘 매개변수나 로그를 전달하지 않는 고정 문서다.
DOCUMENT={'schemaVersion':'2.2','description':'Read total and available memory in KiB only',
          'mainSteps':[dict(action='aws:runShellScript',name='readMemory',
             inputs={'timeoutSeconds':'15','runCommand':["awk '/^MemTotal:/{t=$2} /^MemAvailable:/{a=$2} END{if(t>0&&a>0)print t,a;else exit 1}' /proc/meminfo"]})]}


def collect(f,states,now):
    """실습실 접속 중에만 CloudWatch와 메모리 읽기를 갱신한다. 실패한 지표는 누락으로 둔다."""
    old=f.read('ops:metrics')
    if now-f.read('ops:watch').get('at',0)>360000 or now-old.get('at',0)<285000:
        return
    nodes={a:i for a,i in f.HOSTS.items() if states[a]=='running'}
    ssm=f.boto3.client('ssm',config=f.CFG)
    cw=f.boto3.client('cloudwatch',config=f.CFG)
    apis=json.loads(os.environ['PUBLIC_APIS'])
    end=datetime.fromtimestamp(now/1000,timezone.utc).replace(second=0,microsecond=0)
    tasks=[]
    for a,i in nodes.items():
        tasks.append((a,'EC2','CPUUtilization','InstanceId',i,'Average'))
    for a,i in apis.items():
        for metric in ['Count','4xx','5xx','Latency']:
            tasks.append((a,'ApiGateway',metric,'ApiId',i,'Average' if metric=='Latency' else 'Sum'))
    def query(t):
        a,service,metric,dim,value,stat=t
        try:
            cpu=service=='EC2'
            points=cw.get_metric_statistics(Namespace='AWS/'+service,MetricName=metric,
                     Dimensions=[dict(Name=dim,Value=value)],Statistics=[stat],Period=300,
                     StartTime=end-timedelta(minutes=10 if cpu else 5),EndTime=end)['Datapoints']
            if points:
                latest=max(points,key=lambda p:p['Timestamp'])
                return a,metric,round(latest[stat],2),int(latest['Timestamp'].timestamp()*1000)
        except Exception:
            pass
        return None
    commands={}
    for a,i in nodes.items():
        if a in f.PRIMARY:
            try:
                commands[a]=ssm.send_command(DocumentName=DOC,DocumentVersion='1',InstanceIds=[i],TimeoutSeconds=30)['Command']['CommandId']
            except Exception:
                continue
    result=dict(at=now,api={},hosts={})
    with ThreadPoolExecutor(5) as pool:
        for entry in pool.map(query,tasks):
            if entry:
                a,metric,value,at=entry
                if metric=='CPUUtilization':
                    result['hosts'][a]=dict(cpu=value,cpuAt=at)
                else:
                    result['api'].setdefault(a,{})[metric]=value
    if commands:
        f.time.sleep(2)
    for a,ident in commands.items():
        try:
            response=ssm.get_command_invocation(CommandId=ident,InstanceId=nodes[a])
            if response['Status']=='Success':
                total,free=map(int,response['StandardOutputContent'].split())
                if 0<free<=total:
                    result['hosts'].setdefault(a,{})['mem']=round(100*(1-free/total))
        except Exception:
            continue
    f.save('ops:metrics',old,result)
