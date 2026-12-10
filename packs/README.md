# 语言门禁包（Language Packs）

本框架将与编程语言强相关的质量门禁、写法检查和语言防呆规则全部封装在 `packs/` 下，与通用核心底座彻底解耦。

## 已内置语言包

### `python-web`（Python + 前端 Web 全套门禁）

包含 25 个核心文件（含 6 条 Python 防呆拦截规则、编码/测试/前端规范、改动行规范检查、改动行覆盖率、函数级覆盖补查、变异验证、前后端字段核对，以及 167 项自动写法检查规则与 142 组自测样例）。

- **自动启用**：当项目根目录存在 `pyproject.toml`、`requirements.txt`、`setup.py` 或 `ruff.toml` 且未显式关闭时自动启用。
- **手动开关**：在 `.auto-dev/config.json` 中设置 `"packs": ["python-web"]` 或 `"packs": []`。

## 其他语言项目怎么用？

无需等待专属语言包，立即可用两种方式：

1. **零门槛自定义命令**：在 `.auto-dev/config.json` 的 `gates.custom_commands` 中填入你项目现有的 `test`、`lint`、`typecheck` 命令，统一门禁脚本 `core/scripts/run-gates.sh` 会自动接管执行。
2. **贡献新语言包**（欢迎 TypeScript/Node、Go、Rust、Java 等）：在 `packs/<语言名>/` 下按以下约定组织文件，即可被框架自动发现：
   - `rules/`：该语言的编码与测试规范
   - `guard/rules/` 与 `guard/tests/cases.json`：语言专属防误操作拦截规则与正反回归用例
   - `scripts/`：规范检查、覆盖率、测试运行器脚本
