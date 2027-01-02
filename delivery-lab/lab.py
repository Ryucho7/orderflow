"""실습용 로그인, 합성 기사 이동과 추천 API를 같은 루프백 호스트에서 연다."""
from pathlib import Path as SecretPath
import asyncio, os, time, uuid
from fastapi import FastAPI,Request,WebSocket,WebSocketDisconnect
from starlette.middleware.sessions import SessionMiddleware
from starlette.responses import HTMLResponse
from oidc import router as identity
from vector_api import router as recommendations
from geo import cache, nearby
from runner import replay


def local_secret(name):
    """Compose에서는 전용 파일을 읽고 기존 단독 실행만 환경 변수를 사용한다."""
    path=SecretPath('/run/secrets') / name
    return path.read_text(encoding='utf-8') if path.is_file() else os.environ[name]


app=FastAPI()
app.add_middleware(SessionMiddleware,secret_key=local_secret("SESSION_KEY"),max_age=600,same_site="lax")
app.include_router(identity)
app.include_router(recommendations)


@app.get("/")
def home(request:Request):
    """계정 정보는 화면에 노출하지 않는다."""
    state="회원 인증 완료" if request.session.get("member_until",0)>time.time() else "방문자"
    return HTMLResponse(f"""<!doctype html><html lang="ko"><meta charset="utf-8"><title>배달 회원 실습</title>
    <h1>{state}</h1><p>합성 계정 전용 · 외부 발송 없음</p><p><a href="/login">가입 또는 로그인</a></p>
    <p><a href="/login?passkey=true">패스키 등록</a></p><form method="post" action="/logout"><button>앱 로그아웃</button></form></html>""")


@app.post("/simulate")
def simulate(request:Request,data:dict):
    """공개판과 달리 로컬은 인증한 회원에게만 배송 계산을 허용한다."""
    from fastapi import HTTPException
    if request.session.get("member_until",0)<=time.time():
        raise HTTPException(401)
    try:
        data["mode"][0]="member"
        return replay(data)
    except (ValueError,TypeError,IndexError,KeyError):
        raise HTTPException(400)


@app.websocket("/positions")
async def positions(ws:WebSocket):
    """연결마다 독립된 가상 GPS 경로를 사용하며 실제 단말 위치를 수집하지 않는다."""
    await ws.accept()
    key="gps:"+uuid.uuid4().hex
    try:
        for i in range(12):
            lon=127.0+i*0.0005
            cache.geoadd(key,[lon,37.5,"A",127.02,37.5,"B"])
            cache.expire(key,60)
            result=await asyncio.to_thread(nearby,key,127.006,37.5,1000)
            await ws.send_json({"position":[lon,37.5],"near":result})
            await asyncio.sleep(.25)
        await ws.close()
    except WebSocketDisconnect:
        pass
    finally:
        cache.delete(key)
