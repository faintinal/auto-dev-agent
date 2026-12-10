#!/usr/bin/env python3
"""Antigravity Stop 结束钩子桥接。

复用 ~/.agent-framework/scripts/reply-language-check.py 的中文判据，
检查本轮最终回复与工具简介（toolSummary / Role）是否使用中文。
读取或解析失败一律放行（输出 {}，退出码恒为 0）。
"""

from __future__ import annotations

import importlib.util
import json
import os
import sys

ADAPTER_DIR = os.path.dirname(os.path.abspath(__file__))
FRAMEWORK_DIR = os.path.dirname(os.path.dirname(ADAPTER_DIR))
CHECKER_PATH = os.path.join(FRAMEWORK_DIR, "core", "scripts", "reply-language-check.py")


def _noop() -> int:
    sys.stdout.write("{}\n")
    return 0


def _load_checker():
    spec = importlib.util.spec_from_file_location("reply_language_check", CHECKER_PATH)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"cannot load {CHECKER_PATH}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _unquote(value: object) -> str:
    if not isinstance(value, str):
        return ""
    text = value.strip()
    if len(text) >= 2 and text[0] == '"' and text[-1] == '"':
        try:
            decoded = json.loads(text)
            if isinstance(decoded, str):
                return decoded.strip()
        except ValueError:
            pass
    return text


def _collect_turn(transcript_path: str, cjk_re) -> tuple[str, list[str]]:
    with open(transcript_path, encoding="utf-8") as fh:
        rows = [json.loads(line) for line in fh if line.strip()]

    texts: list[str] = []
    english: list[str] = []
    for row in reversed(rows):
        if not isinstance(row, dict):
            continue
        if row.get("type") in ("USER_INPUT", "SYSTEM_MESSAGE") or row.get("source") in ("USER_EXPLICIT", "SYSTEM"):
            break
        if row.get("source") != "MODEL" or row.get("type") == "GENERIC":
            continue

        content = row.get("content")
        if isinstance(content, str) and content.strip():
            texts.insert(0, content)

        tool_calls = row.get("tool_calls")
        if isinstance(tool_calls, list):
            for tc in reversed(tool_calls):
                if not isinstance(tc, dict):
                    continue
                args = tc.get("args")
                if not isinstance(args, dict):
                    continue
                for key in ("toolSummary", "Role"):
                    val = _unquote(args.get(key))
                    if val and not cjk_re.search(val):
                        english.insert(0, val)

    return "\n".join(texts), english


def main() -> int:
    try:
        payload = json.load(sys.stdin)
        if not isinstance(payload, dict):
            return _noop()
        if payload.get("continuationActive"):
            return _noop()
        term = payload.get("terminationReason")
        if term and term != "NO_TOOL_CALL":
            return _noop()
        transcript_path = payload.get("transcriptPath")
        if not isinstance(transcript_path, str) or not transcript_path or not os.path.isfile(transcript_path):
            return _noop()

        rlc = _load_checker()
        text, english = _collect_turn(transcript_path, rlc.CJK)
        if text and rlc.not_chinese(text):
            sys.stdout.write(json.dumps({"decision": "continue", "reason": rlc.REASON}, ensure_ascii=False) + "\n")
            return 0
        if english:
            reason = rlc.TOOL_REASON + "；本回合这几条：" + "；".join(english[:5])
            sys.stdout.write(json.dumps({"decision": "continue", "reason": reason}, ensure_ascii=False) + "\n")
            return 0
        return _noop()
    except Exception:
        return _noop()


if __name__ == "__main__":
    raise SystemExit(main())
