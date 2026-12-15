"""Test server for the web editor: serves the repo like `python -m http.server` and answers /__api with
web_api.py running in normal CPython. The page uses it when opened with ?engine=bridge, so the browser tests
don't need to download Pyodide. Not used by the real site.

    python tests/web_bridge.py [port]      then open http://localhost:8765/web/?engine=bridge
"""
import functools
import json
import os
import sys
import threading
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "web", "py"))
import web_api  # noqa: E402

LOCK = threading.Lock()


class Handler(SimpleHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def end_headers(self):
        self.send_header("Cache-Control", "no-store")
        super().end_headers()

    def do_POST(self):
        if self.path != "/__api":
            return self.send_error(404)
        body = json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0))))
        name, args = body["name"], body["args"]
        if name == "init":
            a = json.loads(args)
            a["root"] = ROOT
            args = json.dumps(a)
        with LOCK:
            out = web_api.dispatch(name, args).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(out)))
        self.end_headers()
        self.wfile.write(out)


def serve(port=0):
    httpd = ThreadingHTTPServer(("127.0.0.1", port), functools.partial(Handler, directory=ROOT))
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    return httpd


if __name__ == "__main__":
    srv = serve(int(sys.argv[1]) if len(sys.argv) > 1 else 8765)
    print(f"http://127.0.0.1:{srv.server_address[1]}/web/?engine=bridge")
    threading.Event().wait()
