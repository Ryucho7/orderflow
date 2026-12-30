"""HTTP API의 고정 경로 세 개만 VPC 안의 체험 전용 프록시에 전달한다."""
import json
import os
import re
import http.client
from urllib.parse import urlencode

ORIGIN = "https://ryucho7.github.io"
REASONS = ["NO_PAYMENT", "NO_ORDER", "DUPLICATE", "MISMATCH", "BAD_REFUND", "MATCH", "PARTIAL", "CANCELLED"]


def response(code, data):
    # 쿠키와 내부 예외를 전달하지 않는다. CORS는 API Gateway에서 적용한다.
    return {"statusCode": code, "headers": {"content-type": "application/json", "cache-control": "no-store"},
            "body": json.dumps(data, separators=(",", ":"))}


def number(value, low, high):
    if type(value) is not int or not low <= value <= high:
        raise ValueError("number")
    return value


def unique(pairs):
    # 같은 JSON 키가 두 번 오는 경우 값을 임의로 선택하지 않는다.
    if len(dict(pairs)) != len(pairs):
        raise ValueError("duplicate")
    return dict(pairs)


def request(event):
    """경로, 입력 크기, 형식을 고정한다. 외부 URL, 헤더 묶음, 자유 텍스트는 받지 않는다."""
    headers = event.get("headers", {})
    if headers.get("origin") != ORIGIN:
        raise PermissionError()
    method = event["requestContext"]["http"]["method"]
    path = event["rawPath"]
    query = event.get("queryStringParameters") or {}
    body = event.get("body") or ""
    if event.get("isBase64Encoded") or len(body) > 160 or (method == "GET" and body):
        raise ValueError()
    if path == "/demo/v1/order" and method in ("GET","POST") and not query:
        visit = headers.get("x-visit","")
        if not re.fullmatch("[0-9a-f]{64}",visit):
            raise PermissionError()
        if method == "POST":
            if headers.get("content-type","").split(";")[0] != "application/json":
                raise ValueError()
            row = json.loads(body,object_pairs_hook=unique)
            if not isinstance(row,dict) or set(row) != {"cups","id"}:
                raise ValueError()
            number(row["cups"],1,10)
            if not re.fullmatch("[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}",row["id"]):
                raise ValueError()
        return method,"/order",body,{"X-Visit":visit,"Content-Type":"application/json"}
    if path == "/demo/v1/summary" and method=="GET" and not query:
        return method,"/summary",None,{}
    if path == "/demo/v1/issues" and method=="GET" and set(query)=={"store","day","reason","page"}:
        store=number(int(query["store"]),0,3)
        day=number(int(query["day"]),0,31)
        code=number(int(query["reason"]),-1,4)
        page=number(int(query["page"]),0,2499)
        params={"store":store,"reason":"ALL" if code<0 else REASONS[code],"page":page}
        if day:
            params["day"]=f"2026-01-{day:02d}"
        return method,"/issues?"+urlencode(params),None,{}
    raise ValueError()


def project(target, data):
    """PostgreSQL의 고정 합성 자료만 정수 배열로 반환한다. 응답 필드 추가가 공개 범위를 넓히지 않는다."""
    if target=="/order":
        if type(data["created"]) is not bool:
            raise ValueError()
        return {"created":data["created"],"orders":number(data["orders"],0,20),"amount":number(data["amount"],0,700000)}
    summary = target=="/summary"
    if (summary and len(data)!=744) or (not summary and len(data)>20):
        raise ValueError()
    rows=[]
    for r in data:
        if not re.fullmatch("2026-01-[0-9]{2}",r["business_day"]):
            raise ValueError()
        day=number(int(r["business_day"][-2:]),1,31)
        store=number(r["store_id"],1,3)
        why=REASONS.index(r["reason"])
        if summary:
            rows.append([day,store,why,number(r["line_count"],0,1010000),number(r["net"],0,9470000000)])
        else:
            amounts=[None if r[k] is None else number(r[k],-100000,100000) for k in ("expected","actual")]
            rows.append([day,store,number(r["order_id"],1,1010000),*amounts,number(why,0,4)])
    return rows


def handler(event, context):
    """인증 정보나 주문 본문을 로깅하지 않는다. 쓰기 요청은 자동 재시도하지 않는다."""
    try:
        method,target,body,headers=request(event)
    except PermissionError:
        return response(403,{})
    except (KeyError,ValueError,TypeError):
        return response(400,{})
    connection=http.client.HTTPConnection(os.environ["HOST"],18090,timeout=4)
    try:
        connection.request(method,target,body,headers)
        reply=connection.getresponse()
        if reply.status!=200:
            return response(reply.status if reply.status in (400,409,429) else 503,{})
        return response(200,project(target,json.loads(reply.read(150000))))
    except (OSError,http.client.HTTPException,KeyError,ValueError,TypeError):
        return response(503,{})
    finally:
        connection.close()
