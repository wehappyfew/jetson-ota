#!/usr/bin/env python3
"""OTA demo app: stdlib only, version + health endpoints."""
import json, os, time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

VERSION = os.environ.get("APP_VERSION", "0.0.0")
HEALTHY = os.environ.get("APP_HEALTHY", "1") == "1"
START = time.time()

class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        if self.path == "/healthz":
            code = 200 if HEALTHY else 500
            body = {"status": "ok" if HEALTHY else "unhealthy", "version": VERSION}
        elif self.path == "/version":
            code, body = 200, {"version": VERSION, "uptime_s": int(time.time() - START)}
        elif self.path == "/metrics":
            data = f'ota_demo_up{{version="{VERSION}"}} {1 if HEALTHY else 0}\n'.encode()
            self.send_response(200); self.send_header("Content-Type", "text/plain")
            self.send_header("Content-Length", str(len(data))); self.end_headers()
            self.wfile.write(data); return
        else:
            code, body = 404, {"error": "not found"}
        data = json.dumps(body).encode()
        self.send_response(code); self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data))); self.end_headers()
        self.wfile.write(data)
    def log_message(self, *args):
        pass

if __name__ == "__main__":
    ThreadingHTTPServer(("0.0.0.0", 8000), Handler).serve_forever()
