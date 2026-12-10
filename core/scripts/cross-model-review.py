#!/usr/bin/env python3
"""统一多模型交叉复审调度器（原生多模型 / 外部终端桥接 / 单模型独立视角优雅降级）。

用法：
  python3 core/scripts/cross-model-review.py <工作区路径> --risk "<本次关键业务风险>" --scope "<验收条目范围>" [--mode auto|native|bridge|fallback]
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
FW_ROOT = HERE.parents[1]
sys.path.insert(0, str(FW_ROOT / "core" / "config"))

import project_config  # noqa: E402


def choose_mode(requested: str, cfg: dict) -> str:
    if requested != "auto":
        return requested
    cm = cfg.get("models", {}).get("cross_model", {})
    strategy = cm.get("strategy", "auto")
    if strategy in ("native", "bridge", "fallback"):
        return strategy
    bridge = cm.get("bridge", "off")
    if bridge and bridge != "off":
        bridge_script = FW_ROOT / "bridges" / bridge / "dispatch-dsh.sh"
        if bridge_script.is_file():
            return "bridge"
    # 检测是否在支持多模型群组的环境里
    if os.environ.get("ANTIGRAVITY_SESSION") or cfg.get("models", {}).get("mode") == "native-multi":
        return "native"
    return "fallback"


def build_review_prompt(wt: Path, cfg: dict, risk: str, scope: str, mode: str) -> str:
    risk_label = cfg.get("risk", {}).get("label", "关键业务风险")
    base_branch = cfg.get("default_branch", "main")
    mode_note = {
        "native": "【复审模式：原生多模型交叉复审】请由与主开发不同家族的模型独立完成本轮审核。",
        "bridge": "【复审模式：外部终端跨模型桥接复审】已通过外部终端桥接通道投递给异构模型。",
        "fallback": "【复审模式：单模型独立视角复审（优雅降级）】当前环境未配置第二模型家族或外部桥接，请在全新独立子会话中以严苛审核视角审查，并在报告头部显式标注单模型降级。",
    }[mode]

    return (
        f"# 独立综合复审工单\n\n"
        f"{mode_note}\n\n"
        f"- 工作区：`{wt}`\n"
        f"- 对比分支：`{base_branch}`\n"
        f"- 本次验收范围：{scope}\n"
        f"- 本次重点{risk_label}：{risk}\n\n"
        f"## 审查重点\n"
        f"1. 核对相对 `{base_branch}` 的全部改动是否严格对齐验收清单，有无越界改动或遗漏边界。\n"
        f"2. 重点排查上述「{risk_label}」是否存在静默失败、数据损坏、并发竞态或不可逆风险。\n"
        f"3. 核对测试是否真正具备判别力（而非只凑覆盖率数字）。\n"
        f"4. 按 `{FW_ROOT / 'core' / 'templates' / 'review-report.md'}` 格式输出审查结论与可验证依据。\n"
    )


def main() -> int:
    parser = argparse.ArgumentParser(description="统一多模型交叉复审调度器")
    parser.add_argument("worktree", help="功能工作区或项目目录绝对路径")
    parser.add_argument("--risk", required=True, help="本次改动特有的关键业务风险描述")
    parser.add_argument("--scope", required=True, help="本次验收范围说明")
    parser.add_argument("--mode", choices=("auto", "native", "bridge", "fallback"), default="auto")
    parser.add_argument("--out", default=None, help="审核工单输出路径（默认写入工作区 .dispatch/cross-model-order.md）")
    parser.add_argument("--dry-run", action="store_true", help="只生成工单与执行计划，不触发外部桥接")
    args = parser.parse_args()

    wt = Path(args.worktree).resolve()
    cfg = project_config.load_config(wt)
    mode = choose_mode(args.mode, cfg)

    out_path = Path(args.out) if args.out else (wt / ".dispatch" / "cross-model-order.md")
    out_path.parent.mkdir(parents=True, exist_ok=True)
    prompt = build_review_prompt(wt, cfg, args.risk, args.scope, mode)
    out_path.write_text(prompt, encoding="utf-8")

    result = {
        "mode": mode,
        "order_file": str(out_path),
        "project_name": cfg.get("project_name", ""),
        "risk_label": cfg.get("risk", {}).get("label", "关键业务风险"),
    }

    if mode == "bridge" and not args.dry_run:
        bridge = cfg.get("models", {}).get("cross_model", {}).get("bridge", "dsh-desktop")
        bridge_entry = FW_ROOT / "bridges" / bridge / "dispatch-dsh.sh"
        if bridge_entry.is_file():
            proc = subprocess.run(["bash", str(bridge_entry), str(out_path)], check=False)
            result["bridge_exit_code"] = proc.returncode
            print(json.dumps(result, ensure_ascii=False, indent=2))
            return proc.returncode
        # 桥接器缺失时优雅降级
        result["mode"] = "fallback"
        result["note"] = f"桥接器 {bridge} 不可用，已自动降级为单模型独立视角复审"

    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
