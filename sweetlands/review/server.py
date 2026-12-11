import json
import secrets
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from importlib.resources import files
from threading import RLock
from urllib.parse import parse_qs, urlsplit

from PIL import Image
from pydantic import ValidationError

from sweetlands.ruleset.storage import _object

from .files import Conflict, digest
from .maps import image_file
from .store import ReviewStore

ASSETS = {
    "/": ("index.html", "text/html"),
    "/style.css": ("style.css", "text/css"),
    "/review.js": ("review.js", "text/javascript"),
    "/maps.js": ("maps.js", "text/javascript"),
}


def invalid_number(value):
    raise ValueError("유한한 숫자가 필요합니다")


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def reply(self, code, data, mime="application/json; charset=utf-8"):
        if not isinstance(data, bytes):
            data = json.dumps(data, ensure_ascii=False, allow_nan=False).encode()
        self.send_response(code)
        self.send_header("Content-Type", mime)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header(
            "Content-Security-Policy",
            "default-src 'self'; img-src 'self' blob:; style-src 'self' 'unsafe-inline'; object-src 'none'; base-uri 'none'; frame-ancestors 'none'; form-action 'none'",
        )
        self.end_headers()
        self.wfile.write(data)

    def serve(self, post):
        url = urlsplit(self.path)
        if not post and url.path in ASSETS:
            name, mime = ASSETS[url.path]
            return self.reply(
                200,
                files(__package__).joinpath(name).read_bytes(),
                mime + "; charset=utf-8",
            )
        token = self.headers.get("X-Review-Token", "").encode()
        if not secrets.compare_digest(token, self.server.token.encode()):
            return self.reply(403, {"error": "시작할 때 표시된 주소로 접속하세요"})
        store = self.server.store
        params = {k: v[0] for k, v in parse_qs(url.query).items()}
        if post:
            if url.path != "/api/action":
                raise KeyError("route")
            size = int(self.headers.get("Content-Length", "0"))
            if not 0 < size <= 8 * 1024 * 1024:
                raise ValueError("요청 크기가 잘못되었습니다")
            body = json.loads(
                self.rfile.read(size).decode(),
                object_pairs_hook=_object,
                parse_constant=invalid_number,
            )
            if not isinstance(body, dict) or not isinstance(body.get("action"), str):
                raise ValueError("검수 동작을 선택하세요")
            with self.server.lock:
                data = store.act(body)
        elif url.path == "/api/image":
            path = image_file(store.root, params["path"])
            with Image.open(path) as img:
                mime = Image.MIME[img.format]
                img.verify()
            return self.reply(200, path.read_bytes(), mime)
        else:
            with self.server.lock:
                match url.path:
                    case "/api/items":
                        data = store.listing()
                    case "/api/item":
                        data = store.item(params["key"])
                    case "/api/glossary":
                        data = store.glossary()
                    case "/api/rulings":
                        data = store.rulings()
                    case "/api/map":
                        data = store.map(params["key"], params.get("guid"))
                        data["version"] = digest(data)
                    case _:
                        raise KeyError("route")
        self.reply(200, data)

    def dispatch(self, post):
        try:
            self.serve(post)
        except ValidationError as exc:
            errors = [
                ".".join(map(str, row["loc"])) + " · " + row["msg"]
                for row in exc.errors(include_input=False)
            ]
            self.reply(422, {"error": "\n".join(errors)})
        except Conflict as exc:
            self.reply(409, {"error": str(exc)})
        except (KeyError, FileNotFoundError):
            self.reply(404, {"error": "항목이나 파일을 찾을 수 없습니다"})
        except (ValueError, TypeError, IndexError, AttributeError) as exc:
            self.reply(400, {"error": str(exc)})
        except OSError:
            self.reply(500, {"error": "파일을 읽거나 저장할 수 없습니다"})

    def do_GET(self):
        self.dispatch(False)

    def do_POST(self):
        self.dispatch(True)


class ReviewServer(ThreadingHTTPServer):
    def __init__(self, root, port=8765, batch="g0"):
        self.store = ReviewStore(root, batch)
        self.token = secrets.token_urlsafe(32)
        self.lock = RLock()
        super().__init__(("127.0.0.1", port), Handler)

    @property
    def url(self):
        return f"http://127.0.0.1:{self.server_port}/#token={self.token}"
