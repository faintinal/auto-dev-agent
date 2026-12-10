#!/usr/bin/env python3
"""拦截规则三层回归测试：通用核心语料 + 已启用语言包语料 + 项目叠加语料。

每条样本声明期望放行还是拦截、由哪条规则拦，并对多个终端的工具名各跑一遍，
保证 Claude Code / DSH / Antigravity 对同一条命令得到相同判定。
用法：
  python3 core/guard/run-tests.py [--project-dir <项目目录>] [--pack <语言包名>]...
"""

from __future__ import annotations

import argparse
import contextlib
import io
import json
import os
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
FW_ROOT = HERE.parents[1]
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(FW_ROOT / "core" / "config"))

import guard  # noqa: E402
import project_config  # noqa: E402

CORE_CASES = HERE / "tests" / "cases.json"


def load_cases(path: Path) -> list[dict]:
    with path.open(encoding="utf-8") as handle:
        return json.load(handle)["cases"]


def run_suite(cases: list[dict], label: str, cwd: str, rules: list[guard.Rule]) -> tuple[int, int]:
    passed = 0
    failed = 0
    for case in cases:
        results = {}
        for tool in case["tools"]:
            payload = {
                "hook_event_name": "PreToolUse",
                "tool_name": tool,
                "tool_input": case["tool_input"],
                "cwd": cwd,
                "project_root": cwd,
            }
            results[tool] = sorted(rule.name for rule in guard.evaluate(payload, rules=rules))

        distinct = {tuple(names) for names in results.values()}
        summary = json.dumps(case["tool_input"], ensure_ascii=False)[:100]

        if len(distinct) > 1:
            failed += 1
            print(f"  失败 [{label}/{case['rule']}] 各终端工具名判定不一致: {results}")
            print(f"       {summary}")
            continue

        hits = next(iter(distinct))
        if case["expect"] == "deny":
            expected = set(case.get("by", [case["rule"]]))
            if expected.issubset(set(hits)):
                passed += 1
            else:
                failed += 1
                print(
                    f"  失败 [{label}/{case['rule']}] 期望拦截方 {sorted(expected)}，实际 {list(hits) or '放行'}"
                )
                print(f"       {summary}")
        else:
            if not hits:
                passed += 1
            else:
                failed += 1
                print(f"  失败 [{label}/{case['rule']}] 期望放行，实际被 {list(hits)} 拦下")
                print(f"       {summary}")
    return passed, failed


def check_completeness(rules: list[guard.Rule], cases: list[dict], label: str) -> tuple[int, int]:
    """完整性守卫：每条已加载规则在对应语料中至少有 1 条 deny 用例和 1 条 allow 用例。"""
    deny_rules: set[str] = set()
    allow_rules: set[str] = set()
    for case in cases:
        if case.get("expect") == "deny":
            deny_rules.update(case.get("by", [case["rule"]]))
        else:
            allow_rules.add(case["rule"])

    missing: list[str] = []
    for rule in sorted(rules, key=lambda r: r.name):
        lacks: list[str] = []
        if rule.name not in deny_rules:
            lacks.append("deny")
        if rule.name not in allow_rules:
            lacks.append("allow")
        if lacks:
            missing.append(f"{rule.name}（缺少 {'/'.join(lacks)}）")

    if missing:
        print(f"  失败 [完整性守卫/{label}] 以下规则缺少正反用例：{', '.join(missing)}")
        return 0, len(missing)
    print(f"完整性守卫（{label}）：{len(rules)} 条规则均具备 deny 与 allow 用例")
    return 1, 0


def selftest_broken_rule() -> bool:
    with tempfile.TemporaryDirectory() as directory:
        rule_head = "---\nname: {name}\nenabled: true\ntarget: command\naction: block\npattern: {pattern}\n---\n\nx\n"
        for name, pattern in (("Z-broken", "(unclosed"), ("Z-working", "<CMD>zz-probe-cmd\\b")):
            with open(os.path.join(directory, f"{name}.md"), "w", encoding="utf-8") as handle:
                handle.write(rule_head.format(name=name, pattern=pattern))
        rules = guard.load_rules({}, directories=[directory])
        payload = {"tool_name": "Bash", "tool_input": {"command": "ls && zz-probe-cmd x"}}
        stderr = io.StringIO()
        with contextlib.redirect_stderr(stderr):
            hits = [rule.name for rule in guard.evaluate(payload, rules=rules)]
    ok = hits == ["Z-working"] and "Z-broken" in stderr.getvalue()
    print(f"坏规则自测：{'通过' if ok else '失败'}（命中 {hits}）")
    return ok


def selftest_duplicate_rule() -> bool:
    with tempfile.TemporaryDirectory() as dir1, tempfile.TemporaryDirectory() as dir2:
        body = "---\nname: Z-dup\nenabled: true\ntarget: command\naction: block\npattern: <CMD>zz-dup\n---\n\nx\n"
        for directory in (dir1, dir2):
            with open(os.path.join(directory, "Z-dup.md"), "w", encoding="utf-8") as handle:
                handle.write(body)
        stderr = io.StringIO()
        with contextlib.redirect_stderr(stderr):
            rules = guard.load_rules({}, directories=[dir1, dir2])
    ok = len(rules) == 1 and "Z-dup" in stderr.getvalue() and "duplicate" in stderr.getvalue()
    print(f"同名规则警告自测：{'通过' if ok else '失败'}")
    return ok


def main() -> int:
    parser = argparse.ArgumentParser(description="拦截规则三层回归测试")
    parser.add_argument("--project-dir", default=None, help="测试指定项目的叠加规则")
    parser.add_argument("--pack", action="append", default=[], help="测试指定语言包（可重复）")
    parser.add_argument("--all-packs", action="store_true", help="测试仓库内全部内置语言包")
    args = parser.parse_args()

    total_passed = 0
    total_failed = 0

    # 1. 核心底座规则（独立评估，不受项目叠加干扰）
    core_rules = guard.load_rules({}, directories=[str(HERE / "rules")])
    print(f"核心底座规则 {len(core_rules)} 条：{', '.join(sorted(r.name for r in core_rules))}")
    cases = load_cases(CORE_CASES)
    p, f = run_suite(cases, "核心底座", "/path/to/your-project", core_rules)
    total_passed += p
    total_failed += f
    print(f"核心底座语料 {len(cases)} 条：通过 {p}，失败 {f}")
    cp, cf = check_completeness(core_rules, cases, "核心底座")
    total_passed += cp
    total_failed += cf

    # 2. 内置语言包规则
    pack_names = list(args.pack)
    if args.all_packs or (not pack_names and not args.project_dir):
        packs_dir = FW_ROOT / "packs"
        if packs_dir.is_dir():
            for child in sorted(packs_dir.iterdir()):
                if (child / "guard" / "rules").is_dir() and child.name not in pack_names:
                    pack_names.append(child.name)

    for pack_name in pack_names:
        pack_rules_dir = FW_ROOT / "packs" / pack_name / "guard" / "rules"
        pack_cases_file = FW_ROOT / "packs" / pack_name / "guard" / "tests" / "cases.json"
        if not pack_rules_dir.is_dir():
            continue
        pack_only_rules = guard.load_rules({}, directories=[str(pack_rules_dir)])
        combined_rules = guard.load_rules({}, directories=[str(HERE / "rules"), str(pack_rules_dir)])
        print(f"\n语言包 [{pack_name}] 规则 {len(pack_only_rules)} 条")
        if pack_cases_file.is_file():
            pcases = load_cases(pack_cases_file)
            p, f = run_suite(pcases, f"语言包:{pack_name}", "/path/to/your-project", combined_rules)
            total_passed += p
            total_failed += f
            print(f"语言包 [{pack_name}] 语料 {len(pcases)} 条：通过 {p}，失败 {f}")
            cp, cf = check_completeness(pack_only_rules, pcases, f"语言包:{pack_name}")
            total_passed += cp
            total_failed += cf

    # 3. 项目叠加层规则（可选）
    if args.project_dir:
        proj = Path(args.project_dir).resolve()
        cfg = project_config.load_config(proj)
        rule_dirs = [str(d) for d in project_config.resolve_guard_rule_dirs(cfg)]
        all_rules = guard.load_rules({}, directories=rule_dirs)
        print(f"\n项目叠加模式 [{proj.name}] 共加载 {len(all_rules)} 条规则")
        for rel in cfg["guard"].get("extra_cases_files", []):
            cpath = Path(rel) if Path(rel).is_absolute() else (proj / rel)
            if not cpath.is_file():
                continue
            jcases = load_cases(cpath)
            p, f = run_suite(jcases, f"项目:{proj.name}", str(proj), all_rules)
            total_passed += p
            total_failed += f
            print(f"项目 [{proj.name}] 语料 {len(jcases)} 条：通过 {p}，失败 {f}")

    print()
    for selftest in (selftest_broken_rule, selftest_duplicate_rule):
        if selftest():
            total_passed += 1
        else:
            total_failed += 1

    print()
    if total_failed:
        print(f"共 {total_passed + total_failed} 条，失败 {total_failed} 条")
        return 1
    print(f"全部通过（{total_passed} 条）")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
