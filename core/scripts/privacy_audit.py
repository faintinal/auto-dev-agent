#!/usr/bin/env python3
"""开源仓库敏感与私有信息零泄露审计脚本。

扫描目标仓库全部文本文件，确保不包含真实服务器 IP、个人本机路径、
私有业务项目名、生产服务器别名或个人专用工具引用。
"""

from __future__ import annotations

import argparse
import os
import re
import sys
from pathlib import Path

DEFAULT_RULES: list[tuple[str, re.Pattern[str]]] = [
    ("生产服务器公网IP", re.compile(r"8\.135\.60\.64")),
    ("个人本机用户名路径", re.compile(r"/Users/edy\b")),
    ("生产服务器别名或远端目录", re.compile(r"signals-server|/root/signals")),
    ("私有交易业务模块名", re.compile(r"\b(?:ib_trading|ib-gateway|signal_pipeline|paper_positions|instruments\.sqlite|1_daily_prices|2_biday_prices|FactSet|QuantConnect)\b")),
    ("私有项目名", re.compile(r"(?<![a-zA-Z0-9_-])signals(?![a-zA-Z0-9_-])")),
    ("个人私有工具引用", re.compile(r"\b(?:baota|ginkgo|youtube-download)\b|宝塔", re.IGNORECASE)),
    ("硬编码本地投递端口", re.compile(r":3082\b|port\s*[:=]\s*3082\b")),
]

SKIP_DIRS = {".git", "__pycache__", ".venv", ".pytest_cache", "node_modules"}
SKIP_EXTS = {".pyc", ".png", ".jpg", ".jpeg", ".gif", ".pdf", ".ico", ".woff", ".woff2"}


def scan_repo(root: Path) -> list[tuple[str, int, str, str]]:
    findings: list[tuple[str, int, str, str]] = []
    self_path = Path(__file__).resolve()
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = sorted(d for d in dirnames if d not in SKIP_DIRS)
        for fn in sorted(filenames):
            full = Path(dirpath) / fn
            if full.resolve() == self_path:
                continue
            if full.suffix.lower() in SKIP_EXTS or fn == ".DS_Store":
                continue
            try:
                text = full.read_text(encoding="utf-8")
            except (OSError, UnicodeDecodeError):
                continue
            rel = str(full.relative_to(root))
            for lineno, line in enumerate(text.splitlines(), 1):
                for label, pattern in DEFAULT_RULES:
                    if pattern.search(line):
                        findings.append((rel, lineno, label, line.strip()[:120]))
    return findings


def main() -> int:
    parser = argparse.ArgumentParser(description="扫描开源仓库是否残留敏感或私有信息")
    parser.add_argument("target", nargs="?", default=str(Path(__file__).resolve().parents[2]))
    args = parser.parse_args()

    root = Path(args.target).resolve()
    findings = scan_repo(root)
    if findings:
        print(f"敏感信息审计失败：共发现 {len(findings)} 处命中")
        for rel, lineno, label, snippet in findings[:80]:
            print(f"  [{label}] {rel}:{lineno} -> {snippet}")
        if len(findings) > 80:
            print(f"  ... 其余 {len(findings) - 80} 处略")
        return 1
    print(f"敏感信息审计通过：{root} 未发现敏感或私有信息残留")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
