#!/usr/bin/env python3
"""项目薄配置加载器（不看代码的自动开发 Agent 统一配置入口）。

任何接入项目只需在仓库根目录放置 `.auto-dev/config.json`（或 `auto-dev.json`），
即可声明目录映射、启用的语言门禁包、高风险模块、多模型复审策略与项目扩展拦截规则。
未提供配置文件时返回安全默认值，支持零配置平滑运行与优雅降级。
"""

from __future__ import annotations

import argparse
import copy
import json
import os
import sys
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parent
FRAMEWORK_ROOT = HERE.parents[1]
DEFAULT_CONFIG_PATH = HERE / "default-config.json"

CONFIG_CANDIDATES = (
    Path(".auto-dev") / "config.json",
    Path("auto-dev.json"),
)


def _deep_merge(base: dict[str, Any], override: dict[str, Any]) -> dict[str, Any]:
    merged = copy.deepcopy(base)
    for key, value in override.items():
        if isinstance(value, dict) and isinstance(merged.get(key), dict):
            merged[key] = _deep_merge(merged[key], value)
        else:
            merged[key] = copy.deepcopy(value)
    return merged


def load_defaults() -> dict[str, Any]:
    with DEFAULT_CONFIG_PATH.open(encoding="utf-8") as handle:
        data = json.load(handle)
    data["framework_root"] = str(FRAMEWORK_ROOT)
    return data


def find_project_root(start_dir: str | Path | None = None) -> Path | None:
    """从指定目录向上查找项目根（优先配置标记，其次 .git）。"""
    env_dir = os.environ.get("AUTO_DEV_PROJECT_DIR") or os.environ.get("CLAUDE_PROJECT_DIR")
    base = Path(start_dir) if start_dir else Path(env_dir) if env_dir else Path.cwd()
    cur = base.resolve()
    if cur.is_file():
        cur = cur.parent

    git_fallback: Path | None = None
    while True:
        for rel in CONFIG_CANDIDATES:
            if (cur / rel).is_file():
                return cur
        if (cur / "agent-framework" / "guard" / "rules").is_dir():
            return cur
        if git_fallback is None and (cur / ".git").exists():
            git_fallback = cur
        if cur.parent == cur:
            return git_fallback
        cur = cur.parent


def find_config_file(project_root: Path | None) -> Path | None:
    if project_root is None:
        return None
    for rel in CONFIG_CANDIDATES:
        candidate = project_root / rel
        if candidate.is_file():
            return candidate
    return None


def auto_detect_packs(project_root: Path | None) -> list[str]:
    """未显式声明 packs 时，按项目文件特征自动探测内置语言包。"""
    if project_root is None:
        return []
    detected: list[str] = []
    py_markers = ("pyproject.toml", "requirements.txt", "setup.py", "ruff.toml")
    if any((project_root / m).exists() for m in py_markers):
        detected.append("python-web")
    return detected


def load_config(project_dir: str | Path | None = None) -> dict[str, Any]:
    defaults = load_defaults()
    project_root = find_project_root(project_dir)
    config_file = find_config_file(project_root)

    user_cfg: dict[str, Any] = {}
    if config_file is not None:
        with config_file.open(encoding="utf-8") as handle:
            raw = json.load(handle)
            if isinstance(raw, dict):
                user_cfg = raw

    cfg = _deep_merge(defaults, user_cfg)
    if not cfg.get("framework_root"):
        cfg["framework_root"] = str(FRAMEWORK_ROOT)
    else:
        fw = Path(cfg["framework_root"])
        if not fw.is_absolute() and project_root is not None:
            cfg["framework_root"] = str((project_root / fw).resolve())

    if project_root is not None:
        cfg["_project_root"] = str(project_root)
        if not cfg.get("project_name"):
            cfg["project_name"] = project_root.name
    else:
        cfg["_project_root"] = ""

    cfg["_config_file"] = str(config_file) if config_file else ""

    if "packs" not in user_cfg and not cfg["packs"]:
        cfg["packs"] = auto_detect_packs(project_root)

    # 兼容既有项目使用 agent-framework/guard/rules 的目录形态
    if project_root is not None:
        extra_rules = list(cfg["guard"].get("extra_rules_dirs", []))
        legacy_rules = "agent-framework/guard/rules"
        if (project_root / legacy_rules).is_dir() and legacy_rules not in extra_rules:
            extra_rules.append(legacy_rules)
        cfg["guard"]["extra_rules_dirs"] = extra_rules

        extra_cases = list(cfg["guard"].get("extra_cases_files", []))
        legacy_cases = "agent-framework/guard/tests/cases.json"
        if (project_root / legacy_cases).is_file() and legacy_cases not in extra_cases:
            extra_cases.append(legacy_cases)
        cfg["guard"]["extra_cases_files"] = extra_cases

    return cfg


def resolve_pack_dirs(cfg: dict[str, Any]) -> list[Path]:
    fw_root = Path(cfg["framework_root"])
    result: list[Path] = []
    for name in cfg.get("packs", []):
        pack_dir = fw_root / "packs" / str(name)
        if pack_dir.is_dir():
            result.append(pack_dir)
    return result


def resolve_guard_rule_dirs(cfg: dict[str, Any]) -> list[Path]:
    fw_root = Path(cfg["framework_root"])
    dirs: list[Path] = []
    core_rules = fw_root / "core" / "guard" / "rules"
    if core_rules.is_dir():
        dirs.append(core_rules)
    for pack_dir in resolve_pack_dirs(cfg):
        pack_rules = pack_dir / "guard" / "rules"
        if pack_rules.is_dir():
            dirs.append(pack_rules)
    project_root = Path(cfg["_project_root"]) if cfg.get("_project_root") else None
    if project_root is not None:
        for rel in cfg.get("guard", {}).get("extra_rules_dirs", []):
            p = Path(rel)
            full = p if p.is_absolute() else (project_root / p)
            if full.is_dir() and full not in dirs:
                dirs.append(full)
    return dirs


def get_nested(data: dict[str, Any], dotted_key: str) -> Any:
    cur: Any = data
    for part in dotted_key.split("."):
        if isinstance(cur, dict) and part in cur:
            cur = cur[part]
        else:
            return None
    return cur


def main() -> int:
    parser = argparse.ArgumentParser(description="读取并解析项目薄配置")
    parser.add_argument("--project-dir", default=None, help="项目目录（默认当前目录）")
    parser.add_argument("--get", default=None, help="按点号路径读取字段，例如 dirs.delivery_records")
    parser.add_argument("--json", action="store_true", help="输出完整 JSON")
    args = parser.parse_args()

    cfg = load_config(args.project_dir)
    if args.get:
        val = get_nested(cfg, args.get)
        if val is None:
            return 1
        if isinstance(val, (dict, list)):
            print(json.dumps(val, ensure_ascii=False))
        else:
            print(val)
        return 0

    print(json.dumps(cfg, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
