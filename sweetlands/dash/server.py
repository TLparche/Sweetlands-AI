import argparse
import json
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from importlib.resources import files
from urllib.parse import urlsplit

from sweetlands.paths import PrivateDataMissing, private_dir

from .summary import SummaryStore


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_GET(self):
        path = urlsplit(self.path).path
        if path == "/":
            self.reply(200, self.server.page, "text/html")
        elif path == "/api/summary":
            try:
                data = self.server.store.read()
            except (OSError, ValueError, TypeError, AttributeError, KeyError):
                self.reply(503, b'{"error":"summary unavailable"}', "application/json")
                return
            self.reply(
                200,
                json.dumps(data, ensure_ascii=False, allow_nan=False).encode(),
                "application/json",
            )
        else:
            self.reply(404, b"", "text/plain")

    def reply(self, code, data, mime):
        self.send_response(code)
        self.send_header("Content-Type", mime + "; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header(
            "Content-Security-Policy",
            "default-src 'none'; connect-src 'self'; "
            "script-src 'unsafe-inline'; style-src 'unsafe-inline'; frame-ancestors 'none'",
        )
        self.end_headers()
        self.wfile.write(data)


class DashboardServer(ThreadingHTTPServer):
    def __init__(self, root, port=8766):
        self.store = SummaryStore(root)
        self.page = files(__package__).joinpath("index.html").read_bytes()
        super().__init__(("127.0.0.1", port), Handler)

    @property
    def url(self):
        return f"http://127.0.0.1:{self.server_port}/"


def main(argv=None):
    parser = argparse.ArgumentParser(prog="sl-dash")
    serve = parser.add_subparsers(dest="command", required=True).add_parser("serve")
    serve.add_argument("--port", type=int, default=8766)
    serve.add_argument("--open", action="store_true")
    args = parser.parse_args(argv)
    try:
        with DashboardServer(private_dir(), args.port) as server:
            print(server.url, flush=True)
            if args.open:
                webbrowser.open(server.url)
            server.serve_forever()
    except KeyboardInterrupt:
        return 0
    except (OSError, ValueError, OverflowError, PrivateDataMissing) as exc:
        parser.exit(1, f"{exc}\n")
    return 0
