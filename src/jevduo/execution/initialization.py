"""Shared initialization for the public Python API and CLI."""

from __future__ import annotations

import atexit
import json
import os
import signal
import threading
from functools import wraps
from pathlib import Path


def _redact(text: str) -> str:
    for name in ("JEVDUO_API_KEY", "JEVDUO_JEV_CHAT_API_KEY", "JEVDUO_ROUTER_API_KEY", "TYPESAFE_API_KEY"):
        key = os.environ.get(name, "")
        if key:
            text = text.replace(key, "***")
    return text


_MISSING = "[missing tool output; the call did not produce a result]"
_FAULT_DIR: Path | None = None
_REPAIR_ENABLED = True


def _install_client_retry_limit() -> None:
    """Preserve an explicit zero across the installed NexAU SDK boundary."""
    from nexau.archs.llm.llm_config import LLMConfig

    original = LLMConfig.to_client_kwargs
    if getattr(original, "_jevduo_retry_limit", False):
        return

    @wraps(original)
    def client_kwargs(config):
        result = original(config)
        # NexAU checks truthiness and drops zero; OpenAI then silently uses its
        # own default retries, outside the orchestrator's request accounting.
        if config.max_retries is not None:
            result["max_retries"] = config.max_retries
        return result

    client_kwargs._jevduo_retry_limit = True
    LLMConfig.to_client_kwargs = client_kwargs


def _repair_tool_pairs(messages: list) -> tuple[list, int]:
    """按「紧邻」口径补齐 tool 回执，返回 (新列表, 修补数)。

    网关（k3.1-pro）对 OpenAI Chat 格式的校验是位置相关的，报错原文：
    "an assistant message with 'tool_calls' must be followed by tool messages
    responding to each 'tool_call_id' ... did not have response messages: wait:392"。
    其中 392 是请求内 tool_call 的累计序号。

    因此「id 在列表里出现过」不等于合格：回执被挪到别处、或整轮回执没进请求，
    都会 400。这里逐轮检查紧跟其后的连续 tool 段，缺的补上、错位的搬回来。
    补出来的消息必须紧跟本轮已有回执之后，追加到列表末尾同样会被拒绝
    （已用真网关验证：末尾追加 400，紧跟轮次 200）。
    """
    if not isinstance(messages, list):
        return messages, 0

    positions: dict[str, list[int]] = {}
    for index, message in enumerate(messages):
        if isinstance(message, dict) and message.get("role") == "tool":
            call_id = message.get("tool_call_id")
            if isinstance(call_id, str) and call_id:
                positions.setdefault(call_id, []).append(index)

    total = len(messages)
    moved: set[int] = set()
    # 键是「插在原始列表的哪个下标之后」，值是要插入的消息
    inserts: dict[int, list] = {}
    repaired_count = 0

    for index, message in enumerate(messages):
        if not isinstance(message, dict) or message.get("role") != "assistant":
            continue
        calls = [
            call.get("id")
            for call in (message.get("tool_calls") or [])
            if isinstance(call, dict) and isinstance(call.get("id"), str) and call["id"]
        ]
        if not calls:
            continue
        cursor = index + 1
        covered: list = []
        while (
            cursor < total and isinstance(messages[cursor], dict) and messages[cursor].get("role") == "tool"
        ):
            covered.append(messages[cursor].get("tool_call_id"))
            cursor += 1
        additions = []
        for call_id in calls:
            if call_id in covered:
                continue
            later = [pos for pos in positions.get(call_id, []) if pos >= cursor and pos not in moved]
            if later:
                # 回执存在但错位：搬到本轮后面，别让它留在远处
                additions.append(messages[later[0]])
                moved.add(later[0])
            else:
                additions.append({"role": "tool", "tool_call_id": call_id, "content": _MISSING})
            repaired_count += 1
        if additions:
            inserts[cursor - 1] = additions

    if not repaired_count:
        return messages, 0

    repaired: list = []
    for index, message in enumerate(messages):
        if index in moved:
            continue
        repaired.append(message)
        repaired.extend(inserts.get(index, ()))
    print(json.dumps({"event": "tool_pair_repair", "count": repaired_count}, ensure_ascii=False), flush=True)
    return repaired, repaired_count


def _dump_fault(messages: list) -> None:
    """把出站消息的结构落一份现场：只为定位，不含正文与图片。"""
    if _FAULT_DIR is None:
        return
    shape = []
    for index, message in enumerate(messages):
        if not isinstance(message, dict):
            shape.append({"index": index, "role": type(message).__name__})
            continue
        item = {"index": index, "role": message.get("role")}
        calls = message.get("tool_calls") or []
        if calls:
            item["tool_calls"] = [call.get("id") for call in calls if isinstance(call, dict)]
        if message.get("tool_call_id"):
            item["tool_call_id"] = message["tool_call_id"]
        content = message.get("content")
        item["content_chars"] = len(content) if isinstance(content, str) else type(content).__name__
        shape.append(item)
    path = _FAULT_DIR / "tool_pair_fault.json"
    try:
        path.write_text(json.dumps(shape, ensure_ascii=False, indent=2), encoding="utf-8")
        print(json.dumps({"event": "tool_pair_fault", "path": str(path)}, ensure_ascii=False), flush=True)
    except OSError:
        pass


def _install_tool_pair_repair(enabled: bool, fault_dir: Path | None = None) -> None:
    """在 NexAU 的模型调用入口外面包一层，出站前补齐 tool 回执。"""
    global _FAULT_DIR, _REPAIR_ENABLED
    _FAULT_DIR = fault_dir
    _REPAIR_ENABLED = enabled
    from nexau.archs.main_sub.execution import llm_caller

    original = llm_caller.call_llm_with_different_client
    if getattr(original, "_jevduo_tool_pairs", False):
        return

    def guarded(client, llm_config, kwargs, **extra):
        messages, count = (
            _repair_tool_pairs(kwargs.get("messages") or [])
            if _REPAIR_ENABLED
            else (kwargs.get("messages") or [], 0)
        )
        if count:
            kwargs = {**kwargs, "messages": messages}
        try:
            return original(client, llm_config, kwargs, **extra)
        except Exception as error:
            # 网关仍拒收时留下现场，避免下次还要靠猜
            if "did not have response messages" in str(error):
                _dump_fault(kwargs.get("messages") or [])
            raise

    guarded._jevduo_tool_pairs = True
    guarded.__wrapped__ = original
    llm_caller.call_llm_with_different_client = guarded


def _prepare_cleanup_registration() -> None:
    """Prime the pinned SDK without letting later Agent construction steal signals.

    NexAU CleanupManager normally installs SIGTERM/SIGINT during the first Agent
    constructor and re-emits the signal after synchronous cleanup. Harness owns
    cancellation/drain and Result instead; retain SDK cleanup via atexit.
    """
    from nexau.archs.main_sub.utils.cleanup_manager import CleanupManager
    from nexau.archs.platform.process_compat import supported_cleanup_signals

    manager = CleanupManager()
    if manager._cleanup_registered:
        return
    if threading.current_thread() is not threading.main_thread():
        manager._register_cleanup_handlers()
        return
    previous = {sig: signal.getsignal(sig) for sig in supported_cleanup_signals()}
    try:
        manager._register_cleanup_handlers()
    finally:
        for sig, handler in previous.items():
            signal.signal(sig, handler)
    atexit.register(manager._cleanup_sandbox)
    atexit.register(manager._cleanup_all_agents)


def initialize(*, tool_pair_repair: bool = True, fault_dir: Path | None = None) -> None:
    _prepare_cleanup_registration()
    _install_client_retry_limit()
    _install_tool_pair_repair(tool_pair_repair, fault_dir)
