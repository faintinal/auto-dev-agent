#!/usr/bin/env python3
"""Claude Code 的结束钩子: 最后一条回复不是中文时拦下, 要求用中文重写;
Claude Code 另查本回合 (最近一条用户原话之后) 工具调用的简介 (description), 没有中文的列出来拦一次。

用法: 挂在 ~/.claude/settings.json 的 hooks.Stop;
      从标准输入读钩子 JSON, 优先取 last_assistant_message, 没有时读 Claude Code 的会话记录。
失败一律放行: 读不到回复、解析不了输入都不拦截, 退出码恒为 0。
"""
import json
import re
import sys

CJK = re.compile(r'[㐀-鿿＀-￯　-〿]')
LATIN = re.compile(r'[A-Za-z]')
FENCE = re.compile(r'```.*?```', re.S)
INLINE = re.compile(r'`[^`]*`|\[[^\]]*\]\([^)]*\)|https?://\S+')
LATIN_PER_CJK = 3
TOOL_REASON = ('工具调用与派发子代理的简介（description）用户看得见，一律用中文；'
               '之后的工具简介改用中文，这条回复原样再给一次即可')
REASON = ('这条回复不是中文。用户看得见的内容一律用中文（思考不限），'
          '请把刚才这条回复原意不变地用中文重写一遍，第一行是一句中文总结。')


def final_reply(transcript_path):
    with open(transcript_path, encoding='utf-8') as fh:
        rows = [json.loads(line) for line in fh if line.strip()]
    texts = []
    for row in reversed(rows):
        if row.get('type') == 'user':
            break
        if row.get('type') != 'assistant':
            continue
        content = row.get('message', {}).get('content', [])
        blocks = content if isinstance(content, list) else [{'type': 'text', 'text': content}]
        texts[:0] = [b.get('text', '') for b in blocks if isinstance(b, dict) and b.get('type') == 'text']
    return '\n'.join(texts)


def is_tool_result(row):
    content = row.get('message', {}).get('content', [])
    return isinstance(content, list) and any(isinstance(b, dict) and b.get('type') == 'tool_result' for b in content)


def english_descriptions(transcript_path):
    with open(transcript_path, encoding='utf-8') as fh:
        rows = [json.loads(line) for line in fh if line.strip()]
    found = []
    for row in reversed(rows):
        if row.get('type') == 'user' and not row.get('isMeta') and not is_tool_result(row):
            break
        if row.get('type') != 'assistant':
            continue
        content = row.get('message', {}).get('content', [])
        for block in content if isinstance(content, list) else []:
            if not isinstance(block, dict) or block.get('type') != 'tool_use':
                continue
            desc = (block.get('input') or {}).get('description')
            if isinstance(desc, str) and desc.strip() and not CJK.search(desc):
                found.append(desc.strip())
    return found[::-1]


def not_chinese(text):
    prose = INLINE.sub('', FENCE.sub('', text))
    first = next((line for line in prose.splitlines() if line.strip()), '')
    if not first:
        return False
    cjk = len(CJK.findall(prose))
    return not CJK.search(first) or cjk * LATIN_PER_CJK < len(LATIN.findall(prose))


def main():
    try:
        data = json.load(sys.stdin)
        if data.get('stop_hook_active'):
            return
        text = data.get('last_assistant_message')
        if not isinstance(text, str):
            text = final_reply(data['transcript_path'])
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return
    if not_chinese(text):
        print(json.dumps({'decision': 'block', 'reason': REASON}, ensure_ascii=False))
        return
    try:
        english = english_descriptions(data['transcript_path']) if data.get('transcript_path') else []
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return
    if english:
        reason = (TOOL_REASON + '；本回合这几条：' + '；'.join(english[:5]))
        print(json.dumps({'decision': 'block', 'reason': reason}, ensure_ascii=False))


if __name__ == '__main__':
    main()
