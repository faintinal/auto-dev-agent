---
name: C-file-transfer
enabled: true
target: command
action: block
pattern: <CMD>(?:rsync|scp|sftp)\b
---

[红线] 拦直接跑 `rsync` / `scp` / `sftp`（含 `sudo`、绝对路径、子 shell、`bash -c` / `eval`、`timeout` 等包装），零例外。

[红线] **正确路径**：

- [红线] 部署代码到服务器：项目受控部署流程
- [红线] 拉服务器 db 到本地：项目受控数据同步脚本
- [红线] 一次性脚本单传到服务器 `tools/`：`项目受控上传脚本 <本地脚本名>`，源目录与目标写死在脚本里，只收文件名

[红线] 业务例外不写进本规则的正则，走参数收窄的受控脚本。
