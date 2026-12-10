#!/usr/bin/env python3
"""Antigravity PreToolUse 拦截桥接。

将 Antigravity 的工具调用参数归一化后交给中立拦截器 ~/.agent-framework/guard/guard.py，
命中阻断规则时返回 deny；放行时不输出任何内容（Antigravity 将空 {} 视为拒绝）。
执行失败时按拦截处理（fail-closed）。
"""

from __future__ import annotations

import importlib.util
import json
import os
import sys

ADAPTER_DIR = os.path.dirname(os.path.abspath(__file__))
FRAMEWORK_DIR = os.path.dirname(os.path.dirname(ADAPTER_DIR))
GUARD_PATH = os.path.join(FRAMEWORK_DIR, "core", "guard", "guard.py")


def _load_guard():
    spec = importlib.util.spec_from_file_location("agent_framework_guard", GUARD_PATH)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"cannot load {GUARD_PATH}")
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def _deny(reason: str) -> int:
    sys.stdout.write(json.dumps({"decision": "deny", "reason": reason}, ensure_ascii=False) + "\n")
    return 0


def _find_project_root(candidates: list[str], rules_subpath: str) -> str | None:
    for candidate in candidates:
        if not isinstance(candidate, str) or not candidate:
            continue
        current = os.path.abspath(candidate)
        if os.path.isfile(current):
            current = os.path.dirname(current)
        while True:
            if os.path.isdir(os.path.join(current, rules_subpath)):
                return current
            parent = os.path.dirname(current)
            if parent == current:
                break
            current = parent
    return None


def _normalize_tool(tool_name: str, args: dict) -> tuple[str, dict] | None:
    if tool_name == "run_command":
        cmd = args.get("CommandLine")
        return ("run_command", {"command": cmd if isinstance(cmd, str) else ""})
    if tool_name == "write_file":
        path = args.get("Path")
        content = args.get("Content")
        return (
            "write",
            {
                "file_path": path if isinstance(path, str) else "",
                "content": content if isinstance(content, str) else "",
            },
        )
    if tool_name == "edit_file":
        path = args.get("Path")
        edits = args.get("Edits")
        if isinstance(edits, list) and edits:
            old_parts: list[str] = []
            new_parts: list[str] = []
            for item in edits:
                if not isinstance(item, dict):
                    continue
                t = item.get("Target")
                r = item.get("Replacement")
                if isinstance(t, str):
                    old_parts.append(t)
                if isinstance(r, str):
                    new_parts.append(r)
            return (
                "edit",
                {
                    "file_path": path if isinstance(path, str) else "",
                    "old_string": "\n".join(old_parts),
                    "new_string": "\n".join(new_parts),
                },
            )
        target = args.get("Target")
        replacement = args.get("Replacement")
        return (
            "edit",
            {
                "file_path": path if isinstance(path, str) else "",
                "old_string": target if isinstance(target, str) else "",
                "new_string": replacement if isinstance(replacement, str) else "",
            },
        )
    return None


def main() -> int:
    try:
        raw = sys.stdin.read()
        payload = json.loads(raw)
        if not isinstance(payload, dict):
            return _deny("guard 桥接输入不是 JSON 对象，按拦截处理")

        tool_call = payload.get("toolCall")
        if not isinstance(tool_call, dict):
            return 0
        tool_name = str(tool_call.get("name", "")).lower()
        args = tool_call.get("args")
        if not isinstance(args, dict):
            args = {}

        normalized = _normalize_tool(tool_name, args)
        if normalized is None:
            return 0
        mapped_name, mapped_input = normalized

        guard = _load_guard()

        cwd = payload.get("cwd") if isinstance(payload.get("cwd"), str) else ""
        workspace_paths = payload.get("workspacePaths")
        ws_list = [p for p in workspace_paths if isinstance(p, str)] if isinstance(workspace_paths, list) else []

        candidates: list[str] = []
        if cwd:
            candidates.append(cwd)
        candidates.extend(ws_list)
        file_path = mapped_input.get("file_path")
        if isinstance(file_path, str) and file_path:
            abs_file = file_path if os.path.isabs(file_path) or not cwd else os.path.join(cwd, file_path)
            candidates.append(os.path.dirname(abs_file))

        project_root = (
            _find_project_root(candidates, guard.PROJECT_RULES_SUBPATH)
            or _find_project_root(candidates, getattr(guard, "LEGACY_PROJECT_RULES_SUBPATH", "agent-framework/guard/rules"))
        )
        if project_root:
            os.environ["CLAUDE_PROJECT_DIR"] = project_root
            resolved_cwd = project_root
        else:
            resolved_cwd = cwd or (ws_list[0] if ws_list else os.getcwd())

        guard_payload = {
            "hook_event_name": "PreToolUse",
            "tool_name": mapped_name,
            "tool_input": mapped_input,
            "cwd": resolved_cwd,
        }
        hits = guard.evaluate(guard_payload)
        response = guard.build_response(hits)
        if response is not None:
            specific = response.get("hookSpecificOutput") or {}
            if specific.get("permissionDecision") == "deny":
                reason = specific.get("permissionDecisionReason") or "blocked by guard"
                return _deny(str(reason))
        return 0
    except Exception as exc:
        return _deny(f"guard 桥接执行失败，按拦截处理: {type(exc).__name__}: {exc}")


if __name__ == "__main__":
    raise SystemExit(main())
