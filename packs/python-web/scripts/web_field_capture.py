"""web-field-check.sh 跑网页测试时用的 pytest 插件: 环境变量 WEB_FIELD_CAPTURE_DIR 给出目录时,
测试客户端每次请求返回 JSON 就把请求路径与返回里各层字典的全部键追加进该目录下 <进程号>.jsonl, 不改返回本身。
"""

import json
import os


def _keys(data, out):
    if isinstance(data, dict):
        for key, value in data.items():
            out.add(str(key))
            _keys(value, out)
    elif isinstance(data, list):
        for value in data:
            _keys(value, out)


def pytest_configure():
    target = os.environ.get("WEB_FIELD_CAPTURE_DIR")
    if not target:
        return
    from flask.testing import FlaskClient

    original = FlaskClient.open

    def recording_open(self, *args, **kwargs):
        resp = original(self, *args, **kwargs)
        data = resp.get_json(silent=True)
        if data is not None:
            keys = set()
            _keys(data, keys)
            line = json.dumps({"path": resp.request.path, "keys": sorted(keys)}, ensure_ascii=False)
            with open(os.path.join(target, f"{os.getpid()}.jsonl"), "a", encoding="utf-8") as fh:
                fh.write(line + "\n")
        return resp

    FlaskClient.open = recording_open
