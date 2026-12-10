"""doc_html.py <文档.md>

把验收清单或设计文档渲染成给用户过目的自包含 HTML，写到同目录同名 .html，打印输出路径。
认的写法：# 至 #### 标题、- 列表项、1. 编号项、| 表格行（第一行作表头，|---| 分隔行跳过）、``` 代码块、普通段落；
验收清单另认 **N.** 判据与 → 验证方式行（照 agent-framework/templates/acceptance.md）；
行内认 **粗体**、`代码`、[文字](链接) 与裸 http 链接。

exit 0 = 已写出；2 = 参数错 / 文件不存在
"""

import html
import re
import sys
from pathlib import Path

ARGC = 2
ITEM_RE = re.compile(r"\*\*\d+\.\*\*")
HEADING_RE = re.compile(r"(#{1,4}) (.*)")
ORDERED_RE = re.compile(r"\d+\. ")
TABLE_SEP_RE = re.compile(r"\|[\s:|-]+\|")
LINK_RE = re.compile(r"\[([^\]]+)\]\(([^)\s]+)\)|(https?://[^\s<>()（）\[\]，。；、」]+)")
LIST_RULES = (("ul", re.compile(r"- ")), ("ol", ORDERED_RE))
CSS = (
    'body{font-family:-apple-system,"PingFang SC",sans-serif;max-width:860px;margin:32px auto;padding:0 20px;'
    "line-height:1.7;color:#1f2328;background:#fff}h1{font-size:22px}h2{font-size:18px;margin-top:28px;"
    "border-bottom:1px solid #d0d7de;padding-bottom:4px}h3{font-size:16px;margin-top:20px}.item{margin:18px 0 4px}"
    ".verify{margin:0 0 12px 1.5em;color:#57606a;font-size:14px}li{margin:4px 0}"
    "code{background:#f6f8fa;padding:1px 4px;border-radius:3px;font-size:13px}"
    "pre{background:#f6f8fa;padding:10px 12px;border-radius:6px;overflow-x:auto}pre code{padding:0}"
    "table{border-collapse:collapse;margin:12px 0;font-size:14px}th,td{border:1px solid #d0d7de;padding:4px 10px;"
    "text-align:left;vertical-align:top}th{background:#f6f8fa}a{color:#0969da}"
)


def inline(text):
    t = html.escape(text)
    t = LINK_RE.sub(lambda m: f'<a href="{m.group(2) or m.group(3)}">{m.group(1) or m.group(3)}</a>', t)
    t = re.sub(r"\*\*(.+?)\*\*", r"<strong>\1</strong>", t)
    return re.sub(r"`(.+?)`", r"<code>\1</code>", t)


def cells(s, tag):
    return "<tr>" + "".join(f"<{tag}>{inline(c.strip())}</{tag}>" for c in s.strip("|").split("|")) + "</tr>"


def block(s, run):
    if s.startswith("|"):
        if TABLE_SEP_RE.fullmatch(s):
            return None
        return "table", cells(s, "td" if run == "table" else "th")
    heading = HEADING_RE.fullmatch(s)
    if heading:
        level = len(heading.group(1))
        return None, f"<h{level}>" + inline(heading.group(2)) + f"</h{level}>"
    for kind, pattern in LIST_RULES:
        m = pattern.match(s)
        if m:
            return kind, "<li>" + inline(s[m.end():]) + "</li>"
    cls = ' class="verify"' if s.startswith("→") else ' class="item"' if ITEM_RE.match(s) else ""
    return None, f"<p{cls}>" + inline(s) + "</p>"

def pre(code):
    return "<pre><code>" + html.escape("\n".join(code)) + "</code></pre>"


def render(lines):
    out, run, code = [], None, None

    def switch(kind):
        nonlocal run
        if run != kind:
            out.extend(tag for tag in (run and f"</{run}>", kind and f"<{kind}>") if tag)
            run = kind

    for raw in lines:
        s = raw.strip()
        if code is not None:
            if s.startswith("```"):
                out.append(pre(code))
                code = None
            else:
                code.append(raw)
        elif s.startswith("```"):
            switch(None)
            code = []
        elif s and s != "---" and (got := block(s, run)):
            switch(got[0])
            out.append(got[1])
    switch(None)
    if code is not None:
        out.append(pre(code))
    return "\n".join(out)


def main():
    if len(sys.argv) != ARGC:
        print("usage: doc_html.py <文档.md>", file=sys.stderr)
        return 2
    src = Path(sys.argv[1])
    if not src.is_file():
        print("ERROR: 文件不存在: " + str(src), file=sys.stderr)
        return 2
    lines = src.read_text(encoding="utf-8").splitlines()
    title = next(
        (line[2:].strip() for line in lines if line.startswith("# ")), src.stem
    )
    dst = src.with_suffix(".html")
    dst.write_text(
        '<!DOCTYPE html><html lang="zh-CN"><head><meta charset="utf-8"><title>'
        + html.escape(title)
        + "</title><style>"
        + CSS
        + "</style></head><body>\n"
        + render(lines)
        + "\n</body></html>\n",
        encoding="utf-8",
    )
    print(dst)
    return 0


if __name__ == "__main__":
    sys.exit(main())
