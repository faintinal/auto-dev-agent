#!/usr/bin/env python3
"""Antigravity 子目录 AGENTS.md 自动加载钩子（PostToolUse + PreInvocation）。

Antigravity 原生只从工作区根向上加载 AGENTS.md，不会向下加载子目录规则。
本脚本通过两阶段钩子自动补齐：
1. PostToolUse (read_file / write_file / edit_file): 收集目标文件所在子目录到工作区根
   之间（不含工作区根）所有尚未注入的 AGENTS.md，写入会话待注入队列；始终返回 {}。
2. PreInvocation: 读取并清空待注入队列，通过 injectSteps 的 systemMessage 注入并去重。
"""

from __future__ import annotations

import json
import os
import re
import sys
import tempfile

FILE_TOOLS = {"read_file", "write_file", "edit_file"}
MAX_RULE_BYTES = 24000
STATE_DIR = "/tmp"


def _noop() -> int:
    sys.stdout.write("{}\n")
    return 0


def _state_path(conversation_id: str) -> str:
    safe_id = re.sub(r"[^A-Za-z0-9_-]", "_", conversation_id or "default")
    return os.path.join(STATE_DIR, f"agy-agents-md-{safe_id}.json")


def _load_state(path: str) -> dict[str, list[str]]:
    try:
        with open(path, encoding="utf-8") as fh:
            data = json.load(fh)
        if isinstance(data, dict):
            injected = [p for p in data.get("injected", []) if isinstance(p, str)]
            pending = [p for p in data.get("pending", []) if isinstance(p, str)]
            return {"injected": injected, "pending": pending}
    except (OSError, ValueError):
        pass
    return {"injected": [], "pending": []}


def _save_state(path: str, state: dict[str, list[str]]) -> None:
    os.makedirs(os.path.dirname(path), exist_ok=True)
    fd, tmp_path = tempfile.mkstemp(prefix=".agy-agents-md-", suffix=".tmp", dir=os.path.dirname(path))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump(state, fh, ensure_ascii=False)
        os.replace(tmp_path, path)
    except Exception:
        try:
            os.unlink(tmp_path)
        except OSError:
            pass
        raise


def _deepest_workspace_root(target_real: str, payload: dict) -> str | None:
    candidates: list[str] = []
    ws_paths = payload.get("workspacePaths")
    if isinstance(ws_paths, list):
        candidates.extend(p for p in ws_paths if isinstance(p, str) and p)
    cwd = payload.get("cwd")
    if isinstance(cwd, str) and cwd:
        candidates.append(cwd)

    best: str | None = None
    for cand in candidates:
        cand_real = os.path.realpath(cand)
        try:
            if os.path.commonpath([cand_real, target_real]) == cand_real:
                if best is None or len(cand_real) > len(best):
                    best = cand_real
        except ValueError:
            continue
    return best


def _collect_subdir_agents(target_real: str, root_real: str) -> list[str]:
    found: list[str] = []
    cur = os.path.dirname(target_real)
    while cur and cur != root_real:
        try:
            if os.path.commonpath([root_real, cur]) != root_real:
                break
        except ValueError:
            break
        candidate = os.path.join(cur, "AGENTS.md")
        if os.path.isfile(candidate):
            found.append(os.path.realpath(candidate))
        parent = os.path.dirname(cur)
        if parent == cur:
            break
        cur = parent
    found.reverse()
    return found


def _handle_post_tool_use(payload: dict) -> int:
    tool_call = payload.get("toolCall")
    if not isinstance(tool_call, dict):
        return _noop()
    tool_name = str(tool_call.get("name", "")).lower()
    if tool_name not in FILE_TOOLS:
        return _noop()

    args = tool_call.get("args")
    if not isinstance(args, dict):
        return _noop()
    raw_path = args.get("Path")
    if not isinstance(raw_path, str) or not raw_path:
        return _noop()

    cwd = payload.get("cwd") if isinstance(payload.get("cwd"), str) else ""
    abs_path = raw_path if os.path.isabs(raw_path) else (os.path.join(cwd, raw_path) if cwd else os.path.abspath(raw_path))
    target_real = os.path.realpath(abs_path)

    root_real = _deepest_workspace_root(target_real, payload)
    if not root_real:
        return _noop()

    discovered = _collect_subdir_agents(target_real, root_real)
    if not discovered:
        return _noop()

    conv_id = str(payload.get("conversationId") or "default")
    st_path = _state_path(conv_id)
    state = _load_state(st_path)
    seen = set(state["injected"]) | set(state["pending"])
    added = [p for p in discovered if p not in seen]
    if added:
        state["pending"].extend(added)
        _save_state(st_path, state)
    return _noop()


def _truncate_rule(text: str) -> str:
    raw = text.encode("utf-8")
    if len(raw) <= MAX_RULE_BYTES:
        return text
    cut = raw[:MAX_RULE_BYTES].decode("utf-8", errors="ignore")
    if "\n" in cut:
        cut = cut.rsplit("\n", 1)[0]
    return cut + "\n...(已截断)"


def _display_path(rule_path: str, payload: dict) -> str:
    ws_paths = payload.get("workspacePaths")
    if isinstance(ws_paths, list):
        for ws in ws_paths:
            if isinstance(ws, str) and ws:
                ws_real = os.path.realpath(ws)
                try:
                    if os.path.commonpath([ws_real, rule_path]) == ws_real:
                        return os.path.relpath(rule_path, ws_real)
                except ValueError:
                    continue
    return rule_path


def _handle_pre_invocation(payload: dict) -> int:
    conv_id = str(payload.get("conversationId") or "default")
    st_path = _state_path(conv_id)
    if not os.path.exists(st_path):
        return _noop()

    state = _load_state(st_path)
    pending = state["pending"]
    if not pending:
        return _noop()

    injected_set = set(state["injected"])
    to_inject = [p for p in pending if p not in injected_set]
    for p in pending:
        if p not in injected_set:
            state["injected"].append(p)
            injected_set.add(p)
    state["pending"] = []
    _save_state(st_path, state)

    steps: list[dict] = []
    for rule_path in to_inject:
        try:
            with open(rule_path, encoding="utf-8") as fh:
                content = _truncate_rule(fh.read().strip())
        except OSError:
            continue
        if not content:
            continue
        label = _display_path(rule_path, payload)
        steps.append(
            {
                "systemMessage": {
                    "systemMessage": f"[子目录规则自动加载: {label}]\n\n{content}",
                }
            }
        )

    if not steps:
        return _noop()

    sys.stdout.write(json.dumps({"injectSteps": steps}, ensure_ascii=False) + "\n")
    return 0


def main() -> int:
    try:
        payload = json.load(sys.stdin)
        if not isinstance(payload, dict):
            return _noop()
        event = payload.get("hookEventName")
        if event == "PostToolUse":
            return _handle_post_tool_use(payload)
        if event == "PreInvocation":
            return _handle_pre_invocation(payload)
        return _noop()
    except Exception:
        return _noop()


if __name__ == "__main__":
    raise SystemExit(main())
