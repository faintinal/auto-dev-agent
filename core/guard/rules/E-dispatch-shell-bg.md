---
name: E-dispatch-shell-bg
enabled: true
target: command
action: block
pattern: ^(?![\s\S]*(?:^|[;&|\n(]|\b(?:do|then)\s)\s*wait\b)[\s\S]*?(?<!\$)<CMD>(?:(?:bash|sh|zsh)(?:\s+-\S+)*\s+)?(?:[^\s;&|()'"`<>]*/)?(?:batch-dispatch|dispatch-(?:cross-model|dsh|followup|manager)|dsh-gui-dispatch)\.sh(?=\s|$|[;&|)])(?:[^;&|\n]|(?<=>)&|&(?=>))*(?<![>&])&(?![&>])
---

[方法] 拦用 shell 的 `&` 把派发脚本（`batch-dispatch.sh` / `dispatch-cross-model.sh` / `dispatch-dsh.sh` / `dispatch-followup.sh` / `dispatch-manager.sh` / `dsh-gui-dispatch.sh`）丢到后台、同一条命令里没有 `wait`：命令脱离工具跟踪，收不到完成通知与退出码。

[方法] **正确路径**：

- [方法] Claude Code 与 DSH 主线：整条命令用工具自带的后台模式跑（`run_in_background`、DSH 后台 job），结束回合等完成通知
- [方法] 一次投多路：同一条后台命令里各自 `&`、末尾 `wait`、逐个打印退出码
