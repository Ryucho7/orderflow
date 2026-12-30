"""07 스택을 변경하거나 다시 만들지 않고 전용 OIDC 역할과 SSM 문서를 추가한다."""
import argparse
import json
import re
import subprocess

from lab import CI_STACK, REGION, HERE, client, current, outputs, personal_session, ClientError

OWNER = "Ryucho7"
PROVIDER = "token.actions.githubusercontent.com"
# API 코드는 Gradle 브랜치에서만 배포한다. Maven 및 Pages의 main 푸시는 제외한다.
TARGETS = {"Orders": ("orderflow", "feature/14-gradle", "orders"),
           "Settlement": ("settlementflow", "main", "settlement")}


def gh(*args, data=None):
    """설정값은 표준 입력으로 전송하고 터미널에 표시하지 않는다."""
    return subprocess.check_output(["gh", *args], input=data, encoding="utf-8").strip()


def subject(repo, branch):
    """현재 저장소의 고정 소유자·저장소 ID 형식을 확인한다. 다른 형식으로 자동 완화하지 않는다."""
    path = f"repos/{OWNER}/{repo}"
    meta = json.loads(gh("api", path))
    policy = json.loads(gh("api", path + "/actions/oidc/customization/sub"))
    if (meta["full_name"] != f"{OWNER}/{repo}" or not meta["permissions"]["admin"]
            or not policy["use_default"] or not policy.get("use_immutable_subject")):
        raise ValueError("저장소 소유권 또는 OIDC subject 정책을 확인하세요.")
    return f"repo:{OWNER}@{meta['owner']['id']}/{repo}@{meta['id']}:ref:refs/heads/{branch}"


def statement(action, resource):
    return {"Effect": "Allow", "Action": action, "Resource": resource}


def command(flow, bucket):
    """공개 워크플로에서 받은 네 값은 형식 검증 후 SSM Agent 환경 변수로만 읽는다."""
    if flow not in {"orders", "settlement"} or not re.fullmatch(r"[a-z0-9.-]{3,63}", bucket):
        raise ValueError("잘못된 배포 대상")
    patterns = {"Commit": "[a-f0-9]{40}", "Digest": "[a-f0-9]{64}",
                "Sequence": "[1-9][0-9]{0,9}", "Attempt": "[1-9][0-9]{0,5}"}
    program = (HERE / "deploy.sh").read_text(encoding="utf8")
    program = program.replace("set -euo pipefail", f"set -euo pipefail\nflow='{flow}'\nbucket='{bucket}'", 1)
    return {"schemaVersion": "2.2", "description": "Deploy a verified lab " + flow + " JAR",
            "parameters": {k: {"type": "String", "allowedPattern": "^" + v + "$",
                               "interpolationType": "ENV_VAR"} for k, v in patterns.items()},
            "mainSteps": [{"action": "aws:runShellScript", "name": "release",
                           "inputs": {"timeoutSeconds": "1400", "runCommand": [program]}}]}


def template(account, values, host, subjects, reuse=False):
    """기존 EC2 역할은 JAR 읽기와 결과 쓰기만, 각 CI 역할은 자기 서비스의 반대 방향만 허용한다."""
    arn = f"arn:aws:iam::{account}:oidc-provider/{PROVIDER}"
    bucket = values["Bucket"]
    base = f"arn:aws:s3:::{bucket}"
    instance = f"arn:aws:ec2:{REGION}:{account}:instance/{values['Instance']}"
    res = {}
    result = {}
    if not reuse:
        res["GitHub"] = {"Type": "AWS::IAM::OIDCProvider", "Properties": {
            "Url": "https://" + PROVIDER, "ClientIdList": ["sts.amazonaws.com"]}}
    res["HostAccess"] = {"Type": "AWS::IAM::Policy", "Properties": {
        "Roles": [host], "PolicyName": CI_STACK, "PolicyDocument": {"Version": "2012-10-17",
        "Statement": [statement("s3:GetObject", base + "/apps/*"),
                      statement("s3:PutObject", base + "/results/*")]}}}
    for key, (_, _, flow) in TARGETS.items():
        doc = key + "Document"
        role = key + "Role"
        res[doc] = {"Type": "AWS::SSM::Document", "Properties": {
            "DocumentType": "Command", "UpdateMethod": "NewVersion",
            "Content": command(flow, bucket)}}
        trust = {"Effect": "Allow", "Principal": {"Federated": arn if reuse else {"Ref": "GitHub"}},
                 "Action": "sts:AssumeRoleWithWebIdentity",
                 "Condition": {"StringEquals": {PROVIDER + ":aud": "sts.amazonaws.com",
                                                PROVIDER + ":sub": subjects[key]}}}
        doc_arn = {"Fn::Join": ["", [f"arn:aws:ssm:{REGION}:{account}:document/", {"Ref": doc}]]}
        # 임의 셸과 다른 명령의 출력 조회 권한을 주지 않는다. 결과는 별도 S3 경로에서만 확인한다.
        policy = [statement("s3:PutObject", base + "/apps/" + flow + "/*.jar"),
                  statement("s3:GetObject", base + "/results/" + flow + "/*"),
                  statement("ssm:SendCommand", [doc_arn, instance])]
        res[role] = {"Type": "AWS::IAM::Role", "Properties": {
            "AssumeRolePolicyDocument": {"Version": "2012-10-17", "Statement": [trust]},
            "Policies": [{"PolicyName": "PublishJar", "PolicyDocument": {
                "Version": "2012-10-17", "Statement": policy}}]}}
        result[role] = {"Value": {"Fn::GetAtt": [role, "Arn"]}}
        result[doc] = {"Value": {"Ref": doc}}
    return {"Resources": res, "Outputs": result}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=["validate", "create", "connect"])
    parser.add_argument("--suffix", required=True)
    parser.add_argument("--confirm")
    args = parser.parse_args()
    if gh("api", "user", "--jq", ".login") != OWNER:
        raise ValueError("개인 GitHub 계정을 선택하세요.")
    session = personal_session(args.suffix)
    cfn, iam = client(session, "cloudformation"), client(session, "iam")
    parent = current(cfn)
    values = outputs(parent)
    account = client(session, "sts").get_caller_identity()["Account"]
    host = cfn.describe_stack_resource(StackName=parent["StackId"], LogicalResourceId="HostRole")
    provider = f"arn:aws:iam::{account}:oidc-provider/{PROVIDER}"
    reuse = any(item["Arn"] == provider for item in iam.list_open_id_connect_providers()["OpenIDConnectProviderList"])
    if reuse and "sts.amazonaws.com" not in iam.get_open_id_connect_provider(
            OpenIDConnectProviderArn=provider)["ClientIDList"]:
        raise ValueError("기존 OIDC 공급자의 audience를 확인하세요.")
    subjects = {k: subject(r, b) for k, (r, b, _) in TARGETS.items()}
    body = json.dumps(template(account, values, host["StackResourceDetail"]["PhysicalResourceId"], subjects, reuse))
    cfn.validate_template(TemplateBody=body)
    print("개인계정, 브랜치 및 템플릿 확인 완료")
    if args.action == "validate":
        return
    if args.confirm != CI_STACK:
        raise ValueError("전용 스택 이름을 확인하세요.")
    if args.action == "create":
        cfn.create_stack(StackName=CI_STACK, TemplateBody=body, Capabilities=["CAPABILITY_IAM"],
                         Tags=[{"Key": "Parent", "Value": parent["StackId"]}], OnFailure="ROLLBACK")
        print("스택 생성을 요청했습니다. 생성 완료 후 connect를 실행하세요.")
        return
    # 07 스택에서 생성한 자원과 동일한지 확인한 다음 별도의 GitHub 저장소에 한정해 연결한다.
    stack = cfn.describe_stacks(StackName=CI_STACK)["Stacks"][0]
    if (stack["StackStatus"] not in ("CREATE_COMPLETE", "UPDATE_COMPLETE") or
            {"Key": "Parent", "Value": parent["StackId"]} not in stack["Tags"]):
        raise ValueError("자동 배포 스택의 상태와 부모를 확인하세요.")
    info = outputs(stack)
    for key, (repo, _, _) in TARGETS.items():
        dest = f"{OWNER}/{repo}"
        for name, value in {"FLOW_ROLE": info[key + "Role"], "FLOW_DOCUMENT": info[key + "Document"],
                            "FLOW_BUCKET": values["Bucket"], "FLOW_INSTANCE": values["Instance"]}.items():
            gh("secret", "set", name, "--repo", dest, data=value)
        print(dest, "연결 완료")


if __name__ == "__main__":
    try:
        main()
    except ClientError as e:
        raise SystemExit(e.operation_name + " " + e.response["Error"]["Code"]) from None
