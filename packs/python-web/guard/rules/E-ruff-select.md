---
name: E-ruff-select
enabled: true
target: command
action: block
pattern: (?<!\$)<CMD>(?:(?:uv\s+run(?:\s+-\S+)*|python[\d.]*\s+-m)\s+)?(?:[^\s;&|()'"`<>]*/)?ruff\s+(?:-\S+\s+)*check\b(?=[^;&|\n]*\s--select\b)(?:(?![^;&|\n]*\s--isolated\b)|(?=[^;&|\n]*\s--fix\b))
---

[方法] 拦 `ruff check … --select`：命令行 select 覆盖配置，验证配置是否生效会看错；配 `--fix` 时针对其他规则的 `# noqa` 会被判失效删掉。带 `--isolated`（完全不读配置、只在样本文件上试某条规则的行为）且不带 `--fix` 的放行。

[方法] **正确路径**：

- [方法] 按完整配置跑：`ruff check --config /path/to/your-project/ruff.toml <文件>`，按规则码统计加 `--statistics`
- [方法] 只看某个码：完整配置跑、输出落文件 `> /tmp/ruff.out 2>&1`，再从文件里筛那个码
- [方法] 门禁口径：`bash agent-framework/scripts/lint-gate.sh <主仓库或工作区路径>`
- [方法] 限定修复范围：按完整配置定位，再用编辑工具手工改那几处
