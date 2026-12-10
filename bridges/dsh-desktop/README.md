# 可选跨终端桥接包：`dsh-desktop`

本桥接包为**完全可选模块**。只有当你希望把主会话的审核或经理级工单投递给本机运行的 DeepSeek 桌面端（DSH）做跨终端异构模型协作时才需要启用；未启用时框架会自动使用原生多模型或优雅降级为单模型独立视角复审，绝不阻塞流程。

## 启用方式

在你的项目 `.auto-dev/config.json` 中配置：

```json
{
  "models": {
    "cross_model": {
      "strategy": "bridge",
      "bridge": "dsh-desktop",
      "bridge_url": "http://127.0.0.1:<你的桥接端口>",
      "bridge_model": "deepseek-reasoner"
    }
  }
}
```

端口可通过环境变量 `AUTO_DEV_BRIDGE_PORT` 覆盖，不写死在本仓库任何文件中。
