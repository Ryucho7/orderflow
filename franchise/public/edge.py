"""방별 비공개 원장과 Java 함수 사이의 유일한 공개 입구다."""
import base64
import hashlib
import json
import os
import re
import secrets
import time

import boto3
from botocore.config import Config

config = Config(retries={'total_max_attempts': 1}, connect_timeout=2, read_timeout=17)
store = boto3.client('dynamodb', config=config)
worker = boto3.client('lambda', config=config)
table = os.environ['ROOMS']
origin = 'https://ryucho7.github.io'
actions = set('open state offline online lost sell latte price stop reserve kiosk finish cancel discard transfer receive fleet canary promote fault rollback probe batch enter campaign search suggest'.split())
uuid = re.compile(r'[a-f0-9]{8}-(?:[a-f0-9]{4}-){3}[a-f0-9]{12}')
token = re.compile(r'[A-Za-z0-9_-]{43}')


def response(status, info):
    return dict(statusCode=status, headers={'content-type': 'application/json', 'cache-control': 'no-store'},
                body=json.dumps(info, ensure_ascii=False, separators=(',', ':')))


def parse(event):
    """공개 요청으로 장부, 버전, URL이나 함수 이름을 지정할 수 없게 한다."""
    headers = event.get('headers', {})
    if headers.get('origin') != origin or headers.get('content-type', '').split(';')[0] != 'application/json':
        raise PermissionError
    raw = event.get('body', '')
    if event.get('isBase64Encoded') or not isinstance(raw, str) or len(raw) > 800:
        raise ValueError
    data = json.loads(raw)
    if not isinstance(data, dict) or not all(isinstance(v, str) for v in data.values()):
        raise ValueError
    action = data.get('action')
    if action not in actions:
        raise ValueError
    expected = {'action'}
    if action != 'open':
        expected.add('room')
        if not token.fullmatch(data.get('room', '')):
            raise PermissionError
    if action not in ('open', 'state', 'probe', 'suggest'):
        expected.add('id')
        if not uuid.fullmatch(data.get('id', '')):
            raise ValueError
    target = data.get('target', '')
    if action in ('suggest','search','cancel','finish','enter','batch'):
        expected.add('target')
        if action in ('suggest','search'):
            if not re.fullmatch('[가-힣ㄱ-ㅎa-zA-Z0-9 ]{1,30}', target) or not target.strip():
                raise ValueError
        elif not uuid.fullmatch(target) and not (action in ('enter','batch') and re.fullmatch('[a-f0-9]{32}', target)):
            raise ValueError
    if set(data) != expected:
        raise ValueError
    return data


def handler(event, context):
    """수정 순번이 맞는 한 건만 커밋하고 미확정 응답을 성공으로 바꾸지 않는다."""
    try:
        request = parse(event)
    except PermissionError:
        return response(403, {'message':'허용되지 않은 요청입니다.'})
    except (ValueError, TypeError, RecursionError):
        return response(400, {'message':'요청 내용을 확인하세요.'})
    action = request['action']
    creating = action == 'open'
    secret = secrets.token_urlsafe(32) if creating else request.pop('room')
    key = {'id': {'S': hashlib.sha256(secret.encode()).hexdigest()}}
    now = int(time.time())
    expiry, revision = now+7200, 0
    try:
        if not creating:
            row = store.get_item(TableName=table, Key=key, ConsistentRead=True).get('Item')
            if not row or int(row['ttl']['N']) <= now:
                return response(410, {'message':'장부가 만료되었습니다. 새로고침해 다시 시작하세요.'})
            expiry, revision = int(row['ttl']['N']), int(row['rev']['N'])
            if revision >= 181 and action not in ('state','probe','suggest'):
                return response(429, {'message':'장부가 가득 찼습니다. 새 체험을 시작하세요.'})
            request['image'] = row['image']['S']
        result = worker.invoke(FunctionName=os.environ['ENGINE'], Payload=json.dumps(request).encode())
        if result.get('FunctionError'):
            raise RuntimeError()
        data = json.load(result['Payload'])
        if 'status' in data:
            return response(data['status'], {'message':'현재 상태와 맞지 않습니다. 재고와 처리 이력을 확인하세요.'})
        if len(data['image']) > 180000:
            return response(429, {'message':'장부 용량을 초과했습니다.'})
        if action not in ('state','probe','suggest'):
            condition = {'ConditionExpression':'attribute_not_exists(id)'} if creating else {
                'ConditionExpression':'rev = :old AND #t > :now',
                'ExpressionAttributeNames':{'#t':'ttl'},
                'ExpressionAttributeValues':{':old':{'N':str(revision)}, ':now':{'N':str(int(time.time()))}}}
            store.put_item(TableName=table,Item=dict(key, ttl={'N':str(expiry)}, rev={'N':str(revision+1)},
                           image={'S':data['image']}), **condition)
            revision += 1
        reply = dict(state=data['reply'], expires=expiry, revision=revision)
        if creating:
            reply['room'] = secret
        return response(200, reply)
    except store.exceptions.ConditionalCheckFailedException:
        return response(409, {'message':'같은 장부가 변경됐습니다. 새 상태를 확인하세요.'})
    except Exception:
        return response(503, {'message':'처리 결과를 확인하지 못했습니다. 장부를 먼저 확인하세요.'})
