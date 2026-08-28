"""Codex 受限开发环境使用的本机 DeepSeek 透明转发器。

仅监听 127.0.0.1，不记录 Authorization 或请求正文。正式部署不需要它。
"""

from __future__ import annotations

import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen


UPSTREAM = "https://api.deepseek.com"


class Handler(BaseHTTPRequestHandler):
    def do_GET(self) -> None:  # noqa: N802
        if self.path == "/health":
            self._reply(200, b'{"ok":true}', "application/json")
        else:
            self._reply(404, b'{"error":"not found"}', "application/json")

    def do_POST(self) -> None:  # noqa: N802
        length = int(self.headers.get("Content-Length", "0"))
        body = self.rfile.read(length)
        request = Request(
            UPSTREAM + self.path,
            data=body,
            method="POST",
            headers={
                "Authorization": self.headers.get("Authorization", ""),
                "Content-Type": self.headers.get("Content-Type", "application/json"),
                "Accept": "application/json",
            },
        )
        try:
            with urlopen(request, timeout=100) as response:
                self._reply(response.status, response.read(), response.headers.get_content_type())
        except HTTPError as exc:
            self._reply(exc.code, exc.read(), exc.headers.get_content_type())
        except (URLError, TimeoutError) as exc:
            payload = json.dumps({"error": {"message": str(exc), "type": "proxy_connection_error"}}).encode()
            self._reply(502, payload, "application/json")

    def _reply(self, status: int, body: bytes, content_type: str) -> None:
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, _format: str, *args) -> None:
        # 不把可能关联请求的信息写入终端。
        return


if __name__ == "__main__":
    server = ThreadingHTTPServer(("127.0.0.1", 8503), Handler)
    print("DeepSeek local proxy: http://127.0.0.1:8503")
    server.serve_forever()
