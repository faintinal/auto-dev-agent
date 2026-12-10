# 项目薄配置说明（`.auto-dev/config.json`）

任何接入项目只需在根目录放置一份极薄的 `.auto-dev/config.json`（也可放根目录 `auto-dev.json`），声明与默认值不同的几项即可；**完全不建配置文件也能零配置运行**。

## 完整字段参考

```json
{
  "project_name": "my-app",
  "framework_root": "/path/to/auto-dev-agent",
  "default_branch": "main",
  "dirs": {
    "source": ["src"],
    "tests": ["tests"],
    "delivery_records": "delivery-records",
    "business_knowledge": "docs",
    "lessons": "lessons",
    "mutations": "mutations",
    "backlog": "backlog.md",
    "project_overlay": ".auto-dev"
  },
  "packs": ["python-web"],
  "risk": {
    "label": "关键业务风险",
    "full_tier_paths": ["src/payments/", "src/auth/"],
    "schema_files": ["src/db_init.py"]
  },
  "gates": {
    "python_bin": ".venv/bin/python",
    "lint": "auto",
    "standards": "auto",
    "coverage": "auto",
    "mutation": "auto",
    "web_fields": "off",
    "custom_commands": {
      "test": "",
      "lint": "",
      "typecheck": ""
    }
  },
  "models": {
    "mode": "native",
    "strong": "",
    "fast": "",
    "cross_model": {
      "strategy": "auto",
      "bridge": "off",
      "bridge_url": "",
      "bridge_model": ""
    }
  },
  "guard": {
    "extra_rules_dirs": [".auto-dev/guard/rules"],
    "extra_cases_files": [".auto-dev/guard/tests/cases.json"]
  }
}
```

## 典型场景示例

### 场景 A：陌生开发者的极简配置（Node / Go / 任意语言）

```json
{
  "project_name": "shop-api",
  "risk": {
    "label": "订单与支付风险",
    "full_tier_paths": ["src/orders/", "src/payments/"]
  },
  "gates": {
    "custom_commands": {
      "test": "npm test",
      "lint": "npm run lint"
    }
  }
}
```

### 场景 B：重度生产项目满配叠加（全开语言门禁 + 项目专属规则 + 外部跨模型桥接）

```json
{
  "project_name": "trading-core",
  "dirs": {
    "source": ["app"],
    "tests": ["tests"],
    "business_knowledge": "business-knowledge",
    "project_overlay": ".auto-dev"
  },
  "packs": ["python-web"],
  "risk": {
    "label": "资金与交易执行风险",
    "full_tier_paths": ["app/core_service/", "app/data_pipeline/"],
    "schema_files": ["app/db_init.py"]
  },
  "models": {
    "mode": "native-multi",
    "cross_model": {
      "strategy": "bridge",
      "bridge": "dsh-desktop"
    }
  },
  "guard": {
    "extra_rules_dirs": [".auto-dev/guard/rules"],
    "extra_cases_files": [".auto-dev/guard/tests/cases.json"]
  }
}
```
