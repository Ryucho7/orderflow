"""개인 계정 시드니 리전의 전용 실습 스택 한 개만 관리한다."""
import argparse
from concurrent.futures import ThreadPoolExecutor
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import time

import boto3
from botocore.config import Config
from botocore.exceptions import BotoCoreError, ClientError

from package import HERE, sha

REGION = "ap-southeast-2"
PROFILE = "ryucho7-lab"
STACK = "ryucho7-flow-lab-07"
MARK = {"Key": "Project", "Value": STACK}
TEMPLATE = HERE / "lab.yaml"
CI_STACK = "ryucho7-flow-delivery-12"


def personal_session(suffix):
    """기본 계정, 회사 프로필, 다른 리전으로 자동 전환하지 않는다."""
    if not re.fullmatch(r"[0-9]{4}", suffix):
        raise ValueError("개인 AWS 계정 ID 끝 네 자리를 확인하세요.")
    session = boto3.Session(profile_name=PROFILE, region_name=REGION)
    sts = client(session, "sts")
    identity = sts.get_caller_identity()
    if not identity["Account"].endswith(suffix) or identity["Arn"].endswith(":root"):
        raise ValueError("개인 계정 끝자리와 루트가 아닌 실습 권한을 확인하세요.")
    print("개인 계정 끝자리", suffix, REGION, flush=True)
    return session


def client(session, name):
    # 사용자 지정 엔드포인트로 인증 정보나 패키지를 보내지 않는다.
    return session.client(name, config=Config(ignore_configured_endpoint_urls=True))


def current(cfn):
    """같은 이름의 기존 스택도 소유 태그를 확인하기 전에는 변경하지 않는다."""
    try:
        result = cfn.describe_stacks(StackName=STACK)["Stacks"][0]
    except ClientError as err:
        error = err.response["Error"]
        if error["Code"] == "ValidationError" and "does not exist" in error["Message"]:
            return None
        raise
    if MARK not in result.get("Tags", []):
        raise ValueError("같은 이름의 다른 스택이 있습니다.")
    return result


def create(cfn, bundle):
    """한 번만 생성하고 재시도 시 기존 스택 교체를 거부한다."""
    template = TEMPLATE.read_text(encoding="utf-8")
    digest = sha(bundle)
    cfn.validate_template(TemplateBody=template)
    request = cfn.create_stack(
        StackName=STACK, TemplateBody=template, Tags=[MARK],
        Parameters=[{"ParameterKey": "ReleaseHash", "ParameterValue": digest}],
        Capabilities=["CAPABILITY_IAM"], OnFailure="ROLLBACK", TimeoutInMinutes=25)
    print("스택 생성 요청 완료. 앱 상태는 아직 확인 전입니다.", flush=True)
    # 같은 이름으로 다시 생성한 스택과 구별하기 위해 이번 생성의 고유 ID로 기다린다.
    cfn.get_waiter("stack_create_complete").wait(
        StackName=request["StackId"], WaiterConfig={"Delay": 10, "MaxAttempts": 155})
    result = current(cfn)
    if not result or result["StackId"] != request["StackId"]:
        raise ValueError("생성 요청과 현재 스택이 다릅니다.")
    return result


def outputs(stack):
    if not stack or stack["StackStatus"] not in {"CREATE_COMPLETE", "UPDATE_COMPLETE"}:
        raise ValueError("스택이 CREATE_COMPLETE 상태인지 확인하세요.")
    return {p["OutputKey"]: p["OutputValue"] for p in stack["Outputs"]}


def upload(session, values, bundle):
    """긴 전송은 8MiB 단위로 분할하고, 완료 시 한 번만 객체로 공개한다."""
    if sha(bundle) != values["Digest"]:
        raise ValueError("스택에 지정된 패키지와 해시가 다릅니다.")
    s3 = session.client("s3", config=Config(ignore_configured_endpoint_urls=True, max_pool_connections=16))
    target = {"Bucket": values["Bucket"], "Key": "release.tar"}
    # HEAD로 같은 키를 먼저 확인한다. 조회 권한 오류는 파일 부재로 간주하지 않는다.
    try:
        s3.head_object(**target)
    except ClientError as err:
        if err.response["Error"]["Code"] not in ("404", "NoSuchKey"):
            raise
    else:
        raise ValueError("기존 배포 파일이 있습니다. 상태부터 확인하세요.")
    size = 8 * 1024 * 1024
    count = (bundle.stat().st_size + size - 1) // size
    transfer = s3.create_multipart_upload(**target, ServerSideEncryption="AES256")
    request = {**target, "UploadId": transfer["UploadId"]}

    def send(index):
        # 스레드가 같은 파일 커서를 공유하지 않게 각 구간을 독립적으로 읽는다.
        with bundle.open("rb") as src:
            src.seek(index * size)
            data = src.read(size)
        response = s3.upload_part(**request, PartNumber=index + 1, Body=data)
        return {"ETag": response["ETag"], "PartNumber": index + 1}

    parts = []
    try:
        with ThreadPoolExecutor(max_workers=12) as pool:
            for part in pool.map(send, range(count)):
                parts.append(part)
                if len(parts) % 8 == 0 or len(parts) == count:
                    print("S3 전송 구간", len(parts), "/", count, flush=True)
    except Exception:
        s3.abort_multipart_upload(**request)
        raise
    # 완료 응답이 소실되면 버킷부터 확인한다. 기존 객체를 교체하는 요청은 허용하지 않는다.
    s3.complete_multipart_upload(**request, MultipartUpload={"Parts": parts}, IfNoneMatch="*")
    print("비공개 버킷 업로드 완료. EC2에서 해시 확인과 컨테이너 시작을 기다립니다.", flush=True)


def verify(ssm, instance):
    """최초 부팅 대기 후 읽기 전용 검증을 한 번만 요청한다. 응답 유실 시 명령을 재발행하지 않는다."""
    for _ in range(60):
        nodes = ssm.describe_instance_information(Filters=[{"Key": "InstanceIds", "Values": [instance]}])
        if any(node["PingStatus"] == "Online" for node in nodes["InstanceInformationList"]):
            break
        time.sleep(10)
    else:
        raise RuntimeError("SSM 연결 대기 시간 초과. 스택 상태를 확인하세요.")
    script = ("cd /opt/flow || exit 2; for i in $(seq 1 120); do "
              "if test -f ready; then exec bash verify.sh; fi; sleep 10; done; exit 3")
    command = ssm.send_command(InstanceIds=[instance], DocumentName="AWS-RunShellScript",
                               Parameters={"commands": [script], "executionTimeout": ["1260"]})["Command"]
    for _ in range(135):
        try:
            response = ssm.get_command_invocation(CommandId=command["CommandId"], InstanceId=instance)
        except ssm.exceptions.InvocationDoesNotExist:
            time.sleep(10)
            continue
        state = response["Status"]
        if state == "Success" and response["StandardOutputContent"].strip() == "ORDERS_OK SETTLEMENT_OK":
            print("EC2 검증 성공. 인증 매출 조회와 정산 101만 건, 94억 7천만 원을 확인했습니다.")
            return
        if state not in {"Pending", "InProgress", "Delayed"}:
            raise RuntimeError("EC2 점검 결과 확인 필요 " + state)
        time.sleep(10)
    raise RuntimeError("점검 결과 미확정. Run Command 이력을 확인하세요.")


def tunnel(ssm, instance, service):
    """AWS 공식 플러그인에는 세션 토큰을 환경으로 넘기고 명령행이나 디스크에 기록하지 않는다."""
    plugin = shutil.which("session-manager-plugin")
    if not plugin:
        raise ValueError("Session Manager 플러그인이 필요합니다.")
    remote, local = (18160, 38160) if service == "dashboard" else (18081, 38081)
    args = {"Target": instance, "DocumentName": "AWS-StartPortForwardingSession",
            "Parameters": {"portNumber": [str(remote)], "localPortNumber": [str(local)]}}
    response = ssm.start_session(**args)
    env_key = "AWS_SSM_START_SESSION_RESPONSE"
    payload = {key: response[key] for key in ("SessionId", "StreamUrl", "TokenValue")}
    try:
        subprocess.run([plugin, env_key, REGION, "StartSession", PROFILE, json.dumps(args), ssm.meta.endpoint_url],
                       env={**os.environ, env_key: json.dumps(payload)}, check=True)
    finally:
        ssm.terminate_session(SessionId=response["SessionId"])


def check_delivery_removed(cfn, s3, bucket):
    """자동 배포가 살아 있거나 만료 전 파일이 있으면 EC2 삭제 전에 멈춘다."""
    # 체험 중계 함수의 네트워크가 아직 연결된 상태에서 07 서버부터 지우지 않는다.
    try:
        cfn.describe_stacks(StackName="ryucho7-flow-play-13")
    except ClientError as err:
        error = err.response["Error"]
        if error["Code"] != "ValidationError" or "does not exist" not in error["Message"]:
            raise
    else:
        raise ValueError("체험 API와 모니터링 스택을 먼저 확인하세요.")
    try:
        cfn.describe_stacks(StackName=CI_STACK)
    except ClientError as err:
        error = err.response["Error"]
        if error["Code"] != "ValidationError" or "does not exist" not in error["Message"]:
            raise
    else:
        raise ValueError("12-2 배포 스택을 먼저 정리하세요. 기존 서버는 그대로 유지합니다.")
    if bucket:
        for prefix in ("apps/", "results/"):
            if s3.list_objects_v2(Bucket=bucket, Prefix=prefix, MaxKeys=1).get("Contents"):
                raise ValueError("배포 객체가 아직 남았습니다. S3 수명 주기 만료 후 확인하세요.")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=["status", "create", "upload", "check", "dashboard", "orders", "destroy"])
    parser.add_argument("--suffix", required=True)
    parser.add_argument("--bundle", type=Path)
    parser.add_argument("--confirm", help="생성 또는 삭제 대상 스택명")
    args = parser.parse_args()
    if args.action in ("create", "upload", "destroy") and args.confirm != STACK:
        parser.error("대상 확인 필요 --confirm " + STACK)
    if args.action in ("create", "upload") and not (args.bundle and args.bundle.is_file()):
        parser.error("release.tar 경로가 필요합니다.")
    session = personal_session(args.suffix)
    cfn = client(session, "cloudformation")
    stack = current(cfn)
    if args.action == "status":
        print(STACK, stack["StackStatus"] if stack else "없음")
        return
    if args.action == "destroy":
        if not stack:
            raise ValueError("삭제할 실습 스택이 없습니다.")
        if stack["StackStatus"] not in {"CREATE_COMPLETE", "ROLLBACK_COMPLETE", "DELETE_FAILED"}:
            raise ValueError("작업 진행 중이거나 상태 확인이 필요합니다.")
        # 지정한 배포 파일 이외의 객체는 지우지 않는다. 추가 파일이 있으면 스택 삭제가 실패할 수 있다.
        bucket = next((x["OutputValue"] for x in stack.get("Outputs", []) if x["OutputKey"] == "Bucket"), None)
        check_delivery_removed(cfn, client(session, "s3"), bucket)
        if bucket:
            client(session, "s3").delete_object(Bucket=bucket, Key="release.tar")
        cfn.delete_stack(StackName=stack["StackId"])
        cfn.get_waiter("stack_delete_complete").wait(StackName=stack["StackId"])
        print("실습 스택 삭제 확인")
        return
    if args.action == "create":
        if stack:
            raise ValueError("기존 스택을 덮어쓰지 않습니다. status로 확인하세요.")
        stack = create(cfn, args.bundle)
    values = outputs(stack)
    if args.action in ("create", "upload"):
        upload(session, values, args.bundle)
    ssm = client(session, "ssm")
    if args.action in ("orders", "dashboard"):
        tunnel(ssm, values["Instance"], args.action)
    else:
        verify(ssm, values["Instance"])


if __name__ == "__main__":
    try:
        main()
    except ClientError as err:
        raise SystemExit(f"AWS {err.operation_name} {err.response['Error']['Code']} · 재요청 전 status 확인") from None
    except BotoCoreError as err:
        raise SystemExit(f"{type(err).__name__} · 개인 프로필 로그인과 스택 상태를 확인하세요.") from None
    except (RuntimeError, ValueError) as err:
        raise SystemExit(str(err)) from None
