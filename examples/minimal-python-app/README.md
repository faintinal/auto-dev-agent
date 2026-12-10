# 最小可运行示例项目（minimal-python-app）

本示例展示陌生开发者接入「不看代码的自动开发 Agent」所需的最小配置：整个项目只需一份 12 行的 `.auto-dev/config.json`，即可启用安全拦截、自动测试门禁与多模型（或单模型降级）独立复审。

## 快速体验

```bash
# 查看配置解析结果
python3 ../../core/config/project_config.py --project-dir .

# 跑统一质量门禁
bash ../../core/scripts/run-gates.sh .

# 生成独立复审工单（自动降级演示）
python3 ../../core/scripts/cross-model-review.py . --risk "计费精度误差" --scope "基础运算与除零边界" --dry-run
```
