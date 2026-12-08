"""仅监听本机 127.0.0.1 随机端口的静态资源与本地图片流式服务。"""

from __future__ import annotations

import mimetypes
import threading
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import unquote, urlparse

from .paths import AVATARS_DIR, OUTPUT_DIR, UI_DIR


class LocalAssetServer:
    """为桌面端 WebView 提供前端静态页、本地归档原图与缓存头像的安全访问。"""

    def __init__(
        self,
        ui_dir: Path = UI_DIR,
        output_dir: Path = OUTPUT_DIR,
        avatars_dir: Path = AVATARS_DIR,
    ) -> None:
        self.ui_dir = ui_dir.resolve()
        self.output_dir = output_dir.resolve()
        self.avatars_dir = avatars_dir.resolve()
        self._server: ThreadingHTTPServer | None = None
        self._thread: threading.Thread | None = None
        self.port: int = 0

    @property
    def base_url(self) -> str:
        return f"http://127.0.0.1:{self.port}"

    def start(self) -> str:
        ui_root = self.ui_dir
        out_root = self.output_dir
        avatar_root = self.avatars_dir

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, format: str, *args: object) -> None:
                # 静默标准访问日志，保持控制台干净
                return

            def _serve_file(self, root: Path, rel: str) -> None:
                clean_rel = unquote(rel).lstrip("/")
                if not clean_rel:
                    clean_rel = "index.html"
                candidate = (root / clean_rel).resolve()
                try:
                    candidate.relative_to(root)
                except ValueError:
                    self.send_error(HTTPStatus.FORBIDDEN, "Forbidden")
                    return

                if not candidate.is_file():
                    self.send_error(HTTPStatus.NOT_FOUND, "Not Found")
                    return

                ctype, _ = mimetypes.guess_type(str(candidate))
                if candidate.suffix.lower() == ".js":
                    ctype = "application/javascript; charset=utf-8"
                elif candidate.suffix.lower() == ".css":
                    ctype = "text/css; charset=utf-8"
                elif candidate.suffix.lower() == ".html":
                    ctype = "text/html; charset=utf-8"
                elif not ctype:
                    ctype = "application/octet-stream"

                data = candidate.read_bytes()
                self.send_response(HTTPStatus.OK)
                self.send_header("Content-Type", ctype)
                self.send_header("Content-Length", str(len(data)))
                self.send_header("Cache-Control", "no-store")
                self.end_headers()
                self.wfile.write(data)

            def do_GET(self) -> None:
                parsed = urlparse(self.path)
                path = parsed.path or "/"
                if path.startswith("/media/"):
                    self._serve_file(out_root, path[len("/media/"):])
                    return
                if path.startswith("/avatar/"):
                    self._serve_file(avatar_root, path[len("/avatar/"):])
                    return
                if path == "/":
                    self._serve_file(ui_root, "index.html")
                    return
                self._serve_file(ui_root, path.lstrip("/"))

        self._server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.port = int(self._server.server_address[1])
        self._thread = threading.Thread(target=self._server.serve_forever, name="LocalAssetServer", daemon=True)
        self._thread.start()
        return self.base_url

    def stop(self) -> None:
        if self._server:
            try:
                self._server.shutdown()
                self._server.server_close()
            except Exception:
                pass
            self._server = None
