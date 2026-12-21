"""Loopback-only JSON transport for the simulated rover and its operator station."""

import json
import re
from http.client import HTTPConnection, HTTPException
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

HEADER = {"Content-Type": "application/json", "X-PiLens": "1"}
MAX_BODY = 128 * 1024


class Unavailable(Exception):
    pass


def client_id(data):
    value = data.get("client")
    if not isinstance(value, str) or not re.fullmatch("[a-zA-Z0-9_-]{8,64}", value):
        raise ValueError("无效的操作会话")
    return value


def port(value):
    value = int(value)
    if not 1024 <= value <= 65535:
        raise ValueError("端口须在 1024 到 65535 之间")
    return value


def encode(data):
    return json.dumps(data, ensure_ascii=False, allow_nan=False, separators=(",", ":")).encode()


def invalid_json(value):
    raise ValueError("不支持非有限数")


class Remote:
    def __init__(self, host_port):
        self.port = port(host_port)

    def call(self, path, data):
        conn = HTTPConnection("127.0.0.1", self.port, timeout=2)
        try:
            conn.request("POST", path, encode(data), HEADER)
            response = conn.getresponse()
            payload = json.loads(response.read(4 * 1024 * 1024))
            if not isinstance(payload, dict) or response.getheader("X-PiLens-Host") != "1":
                raise Unavailable("车端协议不匹配")
        except (OSError, HTTPException, ValueError, RecursionError):
            raise Unavailable("车端主机离线，请检查服务和隧道") from None
        finally:
            conn.close()
        if response.status == 400:
            raise ValueError(payload.get("error", "请求错误"))
        if response.status != 200:
            raise Unavailable("车端暂时不可用")
        return payload


class Server(ThreadingHTTPServer):
    request_queue_size = 32
    allow_reuse_address = True

    def __init__(self, bind_port, service, files=None):
        self.service = service
        self.files = files or {}
        super().__init__(("127.0.0.1", bind_port), Handler)


class Handler(BaseHTTPRequestHandler):
    timeout = 5
    protocol_version = "HTTP/1.1"

    def log_message(self, *args):
        pass  # No request or credential logging.

    def reply(self, status, payload, mime="application/json; charset=utf-8"):
        body = payload if isinstance(payload, bytes) else encode(payload)
        self.send_response(status)
        self.send_header("Content-Type", mime)
        if not self.server.files:
            self.send_header("X-PiLens-Host", "1")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("X-Frame-Options", "DENY")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header(
            "Content-Security-Policy",
            "default-src 'self'; frame-ancestors 'none'; object-src 'none'; "
            "base-uri 'none'; form-action 'none'; img-src 'self' data: blob:; "
            "style-src 'self' 'unsafe-inline'; connect-src 'self'",
        )
        self.end_headers()
        self.wfile.write(body)

    def allowed(self):
        port_number = self.server.server_port
        host = self.headers.get("Host")
        return (
            host in (f"127.0.0.1:{port_number}", f"localhost:{port_number}")
            and self.headers.get("Origin") in (None, "http://" + host)
            and self.headers.get("Sec-Fetch-Site") in (None, "none", "same-origin")
        )

    def do_GET(self):
        if not self.allowed():
            return self.reply(403, {"error": "仅允许同源本机访问"})
        if self.path == "/health":
            return self.reply(
                200, {"service": "station" if self.server.files else "rover", "simulation": True}
            )
        if self.path in self.server.files:
            return self.reply(200, *self.server.files[self.path])
        self.reply(404, {"error": "页面不存在"})

    def do_POST(self):
        self.close_connection = True
        if not self.allowed() or self.headers.get("X-PiLens") != "1":
            return self.reply(403, {"error": "仅允许同源控制台调用"})
        try:
            size = int(self.headers.get("Content-Length", "0"))
            if (
                not 0 < size <= MAX_BODY
                or self.headers.get("Transfer-Encoding")
                or self.headers.get_content_type() != "application/json"
            ):
                raise ValueError
            data = json.loads(self.rfile.read(size).decode("utf-8"), parse_constant=invalid_json)
            if not isinstance(data, dict):
                raise ValueError
            encode(data)  # reject lone surrogates and overflowing floats before dispatch
        except (ValueError, RecursionError, OverflowError):
            return self.reply(400, {"error": "请发送有效的 JSON 对象（最多 128 KiB）"})
        try:
            result = self.server.service.call(self.path, data)
        except ValueError as exc:
            return self.reply(400, {"error": str(exc)})
        except Unavailable as exc:
            return self.reply(503, {"error": str(exc)})
        except LookupError:
            return self.reply(404, {"error": "接口不存在"})
        except Exception:
            return self.reply(500, {"error": "处理失败，请查看服务状态"})
        self.reply(200, result)
