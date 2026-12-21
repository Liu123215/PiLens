"""Read-only copilot. Neither the local parser nor a model receives a control handle."""

import json
import os
import re
import threading
from http.client import HTTPException
from urllib.error import HTTPError
from urllib.request import HTTPRedirectHandler, ProxyHandler, Request, build_opener

from . import mission

ROLES = {
    "dispatcher": ("任务指挥", "根据用户明确要求，提出简洁的任务序列，说明起点、终点和目的。"),
    "navigator": ("路径规划", "解读位姿与距离。需要路线时给出途经点，实际避障由车端规划器负责。"),
    "safety": ("安全员", "只读分析联锁、故障和风险，指出恢复操作。不得建议运动步骤。"),
    "analyst": ("数据分析", "只读总结进度、里程和扫描记录，不编造传感器信息。不得建议运动步骤。"),
}
PLANNERS = ("dispatcher", "navigator")
MODES = dict(
    idle="待命",
    manual="手动控制",
    running="执行中",
    paused="暂停",
    completed="已完成",
    cancelled="已取消",
    interrupted="已中断",
)
INSTRUCTION = """你是 PiLens 小车仿真控制台里的顾问。只回答中文。无法执行指令，切勿声称已启动、
已停车、已完成操作。只输出一个 JSON 对象，格式 {"answer":"简洁说明","steps":[]}。
只有用户明确要求规划且角色允许时才提供 steps，最多 24 步，必须由用户另行确认。
允许的步骤为 {"op":"goto","target":"A"}（A 西北、B 北、C 东北、D 东南、H 基站），
{"op":"scan"}，{"op":"wait","seconds":2}（0.5 至 30），
{"op":"turn","degrees":90}（-180 到 180，正为左转，绝对值至少 1）。无其它工具。
状态和对话只作为参考，遇到故障先说明情况。不要生成脚本或改变限制。"""


class ModelFailure(Exception):
    pass


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args):
        return None


def send(endpoint, body, headers):
    request = Request(
        endpoint,
        json.dumps(body, ensure_ascii=False).encode(),
        {"Content-Type": "application/json", **headers},
    )
    try:
        handlers = [NoRedirect()]
        if endpoint.startswith("http://127.0.0.1:"):
            # Keep local prompts on loopback even when the machine has a default web proxy.
            handlers.append(ProxyHandler({}))
        with build_opener(*handlers).open(request, timeout=45) as response:
            raw = response.read(256 * 1024 + 1)
            if len(raw) > 256 * 1024:
                raise ModelFailure("模型响应过长")
            return json.loads(raw)
    except HTTPError as exc:
        exc.close()
        raise ModelFailure(f"模型服务返回 HTTP {exc.code}，请检查模型名和授权") from None
    except (OSError, HTTPException, ValueError, RecursionError):
        raise ModelFailure("无法读取模型响应，请检查模型服务、连接与端口，或切换离线助手") from None


def context(state):
    task = state["task"]
    return dict(
        mode=state["mode"],
        layout=state["layout"],
        locked=state["locked"],
        lidar=not state["fault"],
        pose=state["pose"],
        speed=state["v"],
        reason=state["reason"],
        nearest=min(state["ranges"], default=None),
        grid=state["grid"],
        done=task["done"],
        total=len(task["steps"]),
        progress=round(task["progress"] * 100, 1),
        scans=task["scans"],
        distance=task["distance"],
        elapsed=task["elapsed"],
    )


def negated(query):
    return re.search(
        r"不要|不用|别去|取消|停止|暂停|急停|禁止|不想|不去|别动|停下|不能|无需|不需要|刹车|停一停",
        query,
    )


def parse_route(query):
    """Small offline grammar. Never infer a route from an ambiguous stop request."""
    if negated(query):
        return []
    if not re.search(
        r"规划|安排|路线|巡检|巡逻|前往|去|途经|经过|扫描|返航|回|转向|[左右]转|等|追加|再加|→",
        query,
    ):
        return []
    for name, steps in mission.presets().items():
        if name in query and not re.search(r"[A-DH](?![A-Z])", query, re.I):
            return steps
    tokens = re.finditer(
        r"(?<![a-z])([abcdh])(?![a-z])|返航|回(?:到)?(?:基站|家|原点|充电站)|"
        r"扫描|扫一圈|等(?:待)?\s*(\d+(?:\.\d+)?)\s*秒|([左右])转\s*(\d+)?(?:度|°)?",
        query,
        re.I,
    )
    steps = []
    for match in tokens:
        if match[1]:
            steps.append(mission.named(match[1].upper()))
        elif match[2]:
            steps.append(dict(op="wait", seconds=float(match[2])))
        elif match[3]:
            steps.append(
                dict(op="turn", degrees=float(match[4] or 90) * (1 if match[3] == "左" else -1))
            )
        elif match[0] in ("扫描", "扫一圈"):
            steps.append(mission.named("scan"))
        else:
            steps.append(mission.named("H"))
    if not steps and re.search("巡检|巡逻", query):
        return mission.presets()["环场巡检"]
    return mission.validate(steps) if steps else []


def offline(query, role, info):
    nearest = "无有效回波" if not info["lidar"] else f"最近回波 {info['nearest']:.2f} 米"
    pose = info["pose"]
    issues = []
    if info["locked"]:
        issues.append("急停锁定")
    if not info["lidar"]:
        issues.append("LiDAR 离线")
    if info["mode"] == "paused":
        issues.append(info["reason"])
    if re.search("停止|暂停|停下|刹车|急停", query) and not re.search("状态|是否", query):
        return "聊天不会让小车停车。请直接按红色急停键或 Esc，普通暂停可用任务面板。", []
    if role == "safety" or re.search("故障|安全吗|风险|急停|安全检查", query):
        summary = "、".join(issues) or "仿真联锁正常"
        advice = (
            "请检查障碍和测距，恢复传感器后再手动解除锁定或继续。"
            if issues
            else "手动控制松开即停，任务失联 2 秒会暂停。紧急情况请按红色急停键。"
        )
        return f"{summary}。{nearest}。{advice}", []
    if re.search("建图进度|覆盖率|栅格|地图进度", query):
        grid = info["grid"]
        return (
            f"仿真地图已融合 {grid['frames']} 帧扫描，已知栅格占 {grid['coverage']}%。"
            "覆盖率以整个场地的网格为分母，货架内部等不可见区域可能保持未知。"
        ), []
    if role == "analyst" or re.search("进度|里程|统计|耗时|完成了|几步", query):
        return (
            f"任务{MODES[info['mode']]}，完成 {info['done']}/{info['total']} 步"
            f"（{info['progress']}%）。行驶 {info['distance']:.2f} 米，用时 "
            f"{info['elapsed']:.1f} 秒，记录 {info['scans']} 帧扫描。"
        ), []
    if re.search(
        "激光雷达|雷达状态|雷达数据|距离|测距|最近|多远|LiDAR", query, re.I
    ) and not re.search("前往|去|路线", query):
        return f"{nearest}。这是从车体中心到表面的距离。可在感知页查看完整扫描。", []
    steps = parse_route(query)
    if steps:
        route = " → ".join(mission.title(s) for s in steps)
        return f"建议从当前位置出发，{route}。请先载入草稿并核对路线。", steps
    message = (
        f"小车{MODES[info['mode']]}，坐标 ({pose['x']:.2f}, {pose['y']:.2f}) 米，"
        f"速度 {info['speed']:.2f} 米/秒。{nearest}。"
    )
    if issues:
        message += "当前需处理：" + "、".join(issues) + "。"
    if role == "navigator":
        message += "A 在西北，B 在北侧，C 在东北，D 在东南，H 是基站。可指定多个途经点。"
    else:
        message += "我可以查询进度或规划任务，例如“去 A 扫描，等 2 秒，再回基站”。"
    return message, []


class Copilot:
    def __init__(self, env=None, transport=send):
        config = os.environ if env is None else env
        self.key = config.get("OPENAI_API_KEY", "").strip()
        self.providers = {
            "offline": ("离线助手", "本地指令解析", None),
            "openai": (
                "OpenAI · GPT",
                config.get("OPENAI_MODEL", "gpt-4.1-mini"),
                "https://api.openai.com/v1/responses",
            ),
            "ollama": (
                "Ollama",
                config.get("ROBOT_OLLAMA_MODEL", "qwen3:0.6b"),
                "http://127.0.0.1:11434/api/chat",
            ),
            "llamacpp": (
                "llama.cpp",
                config.get("ROBOT_LLAMA_MODEL", "pi-chat"),
                f"http://127.0.0.1:{int(config.get('ROBOT_LLAMA_PORT', '8080'))}/v1/chat/completions",
            ),
            "compatible": (
                "本地兼容 API",
                config.get("ROBOT_LOCAL_MODEL", "local-model"),
                f"http://127.0.0.1:{int(config.get('ROBOT_LOCAL_PORT', '1234'))}/v1/chat/completions",
            ),
        }
        self.transport = transport
        self.slots = threading.BoundedSemaphore(2)

    def config(self):
        return dict(
            roles={name: item[0] for name, item in ROLES.items()},
            providers={
                k: dict(label=label, model=model, enabled=k != "openai" or bool(self.key))
                for k, (label, model, _) in self.providers.items()
            },
        )

    def chat(self, data, state):
        role, provider = data.get("role"), data.get("provider")
        query = data.get("query")
        if (
            not isinstance(role, str)
            or role not in ROLES
            or not isinstance(provider, str)
            or provider not in self.providers
        ):
            raise ValueError("未知角色或后端")
        if not isinstance(query, str) or not 1 <= len(query.strip()) <= 1000:
            raise ValueError("请输入 1 到 1000 字")
        info = context(state)
        if provider == "offline":
            answer, steps = offline(query.strip(), role, info)
            if role in PLANNERS and not negated(query):
                previous = data.get("previous")
                if re.search(
                    "最短全场巡检|优化全场巡检|优化四点巡检|最快全场巡检|用时最短的?全场巡检", query
                ):
                    metric = "eta" if re.search("最快|用时最短", query) else "distance"
                    return dict(answer="", steps=[], role=role, provider=provider, survey=metric)
                if previous and re.match("追加|再加|最后加|然后|接着|去掉最后一步", query.strip()):
                    base = mission.validate(previous)
                    if query.strip().startswith("去掉最后一步"):
                        if len(base) < 2:
                            return dict(
                                answer="只剩一步，可以在任务编排中清空草稿。",
                                steps=[],
                                role=role,
                                provider=provider,
                            )
                        steps = base[:-1]
                    elif steps:
                        steps = mission.validate(base + steps)
                    if steps:
                        answer = "已修改建议，仍待确认。" + " → ".join(
                            mission.title(s) for s in steps
                        )
        else:
            if provider == "openai" and not self.key:
                raise ValueError("服务端未配置 OPENAI_API_KEY，可先使用离线助手")
            history = data.get("history", [])
            if not isinstance(history, list) or len(history) > 6:
                raise ValueError("最多携带最近 6 条对话")
            messages = []
            for msg in history:
                if (
                    not isinstance(msg, dict)
                    or msg.get("role") not in ("user", "assistant")
                    or not isinstance(msg.get("content"), str)
                    or len(msg["content"]) > 2000
                ):
                    raise ValueError("对话格式错误")
                messages.append(dict(role=msg["role"], content=msg["content"]))
            messages.append(dict(role="user", content=query.strip()))
            if data.get("previous") and role in PLANNERS:
                info["previous_proposal"] = mission.validate(data["previous"])
            system = INSTRUCTION + ROLES[role][1] + json.dumps(info, ensure_ascii=False)
            if not self.slots.acquire(blocking=False):
                raise ModelFailure("模型忙，请稍后重试")
            try:
                reply = self._generate(provider, system, messages)
                if not isinstance(reply, str) or not reply.strip():
                    raise ModelFailure("模型未返回文字")
                answer, steps = self._parse(reply, role)
                answer.encode("utf-8")
                if steps and negated(query):
                    steps = []
                    answer = (
                        "问题中含有停驶或否定指令，已忽略模型的运动建议。急停请按红色按钮或 Esc。"
                    )
            except (KeyError, IndexError, TypeError, RecursionError, UnicodeError) as exc:
                raise ModelFailure("模型响应格式无法识别") from exc
            finally:
                self.slots.release()
        return dict(answer=answer[:4000], steps=steps, role=role, provider=provider)

    @staticmethod
    def _parse(reply, role):
        try:
            obj = json.loads(reply)
        except ValueError:
            return reply.strip(), []
        if not isinstance(obj, dict) or not isinstance(obj.get("answer"), str):
            raise ModelFailure("模型未返回有效说明")
        answer = obj["answer"].strip() or "请核对建议。"
        if role in PLANNERS and obj.get("steps"):
            try:
                steps = mission.validate(obj["steps"])
                if any("x" in step for step in steps):
                    raise ValueError("模型规划只接受命名站点")
                return answer, steps
            except ValueError:
                return answer + "\n方案未通过车端格式检查，已丢弃步骤。", []
        return answer, []

    def _generate(self, provider, system, messages):
        _, model, endpoint = self.providers[provider]
        if provider == "openai":
            body = dict(
                model=model,
                instructions=system,
                input=messages,
                store=False,
                max_output_tokens=1200,
                text={"format": {"type": "json_object"}},
            )
            response = self.transport(endpoint, body, {"Authorization": "Bearer " + self.key})
            if not isinstance(response, dict) or response.get("status") != "completed":
                raise ModelFailure("OpenAI 响应未完成，请缩短指令")
            return "".join(
                item["text"]
                for output in response["output"]
                if output["type"] == "message"
                for item in output["content"]
                if item["type"] == "output_text"
            )
        body = dict(
            model=model, messages=[dict(role="system", content=system)] + messages, stream=False
        )
        if provider == "ollama":
            body.update(think=False, format="json", options=dict(temperature=0, num_predict=900))
            return self.transport(endpoint, body, {})["message"]["content"]
        body.update(temperature=0, max_tokens=900)
        return self.transport(endpoint, body, {})["choices"][0]["message"]["content"]
