"""Run the web editor on this computer for testing:  python web/serve_local.py   (or run_web_locally.bat)

Serves the repo folder at http://localhost:8000/web/ and prints the address for a phone on the same Wi-Fi.
Files are sent with 'no-store' so a refresh always shows what you just pulled. Stop it with Ctrl+C.
"""
import functools
import os
import socket
import sys
import webbrowser
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PORT = int(sys.argv[1]) if len(sys.argv) > 1 else 8000


class Handler(SimpleHTTPRequestHandler):
    # Windows can map .js to text/plain in the registry, and browsers refuse to run modules served that way
    extensions_map = {**SimpleHTTPRequestHandler.extensions_map, ".js": "text/javascript", ".mjs": "text/javascript",
                      ".css": "text/css", ".json": "application/json", ".webmanifest": "application/manifest+json",
                      ".wasm": "application/wasm", ".py": "text/plain; charset=utf-8", ".csv": "text/csv; charset=utf-8"}

    def end_headers(self):
        self.send_header("Cache-Control", "no-store")
        super().end_headers()

    def log_message(self, fmt, *args):
        if not str(args[1] if len(args) > 1 else "").startswith(("2", "3")):
            super().log_message(fmt, *args)          # only show problems (404s and such)


def lan_ip():
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(("10.255.255.255", 1))               # picks the network card; nothing is sent
        ip = s.getsockname()[0]
        s.close()
        return ip
    except OSError:
        return None


def main():
    try:
        httpd = ThreadingHTTPServer(("0.0.0.0", PORT), functools.partial(Handler, directory=ROOT))
    except OSError as e:
        sys.exit(f"Port {PORT} is busy ({e}). Close the other server or run: python web/serve_local.py 8001")
    ip = lan_ip()
    print("SvR 2010 DS Save Editor (web) - local test server\n")
    print(f"  On this computer:  http://localhost:{PORT}/web/")
    if ip:
        print(f"  On your phone:     http://{ip}:{PORT}/web/   (same Wi-Fi; allow Python through the firewall if asked)")
    print("\nLeave this window open while you test. Press Ctrl+C to stop.\n")
    webbrowser.open(f"http://localhost:{PORT}/web/")
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        print("Stopped.")


if __name__ == "__main__":
    main()
