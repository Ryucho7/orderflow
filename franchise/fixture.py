# 배포 실험 전용 두 HTTP 서버에서 요청 슬롯별 장애를 재현한다.
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import os

class Probe(BaseHTTPRequestHandler):
    def do_GET(self):
        failed = self.path == '/fault'
        self.send_response(503 if failed else 200)
        self.end_headers()
        self.wfile.write(os.environ['COLOR'].encode())

    def log_message(self,*args):
        pass

ThreadingHTTPServer(('',8080),Probe).serve_forever()
