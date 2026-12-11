"""仅监听本机 127.0.0.1 随机端口的静态资源与本地媒体（图片/视频分段 Range）流式服务。"""

from __future__ import annotations

import mimetypes
import re
import threading
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Optional
from urllib.parse import unquote, urlparse

from .paths import ASSETS_DIR, AVATARS_DIR, OUTPUT_DIR, UI_DIR

RANGE_RE = re.compile(r"^bytes=(\d*)-(\d*)$", re.IGNORECASE)
STREAM_CHUNK_SIZE = 65536


def _parse_byte_range(range_header: str, file_size: int) -> Optional[tuple[int, int]]:
    """解析单个 HTTP Range 字节范围；语法非法或越界返回 None。"""
    if not range_header or file_size <= 0:
        return None
    first_spec = range_header.split(",", 1)[0].strip()
    m = RANGE_RE.match(first_spec)
    if not m:
        return None
    start_s, end_s = m.group(1), m.group(2)
    if not start_s and not end_s:
        return None
    if not start_s:
        # bytes=-500 -> 最后 500 字节
        suffix_len = int(end_s)
        if suffix_len <= 0:
            return None
        start = max(0, file_size - suffix_len)
        end = file_size - 1
    else:
        start = int(start_s)
        end = int(end_s) if end_s else file_size - 1
        if start >= file_size:
            return None
        end = min(end, file_size - 1)
    if start > end:
        return None
    return start, end


class LocalAssetServer:
    """为桌面端 WebView 提供前端静态页、本地归档原图、高清视频流与缓存头像的安全访问。"""

    def __init__(
        self,
        ui_dir: Path = UI_DIR,
        output_dir: Path = OUTPUT_DIR,
        avatars_dir: Path = AVATARS_DIR,
        assets_dir: Path = ASSETS_DIR,
    ) -> None:
        self.ui_dir = ui_dir.resolve()
        self.output_dir = output_dir.resolve()
        self.avatars_dir = avatars_dir.resolve()
        self.assets_dir = assets_dir.resolve()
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
        assets_root = self.assets_dir

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, format: str, *args: object) -> None:
                # 静默标准访问日志，保持控制台干净
                return

            def _guess_content_type(self, candidate: Path) -> str:
                ext = candidate.suffix.lower()
                explicit = {
                    ".js": "application/javascript; charset=utf-8",
                    ".css": "text/css; charset=utf-8",
                    ".html": "text/html; charset=utf-8",
                    ".mp4": "video/mp4",
                    ".m4v": "video/mp4",
                    ".webm": "video/webm",
                    ".mov": "video/quicktime",
                    ".webp": "image/webp",
                    ".jpg": "image/jpeg",
                    ".jpeg": "image/jpeg",
                    ".png": "image/png",
                    ".ico": "image/x-icon",
                    ".gif": "image/gif",
                    ".svg": "image/svg+xml",
                }
                if ext in explicit:
                    return explicit[ext]
                ctype, _ = mimetypes.guess_type(str(candidate))
                return ctype or "application/octet-stream"

            def _serve_file(self, root: Path, rel: str, send_body: bool = True) -> None:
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

                ctype = self._guess_content_type(candidate)
                file_size = candidate.stat().st_size
                range_header = self.headers.get("Range")

                start = 0
                end = file_size - 1
                is_partial = False

                if range_header:
                    parsed_range = _parse_byte_range(range_header, file_size)
                    if parsed_range is None:
                        self.send_response(HTTPStatus.REQUESTED_RANGE_NOT_SATISFIABLE)
                        self.send_header("Content-Range", f"bytes */{file_size}")
                        self.send_header("Accept-Ranges", "bytes")
                        self.end_headers()
                        return
                    start, end = parsed_range
                    is_partial = True

                length = max(0, end - start + 1) if file_size > 0 else 0
                self.send_response(HTTPStatus.PARTIAL_CONTENT if is_partial else HTTPStatus.OK)
                self.send_header("Content-Type", ctype)
                self.send_header("Accept-Ranges", "bytes")
                self.send_header("Content-Length", str(length))
                if is_partial:
                    self.send_header("Content-Range", f"bytes {start}-{end}/{file_size}")
                self.send_header("Cache-Control", "no-store")
                self.end_headers()

                if not send_body or length == 0:
                    return

                try:
                    with candidate.open("rb") as fh:
                        fh.seek(start)
                        remaining = length
                        while remaining > 0:
                            chunk = fh.read(min(STREAM_CHUNK_SIZE, remaining))
                            if not chunk:
                                break
                            self.wfile.write(chunk)
                            remaining -= len(chunk)
                except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
                    # 浏览器拖动视频进度条时会主动中止旧的分段连接，静默忽略
                    return

            def _route_request(self, send_body: bool) -> None:
                parsed = urlparse(self.path)
                path = parsed.path or "/"
                if path.startswith("/media/"):
                    self._serve_file(out_root, path[len("/media/"):], send_body=send_body)
                    return
                if path.startswith("/avatar/"):
                    self._serve_file(avatar_root, path[len("/avatar/"):], send_body=send_body)
                    return
                if path.startswith("/assets/"):
                    self._serve_file(assets_root, path[len("/assets/"):], send_body=send_body)
                    return
                if path == "/":
                    self._serve_file(ui_root, "index.html", send_body=send_body)
                    return
                self._serve_file(ui_root, path.lstrip("/"), send_body=send_body)

            def do_GET(self) -> None:
                self._route_request(send_body=True)

            def do_HEAD(self) -> None:
                self._route_request(send_body=False)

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
