"""12-3과 13. 기존 시드니 서버에 체험 API 입구와 CloudWatch 조회 화면만 더한다."""
import argparse
import json
import lab

NAME = "ryucho7-flow-play-13"
ROUTES = ["POST /demo/v1/order","GET /demo/v1/order","GET /demo/v1/summary","GET /demo/v1/issues"]
# 기존 경로의 CloudFormation 식별자를 유지한다. 내부 feed는 공개하지 않는다.
ROUTES += ["GET /demo/v1/statement","POST /demo/v1/statement","POST /demo/v1/refund"]


def settings(session):
    """개인 7단계 스택의 EC2와 네트워크만 대상으로 사용한다."""
    cfn = lab.client(session,"cloudformation")
    parent = lab.current(cfn)
    host = lab.outputs(parent)["Instance"]
    vm = lab.client(session,"ec2").describe_instances(InstanceIds=[host])["Reservations"][0]["Instances"][0]
    if len(vm["SecurityGroups"]) != 1 or vm["State"]["Name"] != "running":
        raise ValueError("서버와 보안 그룹을 확인하세요.")
    return parent,vm


def template(vm):
    """경로별 제한과 사설 연결만 허용한다. EC2의 인터넷 인바운드는 만들지 않는다."""
    resources = {}
    def add(name,kind,**props):
        resources[name]={"Type":"AWS::"+kind,"Properties":props}
        return {"Ref":name}
    def arn(name):
        return {"Fn::GetAtt":[name,"Arn"]}
    host = vm["PrivateIpAddress"]
    sg=add("RelaySG","EC2::SecurityGroup",GroupDescription="Flow relay only",VpcId=vm["VpcId"],
           SecurityGroupEgress=[dict(IpProtocol="tcp",FromPort=18090,ToPort=18090,CidrIp=host+"/32")])
    add("RelayIngress","EC2::SecurityGroupIngress",GroupId=vm["SecurityGroups"][0]["GroupId"],
        SourceSecurityGroupId=sg,IpProtocol="tcp",FromPort=18090,ToPort=18090)
    # Lambda에 VPC 네트워크 연결 및 실행 로그 이외의 AWS 권한은 부여하지 않는다.
    add("RelayRole","IAM::Role",AssumeRolePolicyDocument={"Version":"2012-10-17","Statement":[
        {"Effect":"Allow","Principal":{"Service":"lambda.amazonaws.com"},"Action":"sts:AssumeRole"}]},
        ManagedPolicyArns=["arn:aws:iam::aws:policy/service-role/AWSLambdaVPCAccessExecutionRole"])
    function=add("Relay","Lambda::Function",Runtime="python3.13",Handler="index.handler",Timeout=7,
        MemorySize=192,Role=arn("RelayRole"),Code={"ZipFile":(lab.HERE/"edge.py").read_text(encoding="utf-8")},
        Environment={"Variables":{"HOST":host}},
        VpcConfig={"SubnetIds":[vm["SubnetId"]],"SecurityGroupIds":[sg]})
    add("Logs","Logs::LogGroup",LogGroupName={"Fn::Join":["",["/aws/lambda/",function]]},RetentionInDays=7)
    api=add("Public","ApiGatewayV2::Api",Name=NAME,ProtocolType="HTTP",
            CorsConfiguration={"AllowOrigins":["https://ryucho7.github.io"],"AllowMethods":["GET","POST"],
                               "AllowHeaders":["content-type","x-visit"],"MaxAge":600})
    link=add("Proxy","ApiGatewayV2::Integration",ApiId=api,IntegrationType="AWS_PROXY",IntegrationUri=arn("Relay"),
             PayloadFormatVersion="2.0",TimeoutInMillis=8000)
    add("Invoke","Lambda::Permission",FunctionName=function,Principal="apigateway.amazonaws.com",
        Action="lambda:InvokeFunction",SourceArn={"Fn::Sub":"arn:aws:execute-api:${AWS::Region}:${AWS::AccountId}:${Public}/*/*/demo/v1/*"})
    for i,route in enumerate(ROUTES):
        add(f"Route{i}","ApiGatewayV2::Route",ApiId=api,RouteKey=route,Target={"Fn::Join":["",["integrations/",link]]})
    add("Live","ApiGatewayV2::Stage",ApiId=api,StageName="$default",AutoDeploy=True,
        DefaultRouteSettings={"ThrottlingBurstLimit":6,"ThrottlingRateLimit":3},
        RouteSettings={r:{"ThrottlingBurstLimit":3,"ThrottlingRateLimit":1}
                       for r in ROUTES if r.startswith("POST ")})
    # 경로별 한도는 실제 경로가 만들어진 이후에만 지정할 수 있다.
    resources["Live"]["DependsOn"] = ["Route"+str(i) for i in range(len(ROUTES))] + ["Logs","Invoke"]
    # 구독 주소는 템플릿에 넣지 않는다. 콘솔 또는 로컬 CLI에서 별도로 본인 확인한다.
    topic=add("Alerts","SNS::Topic",DisplayName="Flow Lab")
    alarm_ids=[]
    def alarm(key,space,metric,dim,value,period=60,threshold=1):
        alarm_ids.append(key)
        add(key,"CloudWatch::Alarm",Namespace="AWS/"+space,MetricName=metric,
            AlarmActions=[topic],OKActions=[topic],
            Dimensions=[dict(Name=dim,Value=value)],Period=period,Statistic="Sum",EvaluationPeriods=1,
            ComparisonOperator="GreaterThanOrEqualToThreshold",Threshold=threshold,TreatMissingData="notBreaching")
    alarm("ServerErrors","ApiGateway","5xx","ApiId",api)
    alarm("ClientBurst","ApiGateway","4xx","ApiId",api,threshold=15)
    alarm("LambdaErrors","Lambda","Errors","FunctionName",function)
    alarm("HostHealth","EC2","StatusCheckFailed","InstanceId",vm["InstanceId"])
    # 같은 계정의 지정된 경보 네 개에만 이 주제의 서비스 간 발행을 허용한다.
    add("AlertsPolicy","SNS::TopicPolicy",Topics=[topic],PolicyDocument={
        "Version":"2012-10-17","Statement":[{
            "Effect":"Allow","Principal":{"Service":"cloudwatch.amazonaws.com"},
            "Action":"sns:Publish","Resource":topic,
            "Condition":{"StringEquals":{"aws:SourceAccount":{"Ref":"AWS::AccountId"}},
                         "ArnEquals":{"aws:SourceArn":[arn(key) for key in alarm_ids]}}
        }]})
    graphs=[]
    for i,(title,space,metrics,dim,val,stat) in enumerate([
        ("체험 요청과 오류","ApiGateway",["Count","4xx","5xx"],"ApiId","${Public}","Sum"),
        ("응답 시간 (ms)","ApiGateway",["Latency","IntegrationLatency"],"ApiId","${Public}","Average"),
        ("중계 함수","Lambda",["Invocations","Errors","Throttles"],"FunctionName","${Relay}","Sum"),
        ("서버 CPU (%)","EC2",["CPUUtilization"],"InstanceId",vm["InstanceId"],"Average")]):
        graphs.append(dict(type="metric",x=12*(i%2),y=6*(i//2),width=12,height=6,properties=dict(
            title=title,region=lab.REGION,period=300 if space=="EC2" else 60,stat=stat,
            metrics=[["AWS/"+space,m,dim,val] for m in metrics])))
    add("Monitor","CloudWatch::Dashboard",DashboardName=NAME,DashboardBody={"Fn::Sub":json.dumps({"widgets":graphs},ensure_ascii=False)})
    return {"Resources":resources,"Outputs":{"Url":{"Value":{"Fn::GetAtt":["Public","ApiEndpoint"]}}}}


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--suffix",required=True)
    parser.add_argument("--create",action="store_true")
    args=parser.parse_args()
    s=lab.personal_session(args.suffix)
    parent,vm=settings(s)
    cfn=lab.client(s,"cloudformation")
    # 템플릿 전송 과정에서 한글 위젯 제목이 물음표로 바뀌지 않도록 이스케이프한다.
    body=json.dumps(template(vm),ensure_ascii=True)
    cfn.validate_template(TemplateBody=body)
    if args.create:
        cfn.create_stack(StackName=NAME,TemplateBody=body,Capabilities=["CAPABILITY_IAM"],
            Tags=[{"Key":"Parent","Value":parent["StackId"]}],OnFailure="ROLLBACK")
    print("생성 요청 완료" if args.create else "템플릿 확인 완료")


if __name__=="__main__":
    main()
