"""실제 Nginx와 일회성 컨테이너로 단일 앱 중단, 잘못된 후보, 연결 유지, 원복을 비교한다."""
from contextlib import ExitStack
from concurrent.futures import ThreadPoolExecutor
import secrets
import time

from lab import container, docker, image, require

# 호스트 경로를 공유하지 않는 읽기 전용 업무 예제다. /slow는 이전 요청의 완료를 직접 제어한다.
APP = """
import os, time
from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
from pathlib import Path
class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        if self.path == '/slow':
            Path('/tmp/entered').touch()
            for _ in range(300):
                if Path('/tmp/finish').exists(): break
                time.sleep(.1)
            else:
                self.send_error(504)
                return
        self.send_response(200)
        self.end_headers()
        self.wfile.write((os.environ['VERSION']+':'+os.environ['ORDERS']).encode())
ThreadingHTTPServer(('0.0.0.0',8080),Handler).serve_forever()
"""
# HTTP 오류도 관측값으로 읽는다. 네트워크 실패는 실험 실패로 처리한다.
REQUEST = """
import sys,urllib.request,urllib.error
try:
    with urllib.request.urlopen(sys.argv[1],timeout=35) as response:
        print(response.status,response.read().decode())
except urllib.error.HTTPError as exc:
    print(exc.code)
"""


def switch():
    """중단 구간에 한 번, 전환 전후에 새 연결로 조회한다. 무중단 전체를 입증하는 부하 시험은 아니다."""
    net = "fleet-" + secrets.token_hex(6)
    python = image("python:3.12-slim")
    nginx = image("nginx:alpine")
    with ExitStack() as stack:
        ident = docker("network", "create", "--internal", net)
        stack.callback(docker, "network", "rm", ident)

        def start(alias, version, orders):
            return stack.enter_context(container("--network", net, "--network-alias", alias,
                                                 "-e", "VERSION="+version, "-e", "ORDERS="+orders,
                                                 python, "python", "-c", APP))

        blue = start("blue", "v1", "7")
        green = start("green", "v2", "7")
        start("bad", "v2", "0")
        relay = stack.enter_context(container("--network", net, "--network-alias", "relay", nginx))

        def get(host="relay", path="/orders"):
            address = host if host == "relay" else host + ":8080"
            return docker("exec", green, "python", "-c", REQUEST, "http://"+address+path)

        def wait_for(expected):
            for _ in range(20):
                if get() == expected:
                    return
                time.sleep(.1)
            raise RuntimeError("프록시 전환 확인 실패: " + expected)

        def route(slot):
            # 격리 컨테이너의 설정만 교체한다. 기존 연결은 이전 Nginx 워커가 마칠 때까지 유지한다.
            config = ("server { listen 80; location / { proxy_connect_timeout 1s; "
                      "proxy_pass http://" + slot + ":8080; } }")
            docker("exec", "-i", relay, "sh", "-ec",
                   "cat > /etc/nginx/conf.d/default.conf && nginx -t && nginx -s reload", data=config)

        route("blue")
        wait_for("200 v1:7")
        # 단일 슬롯을 먼저 내리면 같은 프록시가 요청을 받을 수 있어도 뒤에 처리할 앱이 없다.
        docker("stop", "-t", "2", blue)
        gap = get()
        require(gap in ("502", "504"), "단일 슬롯 중단을 관측하지 못함")
        docker("start", blue)
        route("blue")
        wait_for("200 v1:7")
        def promote(slot):
            observed = get(slot)
            if observed == "200 v2:7":
                route(slot)
                wait_for(observed)
            return observed

        candidate = promote("bad")
        require(candidate == "200 v2:0" and get() == "200 v1:7", "오류 후보 구분 실패")
        with ThreadPoolExecutor(max_workers=1) as pool:
            old = pool.submit(get, "relay", "/slow")
            for _ in range(30):
                if docker("exec", blue, "sh", "-c", "if test -f /tmp/entered; then echo yes; fi") == "yes":
                    break
                time.sleep(.1)
            else:
                raise RuntimeError("기존 요청 진입 대기 초과")
            require(promote("green") == "200 v2:7", "후보 업무 검증 실패")
            docker("exec", blue, "touch", "/tmp/finish")
            previous = old.result(timeout=10)
            require(previous == "200 v1:7", "기존 요청 손실")
        # 전환 뒤 별도 검수에서 중단을 결정했다고 가정한다. 원복과 재전환을 각각 HTTP로 확인한다.
        route("blue")
        wait_for("200 v1:7")
        require(promote("green") == "200 v2:7", "재전환 실패")
        return dict(single_slot=gap, held=candidate, inflight=previous, new="200 v2:7",
                    rollback="200 v1:7", resumed=get())
