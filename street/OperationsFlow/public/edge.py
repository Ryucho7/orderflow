"""시드니 공개 운영실. 임시 키는 요청 본문에서만 읽고 장부에는 해시만 남긴다."""
import hashlib
import json
import os
import re
import secrets
import time
import zlib
from pathlib import Path

import boto3
from botocore.config import Config
from botocore.exceptions import ClientError
import engine

ORIGIN = "https://ryucho7.github.io"
TABLE = os.environ["ROOMS"]
db = boto3.client("dynamodb", config=Config(retries={"total_max_attempts": 1}))


def response(code, result):
    return dict(statusCode=code, headers={"content-type": "application/json", "cache-control": "no-store"},
                body=json.dumps(result, ensure_ascii=False, separators=(",", ":")))


def execute(data):
    op = data.get("op")
    if op == "source" and set(data) == {"op"}:
        return {name: Path(name+".py").read_text(encoding="utf8") for name in ["engine", "kitchen", "dispatch"]}
    if op == "open" and set(data) == {"op"}:
        secret = secrets.token_hex(32)
    else:
        if op not in ("action", "state") or set(data) != ({"op","secret","command"} if op == "action" else {"op","secret"}):
            raise engine.Reject("입력을 확인하세요.", 400)
        secret = data.get("secret")
        if not isinstance(secret, str) or not re.fullmatch("[0-9a-f]{64}", secret):
            raise engine.Reject("체험 권한이 없습니다.", 403)
    key = {"id": {"S": hashlib.sha256(secret.encode()).hexdigest()}}
    # 조건부 쓰기 충돌만 새 원장에서 재계산한다. 전송 예외는 성공으로 변환하지 않는다.
    for _ in range(5):
        now = time.time_ns()//1000000
        if op == "open":
            shops, rev, expiry = engine.fresh(), 0, now//1000+7200
        else:
            row = db.get_item(TableName=TABLE, Key=key, ConsistentRead=True).get("Item")
            if not row or int(row["ttl"]["N"])*1000 <= now:
                raise engine.Reject("체험이 만료됐습니다. 새로고침하면 새 장부를 엽니다.", 410)
            rev, expiry = int(row["rev"]["N"]), int(row["ttl"]["N"])
            shops = json.loads(zlib.decompress(row["book"]["B"]))
        changed = [engine.advance(shop, now) for shop in shops]
        replay = op == "action" and engine.action(shops, data["command"], now)
        if op == "open" or (op == "action" and not replay) or any(changed):
            item = dict(key, rev={"N": str(rev+1)}, ttl={"N": str(expiry)},
                        book={"B": zlib.compress(json.dumps(shops, ensure_ascii=False).encode())})
            condition = dict(ConditionExpression="attribute_not_exists(id)") if not rev else dict(
                ConditionExpression="rev = :old AND #expiry > :now", ExpressionAttributeNames={"#expiry": "ttl"},
                ExpressionAttributeValues={":old": {"N": str(rev)}, ":now": {"N": str(int(time.time()))}})
            try:
                db.put_item(TableName=TABLE, Item=item, **condition)
            except ClientError as error:
                if error.response["Error"]["Code"] != "ConditionalCheckFailedException" or not rev:
                    raise
                continue
            rev += 1
        if op == "open":
            return dict(secret=secret, until=expiry*1000)
        if op == "action":
            return dict(accepted=True, replay=replay)
        return dict(now=now, revision=rev, until=expiry*1000, shops=[engine.view(b, now) for b in shops])
    raise engine.Reject("동시 요청 처리 중입니다. 같은 번호로 확인하세요.", 503)


def handler(event, context):
    """API Gateway의 허용 경로와 입력 크기를 확인한다. 인증 정보나 예외 원문을 반환하지 않는다."""
    headers = event.get("headers") or {}
    body = event.get("body", "")
    if headers.get("origin") != ORIGIN or event.get("routeKey") != "POST /operations/v1":
        return response(403, {})
    if event.get("isBase64Encoded") or not isinstance(body, str) or len(body.encode()) > 4096 or (
            headers.get("content-type", "").split(";")[0].lower() != "application/json"):
        return response(400, {})
    try:
        data = json.loads(body)
        if not isinstance(data, dict):
            return response(400, {})
        return response(200, execute(data))
    except engine.Reject as error:
        return response(error.status, dict(reason=str(error)))
    except (json.JSONDecodeError, RecursionError):
        return response(400, {})
    except Exception:
        return response(503, dict(reason="결과 미확정 · 같은 번호로 확인하세요."))
