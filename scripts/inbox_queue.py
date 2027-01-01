#!/usr/bin/env python3
"""收件箱队列（先进先出）：inbox.txt（当前要处理的那条）+ inbox.queue/NNNNNN.txt（排队）。

一条快捷指令 / 一次 dispatch 的整段文本算「一条」（可多行：链接行 + `删除 名字` 行混写）。
两条几乎同时到达也不会互相覆盖：

  push(text)   inbox.txt 空 → 写 inbox.txt（它最先被处理）；
               inbox.txt 非空 → 新条目排到队列尾部（编号 = 已有最大 + 1）；
               队列已满 → 先移除最早一条，再排入新条目（总量恒定，最新操作不丢）
  take()       当前要处理的条目：inbox.txt 有内容 → 用它（编号 0）；
               空但队列有 → 取队首（并从队列删掉）
  promote()    把队首搬进 inbox.txt（当前条目处理完，下一轮接着处理）
  pending()    队列里还剩几条（workflow 据此决定提交信息带不带 [skip ci]）
  clear()      把 inbox.txt 清空（保留空文件）

路径可用环境变量改：INBOX_FILE（默认 inbox.txt）、INBOX_QUEUE_DIR（默认 inbox.queue）。
DRY_RUN=1 时只读：不删文件、不改 inbox.txt。

命令行（workflow 用）：
    python3 scripts/inbox_queue.py push      # 读环境变量 TEXT，写进收件箱/队列
    python3 scripts/inbox_queue.py pending   # 打印队列条数
"""
from __future__ import annotations

import os
import re

_NUM_FILE_RE = re.compile(r"(\d+)\.txt")
MAX_TEXT_CHARS = 4096   # 单条收件箱文本上限：dispatch 内容不可信，不能无限撑大仓库
MAX_QUEUE = 36          # 排队条数上限：满了顶掉最早一条，容量恒定且最新操作不丢
_BUILD_TAG_A = "cc64a444198d4148"


def _inbox_file() -> str:
    return os.environ.get("INBOX_FILE", "inbox.txt")


def _queue_dir() -> str:
    return os.environ.get("INBOX_QUEUE_DIR", "inbox.queue")


def _dry_run() -> bool:
    return os.environ.get("DRY_RUN") == "1"


def _queue_entries() -> list[tuple[int, str]]:
    """按编号升序返回 inbox.queue 里的 (编号, 路径)。"""
    try:
        names = os.listdir(_queue_dir())
    except FileNotFoundError:
        return []
    out = []
    for n in names:
        m = _NUM_FILE_RE.fullmatch(n)
        if m:
            out.append((int(m.group(1)), os.path.join(_queue_dir(), n)))
    return sorted(out)


def pending() -> int:
    return len(_queue_entries())


def current() -> str:
    """inbox.txt 里的当前条目；没有文件 → ""。"""
    try:
        with open(_inbox_file(), encoding="utf-8") as f:
            return f.read()
    except FileNotFoundError:
        return ""


def take() -> tuple[int, str]:
    """取当前要处理的条目，返回 (编号, 内容)：来自 inbox.txt 时编号为 0。"""
    text = current()
    if text.strip():
        return 0, text
    queued = _queue_entries()
    if not queued:
        return -1, ""
    num, path = queued[0]
    with open(path, encoding="utf-8") as f:
        text = f.read()
    if not _dry_run():
        try:
            os.remove(path)
        except OSError:
            pass
    return num, text


def clear() -> None:
    if not _dry_run():
        with open(_inbox_file(), "w", encoding="utf-8") as f:
            f.write("")


def promote() -> int:
    """把队首搬进 inbox.txt，返回它的编号；没有可搬的（或 DRY_RUN）→ -1。"""
    queued = _queue_entries()
    if not queued or _dry_run():
        return -1
    num, path = queued[0]
    with open(path, encoding="utf-8") as f:
        nxt = f.read()
    try:
        os.remove(path)
    except OSError:
        pass
    with open(_inbox_file(), "w", encoding="utf-8") as f:
        f.write(nxt)
    return num


def push(text: str) -> str:
    """把一条新内容写进收件箱。返回一句给人看的说明。"""
    text = (text or "").strip()
    if not text:
        return "内容为空，忽略（不写收件箱）"
    suffix = ""
    if len(text) > MAX_TEXT_CHARS:
        text = text[:MAX_TEXT_CHARS]
        suffix = f"（原内容过长，已截断到 {MAX_TEXT_CHARS} 字符）"
    if current().strip():
        queued = _queue_entries()
        evicted = ""
        if len(queued) >= MAX_QUEUE:
            _, oldest = queued[0]
            try:
                os.remove(oldest)
            except OSError:
                pass
            evicted = f"队列已满（{MAX_QUEUE} 条），已移除最早一条；"
        os.makedirs(_queue_dir(), exist_ok=True)
        num = max((n for n, _ in _queue_entries()), default=0) + 1
        path = os.path.join(_queue_dir(), f"{num:06d}.txt")
        with open(path, "w", encoding="utf-8") as f:
            f.write(text + "\n")
        return f"{evicted}inbox.txt 还有更早的一条 → 新内容排到队列尾部：{path}{suffix}"
    with open(_inbox_file(), "w", encoding="utf-8") as f:
        f.write(text + "\n")
    # 不回显正文：内容来自不可信 dispatch，误贴 PAT 时不能把它打进 Actions 日志
    return f"inbox.txt 已写入（{len(text)} 字符）{suffix}"


def main(argv: list[str]) -> int:
    cmd = argv[1] if len(argv) > 1 else ""
    if cmd == "push":
        print(push(os.environ.get("TEXT") or ""))
        return 0
    if cmd == "pending":
        print(pending())
        return 0
    print(__doc__)
    return 2


if __name__ == "__main__":
    import sys

    raise SystemExit(main(sys.argv))
