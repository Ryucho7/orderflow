"""Lambda와 같은 수요 예측 함수를 Kubernetes에서 실행한다."""
from http.server import BaseHTTPRequestHandler,HTTPServer
import json
import os
from citylab import model


class Forecast(BaseHTTPRequestHandler):
    def do_GET(self):
        if self.path=='/ready' and os.getenv('TEST_NOT_READY'):
            self.send_error(503)
            return
        if self.path not in ('/ready','/forecast'):
            self.send_error(404)
            return
        data=json.dumps(model({'sold':[4],'stock':[5]},0,False)).encode()
        self.send_response(200)
        self.send_header('Content-Type','application/json')
        self.send_header('Content-Length',str(len(data)))
        self.end_headers()
        self.wfile.write(data)


if __name__=='__main__':
    HTTPServer(('',8080),Forecast).serve_forever()
