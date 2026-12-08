"""
Real Local Ollama & OpenAI-Compatible Tool-Calling Client with ToolRegistry RBAC Integration.
Model Selection Policy (100-Task Phase 4 CPU Benchmark):
  - Default async/advisory model: qwen2.5:1.5b (16.46 tok/s, 52.0% raw -> 96.0% Hybrid w/ tools, ~986MB).
  - Gemma2:2b challenger benchmarked inferior (46.67% raw, 10.02 tok/s); qwen2.5:3b too slow for loops (8.91 tok/s).
  - Never allow raw LLM math/filtering without deterministic tools & verification.
Logs actual prompt/generation tok/s, latency, and validated tool executions.
Never fabricates metrics when an endpoint is down — marks offline fallback explicitly.
"""
from __future__ import annotations

import json
import os
import time
import urllib.request
from typing import Any, Callable


class LLMClient:
    def __init__(
        self,
        base_url: str | None = None,
        model: str = "qwen2.5:1.5b",
        timeout_sec: float = 60.0,
        api_mode: str = "ollama",
        tool_registry: Any = None,
    ):
        raw_base = base_url or os.environ.get("OLLAMA_HOST", "http://127.0.0.1:11434")
        if not raw_base.startswith("http"):
            raw_base = "http://" + raw_base
        self.base_url = raw_base.rstrip("/")
        self.model = model
        self.timeout_sec = float(timeout_sec)
        self.api_mode = api_mode.lower()
        self.tool_registry = tool_registry
        self._tools: dict[str, dict[str, Any]] = {}

    def register_tool(self, name: str, description: str, parameters: dict, fn: Callable[..., Any]) -> None:
        self._tools[name] = {
            "schema": {
                "type": "function",
                "function": {"name": name, "description": description, "parameters": parameters},
            },
            "fn": fn,
        }

    def probe_live_endpoint(self) -> dict:
        url = f"{self.base_url}/api/tags" if self.api_mode == "ollama" else f"{self.base_url}/v1/models"
        try:
            req = urllib.request.Request(url, method="GET")
            with urllib.request.urlopen(req, timeout=min(3.0, self.timeout_sec)) as resp:
                data = json.loads(resp.read().decode("utf-8"))
                models = [m.get("name") or m.get("id") for m in (data.get("models") or data.get("data") or [])]
                return {
                    "available": True,
                    "engine_mode": "OLLAMA_LIVE" if self.api_mode == "ollama" else "OPENAI_COMPAT_LIVE",
                    "endpoint": url,
                    "models": models,
                    "error": None,
                }
        except Exception as exc:
            return {
                "available": False,
                "engine_mode": "DETERMINISTIC_SHADOW_ENGINE",
                "endpoint": url,
                "models": [],
                "error": f"{type(exc).__name__}: {exc}",
            }

    def _http_post(self, path: str, payload: dict) -> dict:
        req = urllib.request.Request(
            f"{self.base_url}{path}",
            data=json.dumps(payload).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=self.timeout_sec) as resp:
            return json.loads(resp.read().decode("utf-8"))

    def _execute_registered_tool(self, name: str, raw_args: Any, *, agent_name: str, task_id: int | None) -> str:
        if self.tool_registry is not None and agent_name:
            res = self.tool_registry.execute(agent_name=agent_name, tool_name=name, raw_args=raw_args, task_id=task_id)
            return json.dumps(res, default=str)
        entry = self._tools.get(name)
        if not entry:
            return json.dumps({"ok": False, "error": f"Unknown tool: {name}"})
        if isinstance(raw_args, str):
            try:
                args = json.loads(raw_args) if raw_args.strip() else {}
            except Exception:
                args = {}
        elif isinstance(raw_args, dict):
            args = raw_args
        else:
            args = {}
        try:
            return json.dumps({"ok": True, "result": entry["fn"](**args)}, default=str)
        except Exception as exc:
            return json.dumps({"ok": False, "error": f"{type(exc).__name__}: {exc}"})

    def chat_with_tools(
        self,
        messages: list[dict],
        *,
        max_turns: int = 4,
        allow_network: bool = True,
        agent_name: str = "",
        task_id: int | None = None,
        fmt: str | None = None,
        num_predict: int = 240,
        num_ctx: int = 2048,
        keep_alive: str = "5m",
    ) -> dict:
        if not allow_network:
            return {
                "engine_mode": "DETERMINISTIC_SHADOW_ENGINE",
                "used_fallback": True,
                "content": "Offline fallback explicitly requested by caller.",
                "tool_calls_executed": [],
                "latency_ms": 0.0,
                "gen_tok_s": None,
                "prompt_tok_s": None,
            }

        if self.tool_registry is not None and agent_name:
            tool_schemas = self.tool_registry.schemas_for_agent(agent_name)
        else:
            tool_schemas = [v["schema"] for v in self._tools.values()]

        convo = list(messages)
        executed = []
        t_start = time.perf_counter()
        total_eval = 0
        total_eval_ns = 0
        total_peval = 0
        total_peval_ns = 0

        try:
            for _ in range(max_turns):
                if self.api_mode == "ollama":
                    payload: dict[str, Any] = {
                        "model": self.model,
                        "messages": convo,
                        "stream": False,
                        "keep_alive": keep_alive,
                        "options": {"temperature": 0.1, "num_ctx": int(num_ctx), "num_predict": int(num_predict)},
                    }
                    if tool_schemas:
                        payload["tools"] = tool_schemas
                    if fmt and not tool_schemas:
                        payload["format"] = fmt
                    resp = self._http_post("/api/chat", payload)
                    total_eval += int(resp.get("eval_count") or 0)
                    total_eval_ns += int(resp.get("eval_duration") or 0)
                    total_peval += int(resp.get("prompt_eval_count") or 0)
                    total_peval_ns += int(resp.get("prompt_eval_duration") or 0)
                    msg = resp.get("message") or {}
                    tcalls = msg.get("tool_calls") or []
                    convo.append(msg)
                    if not tcalls:
                        return {
                            "engine_mode": "OLLAMA_LIVE",
                            "model": self.model,
                            "used_fallback": False,
                            "content": msg.get("content", ""),
                            "tool_calls_executed": executed,
                            "latency_ms": round((time.perf_counter() - t_start) * 1000.0, 2),
                            "eval_count": total_eval,
                            "gen_tok_s": round(total_eval / (total_eval_ns / 1e9), 2) if total_eval_ns > 0 else None,
                            "prompt_tok_s": round(total_peval / (total_peval_ns / 1e9), 2) if total_peval_ns > 0 else None,
                        }
                    for tc in tcalls:
                        fn_info = tc.get("function") or {}
                        fn_name = fn_info.get("name", "")
                        fn_args = fn_info.get("arguments", {})
                        out_str = self._execute_registered_tool(fn_name, fn_args, agent_name=agent_name, task_id=task_id)
                        executed.append({"name": fn_name, "arguments": fn_args, "output": out_str})
                        convo.append({"role": "tool", "content": out_str})
                else:
                    payload = {"model": self.model, "messages": convo}
                    if tool_schemas:
                        payload["tools"] = tool_schemas
                    resp = self._http_post("/v1/chat/completions", payload)
                    choice = (resp.get("choices") or [{}])[0]
                    msg = choice.get("message") or {}
                    tcalls = msg.get("tool_calls") or []
                    convo.append(msg)
                    if not tcalls:
                        return {
                            "engine_mode": "OPENAI_COMPAT_LIVE",
                            "model": self.model,
                            "used_fallback": False,
                            "content": msg.get("content", ""),
                            "tool_calls_executed": executed,
                            "latency_ms": round((time.perf_counter() - t_start) * 1000.0, 2),
                            "gen_tok_s": None,
                            "prompt_tok_s": None,
                        }
                    for tc in tcalls:
                        fn_info = tc.get("function") or {}
                        fn_name = fn_info.get("name", "")
                        fn_args = fn_info.get("arguments", "{}")
                        out_str = self._execute_registered_tool(fn_name, fn_args, agent_name=agent_name, task_id=task_id)
                        executed.append({"name": fn_name, "arguments": fn_args, "output": out_str})
                        convo.append({"role": "tool", "tool_call_id": tc.get("id", fn_name), "content": out_str})
        except Exception as exc:
            return {
                "engine_mode": "DETERMINISTIC_SHADOW_ENGINE",
                "used_fallback": True,
                "error": f"{type(exc).__name__}: {exc}",
                "content": "Endpoint unreachable; fail-closed fallback active.",
                "tool_calls_executed": executed,
                "latency_ms": round((time.perf_counter() - t_start) * 1000.0, 2),
                "gen_tok_s": None,
                "prompt_tok_s": None,
            }

        return {
            "engine_mode": "OLLAMA_LIVE" if executed else "DETERMINISTIC_SHADOW_ENGINE",
            "model": self.model,
            "used_fallback": not bool(executed),
            "content": "Max tool turns reached.",
            "tool_calls_executed": executed,
            "latency_ms": round((time.perf_counter() - t_start) * 1000.0, 2),
            "gen_tok_s": round(total_eval / (total_eval_ns / 1e9), 2) if total_eval_ns > 0 else None,
            "prompt_tok_s": round(total_peval / (total_peval_ns / 1e9), 2) if total_peval_ns > 0 else None,
        }
