"""개인 실습 계정의 운영실 전용 리소스만 관리한다. 기존 상점가 함수와 테이블은 변경하지 않는다."""
import argparse
import base64
import hashlib
import io
import json
from pathlib import Path
import zipfile

import boto3
from botocore.config import Config

HERE = Path(__file__).resolve().parent
NAME = "ryucho7-street-operations"
TAG = {"Key": "Project", "Value": NAME}
REGION = "ap-southeast-2"


def package():
    # 시험 파일이나 개발 환경 설정은 패키지에 넣지 않는다.
    repos = HERE.parents[3]
    files = [HERE/"edge.py", HERE/"engine.py", repos/"KitchenFlow/src/kitchen.py", repos/"DispatchFlow/src/dispatch.py"]
    blob = io.BytesIO()
    with zipfile.ZipFile(blob, "w") as archive:
        for f in files:
            if not f.is_file() or f.is_symlink():
                raise ValueError("배포 원본 확인 필요")
            data = f.read_text(encoding="utf8").encode()
            compile(data, f.name, "exec")
            archive.writestr(zipfile.ZipInfo(f.name), data, compress_type=zipfile.ZIP_DEFLATED)
    return blob.getvalue()


def main():
    import time
    parser = argparse.ArgumentParser()
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args()
    data = package()
    digest = base64.b64encode(hashlib.sha256(data).digest()).decode()
    print("운영실 빌드", len(data), digest, flush=True)
    if not args.apply:
        return
    session = boto3.Session(profile_name="ryucho7-lab", region_name=REGION)
    def client(name):
        return session.client(name, config=Config(ignore_configured_endpoint_urls=True, retries={"total_max_attempts":1}))
    parent = "ryucho7-flow-lab-07"
    identity = client("sts").get_caller_identity()
    if identity["Arn"].endswith(":root") or {"Key":"Project","Value":parent} not in client("cloudformation").describe_stacks(StackName=parent)["Stacks"][0]["Tags"]:
        raise ValueError("개인 실습 계정 확인 필요")
    db, iam, fn, api = [client(s) for s in ("dynamodb","iam","lambda","apigatewayv2")]
    def check(yes):
        if not yes:
            raise ValueError("기존 리소스 소유와 배포 상태 확인 필요")
    table = NAME+"-rooms"
    role = NAME+"-runtime"
    tags = {"Project":NAME}
    try:
        info = db.describe_table(TableName=table)["Table"]
    except db.exceptions.ResourceNotFoundException:
        db.create_table(TableName=table, BillingMode="PAY_PER_REQUEST", Tags=[TAG],
                        AttributeDefinitions=[dict(AttributeName="id",AttributeType="S")],
                        KeySchema=[dict(AttributeName="id",KeyType="HASH")])
        db.get_waiter("table_exists").wait(TableName=table,WaiterConfig={"Delay":2,"MaxAttempts":45})
        info = db.describe_table(TableName=table)["Table"]
    check(TAG in db.list_tags_of_resource(ResourceArn=info["TableArn"])["Tags"])
    ttl = db.describe_time_to_live(TableName=table)["TimeToLiveDescription"]
    if ttl["TimeToLiveStatus"] == "DISABLED":
        db.update_time_to_live(TableName=table, TimeToLiveSpecification=dict(Enabled=True,AttributeName="ttl"))
    else:
        check(ttl.get("AttributeName")=="ttl" and ttl["TimeToLiveStatus"] in ("ENABLED","ENABLING"))
    print("전용 장부 확인",flush=True)
    trust = {"Version":"2012-10-17","Statement":[dict(Effect="Allow",Principal={"Service":"lambda.amazonaws.com"},Action="sts:AssumeRole")]}
    try:
        runtime = iam.get_role(RoleName=role)["Role"]
        check(TAG in runtime.get("Tags",[]) and runtime["AssumeRolePolicyDocument"]==trust)
    except iam.exceptions.NoSuchEntityException:
        runtime = iam.create_role(RoleName=role,Tags=[TAG],AssumeRolePolicyDocument=json.dumps(trust))["Role"]
    # 전용 테이블의 단건 읽기와 조건부 저장만 허용한다.
    policy = {"Version":"2012-10-17","Statement":[dict(Effect="Allow",Action=["dynamodb:GetItem","dynamodb:PutItem"],Resource=info["TableArn"])]}
    iam.put_role_policy(RoleName=role,PolicyName="OwnRoom",PolicyDocument=json.dumps(policy))
    try:
        stored = fn.get_function(FunctionName=NAME)
        cfg = stored["Configuration"]
        check(stored.get("Tags",{}).get("Project")==NAME and cfg["Role"]==runtime["Arn"] and
              cfg["Environment"]["Variables"]=={"ROOMS":table} and cfg["Handler"]=="edge.handler")
        if cfg["CodeSha256"] != digest:
            fn.update_function_code(FunctionName=NAME,ZipFile=data,RevisionId=cfg["RevisionId"])
    except fn.exceptions.ResourceNotFoundException:
        for i in range(10):
            try:
                fn.create_function(FunctionName=NAME,Runtime="python3.12",Role=runtime["Arn"],Handler="edge.handler",
                                   Code={"ZipFile":data},Timeout=6,MemorySize=256,Tags=tags,Environment={"Variables":{"ROOMS":table}})
                break
            except fn.exceptions.InvalidParameterValueException as e:
                if "cannot be assumed" not in str(e) or i==9:
                    raise
                time.sleep(3)
    fn.get_waiter("function_active_v2").wait(FunctionName=NAME)
    fn.get_waiter("function_updated_v2").wait(FunctionName=NAME)
    config = fn.get_function_configuration(FunctionName=NAME)
    check(config["CodeSha256"]==digest)
    versions = fn.list_versions_by_function(FunctionName=NAME)["Versions"]
    version = next((v["Version"] for v in reversed(versions) if v["CodeSha256"]==digest and v["Version"].isdigit()),None)
    if version is None:
        version = fn.publish_version(FunctionName=NAME,CodeSha256=digest,RevisionId=config["RevisionId"])["Version"]
    fn.get_waiter("function_active_v2").wait(FunctionName=NAME, Qualifier=version)
    # 새 버전이 직접 장부를 쓰고 읽을 수 있는지 확인한 뒤에만 공개 별칭을 전환한다.
    def probe(**body):
        event = dict(routeKey="POST /operations/v1",headers={"origin":"https://ryucho7.github.io","content-type":"application/json"},
                     body=json.dumps(body))
        result = fn.invoke(FunctionName=NAME,Qualifier=version,Payload=json.dumps(event).encode())
        data = json.load(result["Payload"])
        check(data.get("statusCode")==200)
        return json.loads(data["body"])
    room = probe(op="open")
    check(len(probe(op="state",secret=room["secret"])["shops"])==2)
    print("비공개 Lambda 검증",version,flush=True)
    try:
        live = fn.get_alias(FunctionName=NAME,Name="live")
        if live["FunctionVersion"] != version:
            print("이전 버전",live["FunctionVersion"],flush=True)
            live = fn.update_alias(FunctionName=NAME,Name="live",FunctionVersion=version,RevisionId=live["RevisionId"])
    except fn.exceptions.ResourceNotFoundException:
        live = fn.create_alias(FunctionName=NAME,Name="live",FunctionVersion=version)
    cors = dict(AllowOrigins=["https://ryucho7.github.io"],AllowMethods=["POST"],AllowHeaders=["content-type"],MaxAge=600)
    matches = [v for page in api.get_paginator("get_apis").paginate() for v in page["Items"] if v["Name"]==NAME]
    check(len(matches)<=1)
    gateway = matches[0] if matches else api.create_api(Name=NAME,ProtocolType="HTTP",CorsConfiguration=cors,Tags=tags)
    check(gateway.get("Tags",{}).get("Project")==NAME and gateway.get("CorsConfiguration")==cors)
    aid = gateway["ApiId"]
    routes = api.get_routes(ApiId=aid)["Items"]
    integrations = api.get_integrations(ApiId=aid)["Items"]
    check(len(integrations)<=1 and len(routes)<=1)
    target = integrations[0] if integrations else api.create_integration(ApiId=aid,IntegrationType="AWS_PROXY",
            IntegrationUri=live["AliasArn"],PayloadFormatVersion="2.0",TimeoutInMillis=7000)
    check(target["IntegrationUri"]==live["AliasArn"])
    sid = "OnlyOperations"+aid
    source = "arn:aws:execute-api:"+REGION+":"+identity["Account"]+":"+aid+"/*/POST/operations/v1"
    try:
        fn.add_permission(FunctionName=NAME,Qualifier="live",StatementId=sid,Action="lambda:InvokeFunction",
                          Principal="apigateway.amazonaws.com",SourceArn=source)
    except fn.exceptions.ResourceConflictException:
        statements = json.loads(fn.get_policy(FunctionName=NAME,Qualifier="live")["Policy"])["Statement"]
        check(any(s["Sid"]==sid and source in json.dumps(s["Condition"]) for s in statements))
    endpoint = "integrations/"+target["IntegrationId"]
    if routes:
        check(routes[0]["RouteKey"]=="POST /operations/v1" and routes[0]["Target"]==endpoint)
    else:
        api.create_route(ApiId=aid,RouteKey="POST /operations/v1",Target=endpoint)
    if not api.get_stages(ApiId=aid)["Items"]:
        api.create_stage(ApiId=aid,StageName="$default", AutoDeploy=True,
                         DefaultRouteSettings=dict(ThrottlingBurstLimit=20,ThrottlingRateLimit=10),Tags=tags)
    print("체험 API",gateway["ApiEndpoint"]+"/operations/v1")


if __name__ == "__main__":
    main()
