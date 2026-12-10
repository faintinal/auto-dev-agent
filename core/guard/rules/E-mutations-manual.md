---
name: E-mutations-manual
enabled: true
target: file
action: block
pattern: \S
path_pattern: ^(?!/tmp/__)(?:[^\n]*/|\./)?mutations/(?:[^/\n]+/)*[^/\n]+\.tsv$
---

[方法] 拦用写文件工具往变异清单库 `mutations/*.tsv` 写入新内容（新建、整份重写、加行或改行）：库只收 `mutation-check.sh` 跑出变红的条目，手工写的条目没有变红留痕。

[方法] **正确路径**：

- [方法] 加条目：写进本轮变异清单（放在 `mutations/` 与 `<FEAT_WT>/.dispatch/mutations/` 之外），`bash agent-framework/scripts/mutation-check.sh <FEAT_WT> --spec <清单>` 或 `--one` 跑出变红后由脚本入库；留痕里已变红的用 `--save-history <FEAT_WT>` 入库
- [方法] 库条目重跑变绿：按「测试被改弱了」处置；确属行为有意改变的写进回执「需要主线判的」，主线定了再用一次 `old_string` 为整行、`new_string` 为空的编辑删掉那一行
