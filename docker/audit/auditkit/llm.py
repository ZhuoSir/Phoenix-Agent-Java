"""llm.py —— C2 用的最小模型调用（OpenAI 兼容）。

为什么不复用 Octop 的对话通道：C2 是一次"逐条判定"的批处理，用会话会让每一步
都进上下文、也难复现。这里只发一次最小请求，返回可解析的 JSON。

配置来自环境变量（部署脚本注入），未配置则抛 LLMUnavailable——
C2 会退成 undecidable，绝不假装判过。
"""
from __future__ import annotations

import json
import os
import urllib.request

DEFAULT_MODEL = "deepseek-flash"


class LLMUnavailable(RuntimeError):
    pass


def _cfg() -> tuple[str, str, str]:
    base = os.environ.get("AUDIT_LLM_BASE", "").rstrip("/")
    key = os.environ.get("AUDIT_LLM_KEY", "")
    model = os.environ.get("AUDIT_LLM_MODEL", DEFAULT_MODEL)
    if not (base and key):
        raise LLMUnavailable("未配置 AUDIT_LLM_BASE / AUDIT_LLM_KEY")
    return base, key, model


def chat_json(system: str, user: str, *, timeout: int = 60) -> dict:
    base, key, model = _cfg()
    body = json.dumps({
        "model": model,
        "messages": [{"role": "system", "content": system},
                     {"role": "user", "content": user}],
        "temperature": 0,
        "response_format": {"type": "json_object"},
    }).encode()
    req = urllib.request.Request(f"{base}/chat/completions", data=body,
                                 headers={"Content-Type": "application/json",
                                          "Authorization": f"Bearer {key}"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        data = json.loads(r.read())
    content = data["choices"][0]["message"]["content"]
    return json.loads(content)
