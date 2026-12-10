#!/usr/bin/env python3
"""项目薄配置加载器单元测试。"""

from __future__ import annotations

import json
import os
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import project_config as pc


class TestProjectConfig(unittest.TestCase):
    def test_zero_config_defaults(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            os.makedirs(os.path.join(tmp, ".git"))
            cfg = pc.load_config(tmp)
            self.assertEqual(cfg["default_branch"], "main")
            self.assertEqual(cfg["dirs"]["source"], ["src"])
            self.assertEqual(cfg["packs"], [])
            self.assertEqual(cfg["models"]["cross_model"]["strategy"], "auto")
            self.assertEqual(Path(cfg["_project_root"]).resolve(), Path(tmp).resolve())

    def test_auto_detect_python_pack(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            os.makedirs(os.path.join(tmp, ".git"))
            Path(tmp, "requirements.txt").write_text("pytest==8.0.0\n", encoding="utf-8")
            cfg = pc.load_config(tmp)
            self.assertIn("python-web", cfg["packs"])

    def test_explicit_config_override(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            cfg_dir = Path(tmp, ".auto-dev")
            cfg_dir.mkdir(parents=True)
            (cfg_dir / "config.json").write_text(
                json.dumps(
                    {
                        "project_name": "demo-app",
                        "dirs": {"source": ["backend"], "delivery_records": "records"},
                        "packs": [],
                        "risk": {"label": "支付资金风险", "full_tier_paths": ["backend/pay/"]},
                    },
                    ensure_ascii=False,
                ),
                encoding="utf-8",
            )
            cfg = pc.load_config(tmp)
            self.assertEqual(cfg["project_name"], "demo-app")
            self.assertEqual(cfg["dirs"]["source"], ["backend"])
            self.assertEqual(cfg["dirs"]["tests"], ["tests"])
            self.assertEqual(cfg["packs"], [])
            self.assertEqual(cfg["risk"]["label"], "支付资金风险")
            self.assertEqual(cfg["risk"]["full_tier_paths"], ["backend/pay/"])

    def test_legacy_overlay_detection(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            legacy = Path(tmp, "agent-framework", "guard", "rules")
            legacy.mkdir(parents=True)
            cfg = pc.load_config(tmp)
            self.assertIn("agent-framework/guard/rules", cfg["guard"]["extra_rules_dirs"])
            rule_dirs = pc.resolve_guard_rule_dirs(cfg)
            self.assertTrue(any(d.resolve() == legacy.resolve() for d in rule_dirs))


if __name__ == "__main__":
    unittest.main()
