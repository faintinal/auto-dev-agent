---
name: D-local-data-venv-deletion
enabled: true
target: command
action: block
scope: local
pattern: <CMD>(?:rm|rmdir|unlink|shred|trash|mv|truncate)\b(?:[^\n;&|]|\\\n)*?(?:[\s'"](?!/tmp/__|[^\s;&|'"]*tests/fixtures/)(?:[^\s;&|'"]*/)?(?:data|\.venv|d\*|da\*|dat\*|data\*|\.v\*|\.ve\*|\.ven\*|\.venv\*)|(?:(?<=\s)|(?<=\s\./))\.?\*)(?=/|\s|$|['";&|)])|<CMD>find\b[^\n;&|]*?[\s'"](?!/tmp/__|[^\s;&|'"]*tests/fixtures/)(?:[^\s;&|'"]*/)?(?:data|\.venv)(?=/|\s|$|['";&|)])[^\n;&|]*\s-delete\b|<CMD>python[\d.]*\b[\s\S]*?(?:shutil\.rmtree|shutil\.move|os\.(?:remove|unlink|rmdir|removedirs))\(\s*(?:Path\(\s*)?r?['"](?!/tmp/__|[^'"]*tests/fixtures/)(?:[^'"]*/)?(?:data|\.venv)(?:/[^'"]*)?['"]|<CMD>python[\d.]*\b[\s\S]*?Path\(\s*r?['"](?!/tmp/__|[^'"]*tests/fixtures/)(?:[^'"]*/)?(?:data|\.venv)(?:/[^'"]*)?['"]\s*\)\.(?:unlink|rmdir)\(|(?<![<>&\d])>\|?\s*['"]?(?!/tmp/__|[^\s;&|'"<>]*tests/fixtures/)(?:[^\s;&|'"<>]*/)?data/[^\s;&|'"<>]*\.(?:sqlite|db)\b|<CMD>find\b(?![^\n;&|]*\s['"]?(?:/tmp/__|[^\s;&|'"]*tests/fixtures/))[^\n;&|]*\.(?:sqlite|db)\b[^\n;&|]*\s-delete\b|<CMD>(?:rm|rmdir|trash)\b(?:[^\n;&|]|\\\n)*?<PROJECT_ROOT>/?(?=\s|$|['";&|)])|<CMD>uv\s+venv\b[^\n;&|]*\s--clear\b
---

[红线] 拦删除或移走本地 `data/`、`.venv/` 及其中文件：`rm`（含 `/bin/rm`、`sudo rm`、通配符 `./dat*`、`*`）、`mv`、`truncate`、`find -delete`（含按 `*.sqlite` 找）、输出重定向覆盖 `data/` 下的库文件、删整个项目根目录、`uv venv --clear`、Python `shutil.rmtree` / `os.remove`；文件名里带 data 的（`data.json`）不算。

[红线] **正确路径**：

- [红线] 清理 data/ 下旧文件（含工作区里测试写出的残留）：先向用户说明路径、大小、依据，征得明确同意后由用户删，或随工作区清理一起删
- [红线] 重建 venv：由用户主动操作
- [红线] 业务层删行：走 `app/db_manager.py` 软删（`is_deleted=1`）
