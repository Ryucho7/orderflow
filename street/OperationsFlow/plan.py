"""격리망 안에서 KitchenFlow와 DispatchFlow의 원래 계산기를 실행한다."""
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from kitchen import schedule
from dispatch import plan


class Planner(BaseHTTPRequestHandler):
    """메뉴별 작업 시간과 가상 배송 경로만 반환한다. 고객 주소는 취급하지 않는다."""

    def do_POST(self):
        size = int(self.headers.get("Content-Length", "0"))
        if self.path != "/plan" or not 0 < size <= 1024:
            return self.send_error(400)
        try:
            row = json.loads(self.rfile.read(size))
            task = schedule([row], "fifo", 1)[0]
            route = plan(row[0], row[1] % 3, "normal", task["end"], 0)
            body = json.dumps(dict(seconds=task["end"], rider=route["winner"],
                                   meters=route["meters"], travel=route["eta"]-route["pickup"])).encode()
        except (ValueError, IndexError, TypeError, KeyError):
            return self.send_error(400)
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


ThreadingHTTPServer(("0.0.0.0", 8000), Planner).serve_forever()
