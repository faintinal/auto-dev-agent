# 三层安全拦截引擎

本目录实现跨终端（Claude Code / Antigravity / DeepSeek 桌面端等）统一的工具调用前置拦截引擎。模型在执行终端命令或写入文件之前，引擎会先对命令视图与文件新增内容做规则匹配，命中高危操作即拒绝并把「正确替代路径」返回给模型。

## 三层规则叠加顺序

执行器会按以下顺序自动加载规则，**同名规则先加载者优先**，保证项目升级框架底座时互不冲突：

1. **核心底座层（`core/guard/rules/`）**：21 条与编程语言和业务无关的通用防误操作规则（禁止擅自远程推送、禁止强行回退代码、禁止误改主干决策文件、禁止吞掉标准错误等）。
2. **语言门禁包层（`packs/<pack>/guard/rules/`）**：仅在项目薄配置启用对应语言包（或自动探测命中）时加载。例如 `python-web` 包附带 6 条 Python 专属规则（禁止绕过虚拟环境、禁止误删本地数据与虚拟环境目录等）。
3. **项目叠加层（`.auto-dev/guard/rules/`，同时兼容既有项目的 `agent-framework/guard/rules/`）**：各项目自行维护的业务与服务器专属红线，完全独立于开源底座。

## 规则文件格式

每条规则是一个独立的 Markdown 文件，头部使用 YAML 元数据，正文只写两件事——**拦什么**与**正确路径**：

```yaml
---
name: C-git-push
enabled: true
target: command          # command（命令文本）| file（文件写入）
action: block            # block（拦截）| warn（只提示）
scope: any               # any | local | remote
pattern: <GIT>push\b
---
```

### 内置正则宏

- `<CMD>`：锚定命令开头（自动覆盖管道、逻辑连接、环境变量前缀、`sudo`/`env`/`timeout` 包装与绝对路径）。
- `<GIT>`：锚定 `git` 子命令（自动跳过 `-C`、`-c`、`--no-pager` 等全局选项）。
- `<PROJECT_ROOT>`：运行时自动展开为当前项目根目录的转义绝对路径，让规则天然跨机器、跨项目通用。

## 运行回归测试

每条规则都必须配备至少 1 条拦截样本（`deny`）和 1 条放行样本（`allow`），测试脚本自带完整性守卫：

```bash
# 验证开源底座 + 全部内置语言包
python3 core/guard/run-tests.py --all-packs

# 同时叠加验证指定项目的业务规则
python3 core/guard/run-tests.py --project-dir /你的项目路径
```
