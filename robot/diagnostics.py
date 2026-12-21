"""Operator-initiated, read-only diagnostics for the selected local adapters."""

import json
import platform
import time
from http.client import HTTPConnection, HTTPException
from urllib.parse import urlsplit


def runtime():
    return {
        "system": platform.system(),
        "arch": platform.machine(),
        "python": platform.python_version(),
    }


def check_model(copilot, provider):
    if provider not in ("ollama", "llamacpp", "compatible"):
        raise ValueError("仅检查已配置的本地模型服务")
    _, selected, endpoint = copilot.providers[provider]
    service = urlsplit(endpoint)
    ollama = provider == "ollama"
    path = "/api/tags" if ollama else "/v1/models"
    started = time.monotonic()
    conn = HTTPConnection("127.0.0.1", service.port, timeout=2)
    try:
        conn.request("GET", path)
        response = conn.getresponse()
        if response.status != 200:
            return dict(ok=False, text=f"服务返回 HTTP {response.status}")
        payload = json.loads(response.read(512 * 1024))
        items = payload["models" if ollama else "data"]
        if not isinstance(items, list):
            raise ValueError
        names = [item["name" if ollama else "id"] for item in items]
        elapsed = round(1000 * (time.monotonic() - started))
        if selected not in names:
            return dict(ok=False, text=f"服务可达，列表中未发现配置的模型（{len(names)} 个可用）")
        return dict(ok=True, text=f"已列出目标模型 · {elapsed} ms")
    except (OSError, HTTPException, ValueError, KeyError, TypeError, RecursionError):
        return dict(ok=False, text="服务未响应或列表格式不匹配")
    finally:
        conn.close()
