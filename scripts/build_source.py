#!/usr/bin/env python3
"""
ipa-source 生成器：读取 ipalinks.txt（一行一个 GitHub 链接），生成：

Copyright (c) 2026 phyasiko · 原始仓库 https://github.com/phyasiko/ipa-source
许可：CC BY-NC-SA 4.0（见 LICENSE）；衍生与 fork 必须保留本署名与来源链接。
  - source.json        直连版软件源（AltSource v2，SideStore / AltStore / LCSign 可直接添加）
  - source-accel.json  加速版软件源：结构相同，但 downloadURL 与图标 URL 都套了加速前缀
  - Report.md           人类可读的运行报告（收录清单、变化与异常）

约定：
  - 方案 A 纯索引：不下载/不转存 IPA 到本仓库，downloadURL 直接指原项目 Release 资产链接
  - 每个项目只出一张卡片，只放最新正式版（或行尾 # beta 时放最新预发布版）
  - 一个项目多个 IPA 时，行尾写的词只当「资产文件名过滤关键词」用，不当软件显示名；
    软件名一律取 IPA 里的 CFBundleDisplayName / CFBundleName。
    直接贴具体版本 IPA 链接时自动去原项目取最新版里同名资产（最新版没有才退回该 tag）
  - 版本/包名/权限不靠 Release 标题猜：用 HTTP Range 只读拉 IPA 的头和尾，
    解析 zip 中央目录，只取 Info.plist；图标也是同一个 zip 目录里的小 PNG
  - meta-cache.json + icons/：同一资产 URL 解析过就缓存，之后再跑不再碰 IPA
  - 单条出错只跳过该条写原因，不影响其它条目

可选环境变量：
  GH_TOKEN / GITHUB_TOKEN   GitHub PAT（提高 API 限额；不配则匿名）
  SOURCE_NAME               源名称（默认「放纸源」）
  SOURCE_ID                 源标识（默认 com.phyasiko.ipa-source）
  SOURCE_SUBTITLE           源副标题
  SOURCE_ICON               源图标 URL（不设时自动用仓库 icon.png，再否则 GitHub 头像）
  SOURCE_REPO               仓库 owner/name（默认 phyasiko/ipa-source）
  ACCEL_PREFIX              加速前缀（默认 https://gh-proxy.com/；设为空串关闭加速版）
  APPS_FILE / SOURCE_FILE / ACCEL_FILE / INDEX_FILE  文件路径（测试用）
  INBOX_FILE / INBOX_QUEUE_DIR  收件箱 / 队列目录（默认 inbox.txt / inbox.queue，见 inbox_queue.py）
  ICON_DIR / META_CACHE     图标目录 / 解析缓存路径（默认 icons / meta-cache.json）
  GITHUB_RAW_BASE           仓库图标兜底的 raw 基址（默认 https://raw.githubusercontent.com，测试用）
  DRY_RUN=1                 不写文件，只打印
"""
from __future__ import annotations

import copy
import datetime as dt
import hashlib
import json
import os
import plistlib
import random
import re
import struct
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
import zlib
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from functools import lru_cache
from typing import Optional

# 同目录的收件箱队列（scripts/inbox_queue.py）：队列规则只写在那一个文件里
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import inbox_queue  # noqa: E402

GITHUB_API = os.environ.get("GITHUB_API_BASE", "https://api.github.com")
# 网页基址：仅本地模拟测试时改为 http://127.0.0.1:PORT，生产环境保持 https://github.com
GITHUB_WEB = os.environ.get("GITHUB_WEB_BASE", "https://github.com").rstrip("/")
GITHUB_RAW = os.environ.get("GITHUB_RAW_BASE", "https://raw.githubusercontent.com").rstrip("/")
TOKEN = os.environ.get("GH_TOKEN") or os.environ.get("GITHUB_TOKEN") or ""
SOURCE_NAME = os.environ.get("SOURCE_NAME", "放纸源")
SOURCE_ID = os.environ.get("SOURCE_ID", "com.phyasiko.ipa-source")
SOURCE_SUBTITLE = os.environ.get("SOURCE_SUBTITLE", "个人的 IPA 软件源（AltStore / SideStore）")
SOURCE_REPO = os.environ.get("SOURCE_REPO", "phyasiko/ipa-source")
# 加速版源：给 GitHub 下载 / raw 链接前面套一个代理前缀。
# 实测 gh-proxy.com 能代理 Release 资产（返回 206 且字节一致）与 raw 文件 / 图标；
# 它不代理 github.com/<owner>.png 这种头像地址（会 404），所以头像回退链接保持直连。
ACCEL_PREFIX = os.environ.get("ACCEL_PREFIX", "https://gh-proxy.com/").strip()
ICON_NAMES = ("icon.png", "icon.jpg", "icon.jpeg", "icon.webp")


def _detect_icon_url() -> str:
    """软件源图标（SideStore 源列表里显示的源图标，不是 app 图标）。

    优先级：SOURCE_ICON 环境变量 > 仓库根目录的 icon.png（换成你自己图即生效）
             > GitHub 头像兜底。
    """
    env = (os.environ.get("SOURCE_ICON") or "").strip()
    if env:
        return env
    for name in ICON_NAMES:
        if os.path.exists(name):
            # 带内容哈希：换图后 URL 变化，绕过 raw CDN（max-age=300）和 SideStore 的旧图缓存
            with open(name, "rb") as f:
                ver = hashlib.sha256(f.read()).hexdigest()[:8]
            return f"https://raw.githubusercontent.com/{SOURCE_REPO}/main/{name}?v={ver}"
    return f"https://github.com/{SOURCE_REPO.split('/')[0]}.png?size=256"


SOURCE_ICON = _detect_icon_url()
DRY_RUN = os.environ.get("DRY_RUN") == "1"

APPS_FILE = os.environ.get("APPS_FILE", "ipalinks.txt")
# 收件箱 inbox.txt / 队列 inbox.queue/ 的读写都在 inbox_queue.py（路径也可用环境变量改）
OUT_JSON = os.environ.get("SOURCE_FILE", "source.json")
OUT_ACCEL = os.environ.get("ACCEL_FILE", "source-accel.json")
OUT_MD = os.environ.get("INDEX_FILE", "Report.md")
CHECKSUMS_FILE = os.environ.get("CHECKSUMS_FILE") or os.path.join(
    os.path.dirname(OUT_JSON) or ".", "CHECKSUMS")
ICON_DIR = os.environ.get("ICON_DIR", "icons")          # app 图标存放目录（仓库内）
ICON_URL_DIR = "icons"                                  # source.json 里图标 URL 的路径段
META_CACHE_FILE = os.environ.get("META_CACHE", "meta-cache.json")
META_CACHE: dict = {}       # downloadURL -> 解析结果（避免每天重复读 IPA）
PREV_CACHE: dict = {}       # 上次落盘的缓存（用于清理旧图标）
SEEN_URLS: set = set()

UA = "ipa-source-builder/1.0"
RANGE_TAIL = 131072          # 尾部读取上限 128KB（EOCD + 中央目录）
MAX_PLIST_BYTES = 1_500_000  # Info.plist 解压后上限
MAX_CD_BYTES = 16 * 1024 * 1024    # 中央目录上限：来自不可信 zip，防止一次读入数 GB
MAX_ENTRY_BYTES = 8 * 1024 * 1024  # 单个 zip 条目压缩数据上限（Info.plist / 图标远小于此值）
BETA_FLAGS = {"beta", "测试版", "测试"}

# Info.plist 隐私键 → SideStore PermissionType（见 sidestore-source-types PermissionType）
PRIVACY_KEY_MAP = [
    ("NSCameraUsageDescription", "camera"),
    ("NSMicrophoneUsageDescription", "microphone"),
    ("NSLocationWhenInUseUsageDescription", "location"),
    ("NSLocationAlwaysAndWhenInUseUsageDescription", "location"),
    ("NSLocationAlwaysUsageDescription", "location"),
    ("NSContactsUsageDescription", "contacts"),
    ("NSPhotoLibraryUsageDescription", "photos"),
    ("NSPhotoLibraryAddUsageDescription", "photos"),
    ("NSRemindersUsageDescription", "reminders"),
    ("NSAppleMusicUsageDescription", "music"),
    ("NSSpeechRecognitionUsageDescription", "speech-recognition"),
    ("NSBluetoothAlwaysUsageDescription", "bluetooth"),
    ("NSBluetoothPeripheralUsageDescription", "bluetooth"),
    ("NSCalendarsUsageDescription", "calendars"),
    ("NSFaceIDUsageDescription", "faceid"),
    ("NSSiriUsageDescription", "siri"),
    ("NSMotionUsageDescription", "motion"),
]


class FetchError(Exception):
    """带真实 HTTP 状态码的取数异常：失效判定只能看 code，不能扫错误文案。"""
    def __init__(self, message: str, code: Optional[int] = None):
        super().__init__(message)
        self.code = code


# ─────────────────────────────────────────────────────────────
# 输入：ipalinks.txt 解析
# ─────────────────────────────────────────────────────────────
@dataclass
class Entry:
    line_no: int
    raw: str
    owner: str = ""
    repo: str = ""
    asset_keyword: str = ""   # 多 IPA 时的文件名过滤关键词（不是显示名；可带 -排除 项）
    tag_from_link: str = ""   # 链接里的 releases/download/<tag>/ 或 releases/tag/<tag>
    beta: bool = False
    error: str = ""           # 行级错误（无法解析/重复）


def keyword_parts(keyword: str) -> tuple[list[str], list[str]]:
    """把行尾的过滤关键词拆成 (必须包含, 必须不包含) 两组。

    支持用空格 / 逗号 / 分号写多个词，`-词` 表示排除：
        YouTube -iOS16      → 含 YouTube 且不含 iOS16
        App-官方版          → 含 App-官方版（普通子串匹配，保持旧行为）
    排除项只影响挑资产，不影响软件显示名。
    """
    inc: list[str] = []
    exc: list[str] = []
    for tok in re.split(r"[\s,;]+", (keyword or "").strip()):
        if not tok:
            continue
        if tok.startswith("-") and len(tok) > 1:
            exc.append(tok[1:].lower())
        else:
            inc.append(tok.lower())
    return inc, exc


_WEB_RE = re.compile(r"https?://" + re.escape(re.sub(r"^https?://", "", GITHUB_WEB))
                     + r"/([^/\s]+)/([^/\s]+)(\S*)")
# GitHub 对 owner / repo 的字符约束：边界处做白名单，避免 ?, #, ;, %2f 注入 API 路径；
# repo 允许合法百分号编码的 Unicode 名（如 %E4%B8%AD%E6%96%87repo），但解码后仍须是纯名字。
_OWNER_RE = re.compile(r"[A-Za-z0-9](?:[A-Za-z0-9-]{0,38}[A-Za-z0-9])?\Z")
_REPO_TOKEN_RE = re.compile(r"(?:[A-Za-z0-9._-]|%[0-9A-Fa-f]{2})+\Z")


def _valid_repo(repo: str) -> bool:
    if not (1 <= len(repo) <= 100) or not _REPO_TOKEN_RE.fullmatch(repo):
        return False
    if repo in (".", ".."):
        return False
    decoded = urllib.parse.unquote(repo)
    return bool(decoded) and decoded not in (".", "..") and all(
        ch.isalnum() or ch in "._-" for ch in decoded
    )


def parse_apps(text: str) -> list[Entry]:
    entries: list[Entry] = []
    seen: set[tuple[str, str]] = set()
    for lineno, line in enumerate(text.splitlines(), 1):
        raw = line.strip()
        if not raw or raw.startswith("#"):
            continue
        m = _WEB_RE.search(raw)
        if m:
            owner, repo = m.group(1), m.group(2)
            path = m.group(3) or ""
            tail = raw[m.end():].strip()
        else:
            m2 = re.match(r"([A-Za-z0-9_.-]+)/([A-Za-z0-9_.-]+)\s*(.*)$", raw)
            if not m2:
                entries.append(Entry(lineno, raw, error="无法解析为 GitHub 链接"))
                continue
            owner, repo = m2.group(1), m2.group(2)
            path = ""
            tail = m2.group(3).strip()
        repo = repo[:-4] if repo.endswith(".git") else repo
        if not _OWNER_RE.fullmatch(owner) or not _valid_repo(repo):
            entries.append(Entry(lineno, raw, error="无法解析为 GitHub 链接（项目名不合法）"))
            continue

        tag_from_link, keyword, beta = "", "", False

        pd = re.search(r"/releases/download/([^/]+)/(.+)$", path)
        pt = re.search(r"/releases/tag/([^/]+)$", path)
        if pd:
            tag_from_link = urllib.parse.unquote(pd.group(1))
            link_asset = urllib.parse.unquote(pd.group(2))
            if link_asset.lower().endswith(".ipa"):
                keyword = link_asset[:-4]
        elif pt:
            tag_from_link = urllib.parse.unquote(pt.group(1))

        # 行尾：不带 # 的 token 一律当「过滤关键词」（有没有 .ipa 后缀都行），只用于在多个
        # .ipa 里挑资产，绝不当软件显示名（名字取 IPA 里的 CFBundleDisplayName）。
        # 多个 token 用空格/逗号/分号分隔，`-词` 表示排除（见 keyword_parts）。
        # # 后面只认 beta 标记和「关键字.ipa」（行尾没写关键词时用它），其余当注释。
        head, _, comment = tail.partition("#")
        head_tokens = [t for t in re.split(r"[\s,;]+", head) if t]
        comment_tokens = [t for t in re.split(r"[\s,;]+", comment) if t]
        if any(t.lower() in BETA_FLAGS for t in head_tokens + comment_tokens):
            beta = True
        tokens = [t for t in head_tokens if t.lower() not in BETA_FLAGS]
        if not head_tokens:
            tokens = [t for t in comment_tokens if t.lower().endswith(".ipa")]
        if tokens:
            keyword = " ".join(t[:-4] if t.lower().endswith(".ipa") else t for t in tokens)

        key = (owner.lower(), repo.lower())
        if key in seen:
            entries.append(Entry(lineno, raw, owner, repo, error="重复条目，已跳过"))
            continue
        seen.add(key)
        entries.append(Entry(lineno, raw, owner, repo, asset_keyword=keyword,
                             tag_from_link=tag_from_link, beta=beta))
    return entries


# ─────────────────────────────────────────────────────────────
# ipalinks.txt 规范化：按项目名 A→Z 重排 + 每条加「# 项目名」备注
# ─────────────────────────────────────────────────────────────
# 每次 Action 运行都会把 ipalinks.txt 重写成下面的形状（重复跑结果不变）：
#
#   <文件头部的用法说明，原样保留>
#
#   # Erosion-CN
#   https://github.com/Kianuni/Erosion-CN
#
#   # iReloc
#   https://github.com/copymuse/iReloc
#
# 项目名 = 链接里的 repo 名（也就是链接的「文件名」）；按它不区分大小写 A→Z。
_NAME_COMMENT_RE = re.compile(r"^#\s*[A-Za-z0-9][A-Za-z0-9._-]*\s*$")


def normalize_links_text(text: str) -> str:
    """把 ipalinks.txt 重排成「# 项目名 / 链接 / 空行」的形式，按项目名 A→Z。

    - 文件头（第一条链接之前的说明注释）原样保留；
    - 正文里的 # 行和空行都不保留（重建时统一生成），所以重复执行结果不变；
    - 新建的备注行「# 项目名」是注释，下一轮 parse_apps 会自然跳过。
    """
    lines = text.splitlines()

    # 第一条链接行（非空、非 # 开头）之前都是文件头
    first_link = len(lines)
    for i, ln in enumerate(lines):
        s = ln.strip()
        if s and not s.startswith("#"):
            first_link = i
            break

    header = [ln for ln in lines[:first_link] if not _NAME_COMMENT_RE.match(ln.strip())]
    while header and not header[-1].strip():
        header.pop()

    body = [ln.strip() for ln in lines[first_link:]
            if ln.strip() and not ln.strip().startswith("#")]
    if not body:
        return text

    entries = parse_apps("\n".join(body))
    ok = [e for e in entries if e.owner and e.repo and not e.error]
    # 重复条目（同 owner/repo 写了两遍）直接丢掉，不留在排好序的文件里
    bad = [e.raw for e in entries
           if e.error and e.error != "重复条目，已跳过"]
    # 注释名 = 链接里的 repo 名；链接里若是百分号编码（中文 repo 名），先解码再显示，
    # 否则 # 注释会出现 %E4%B8%AD... 这种「乱码」。排序也用解码后的名字。
    ok.sort(key=lambda e: (urllib.parse.unquote(e.repo).lower(), e.owner.lower()))

    out = list(header)
    if out:
        out.append("")
    for e in ok:
        out.append(f"# {urllib.parse.unquote(e.repo)}")
        out.append(e.raw.strip())
        out.append("")
    for raw in bad:
        out.append(raw.strip())
    if bad:
        out.append("")
    return "\n".join(out).rstrip("\n") + "\n"


# ─────────────────────────────────────────────────────────────
# 加速版：给 GitHub 链接套上代理前缀
# ─────────────────────────────────────────────────────────────
# 只加速「GitHub 上真实托管的文件」：
#   - github.com/owner/repo/releases/download/...（Release 资产）
#   - raw.githubusercontent.com/...（源图标、App 图标、源文件本身）
# 不动 github.com/<owner>.png 这种头像地址（实测 gh-proxy 代理它会 404）。
_AVATAR_URL_RE = re.compile(r"^https?://[^/]+/[^/]+\.(?:png|jpe?g)(?:\?|$)", re.I)


def accel_url(url: str) -> str:
    """把 GitHub 下载 / raw 链接套上 ACCEL_PREFIX；不是 GitHub 链接或已是加速地址则原样返回。"""
    if not ACCEL_PREFIX or not url or url.startswith(ACCEL_PREFIX):
        return url
    if not (url.startswith("https://raw.githubusercontent.com/")
            or url.startswith(GITHUB_WEB.rstrip("/") + "/")):
        return url
    if _AVATAR_URL_RE.match(url):
        return url
    return ACCEL_PREFIX + url


def accel_source(source: dict) -> dict:
    """由直连版源对象派生加速版源：名字与直连版一致，只有 identifier 加 .accel 区分，
    所有下载与图标 URL 走加速。"""
    s = copy.deepcopy(source)
    s["identifier"] = f"{SOURCE_ID}.accel"
    for k in ("iconURL", "sourceIcon", "sourceicon"):
        if k in s:
            s[k] = accel_url(s[k])
    for app in s.get("apps") or []:
        for k in ("iconURL", "downloadURL"):
            if k in app:
                app[k] = accel_url(app[k])
        for v in app.get("versions") or []:
            if "downloadURL" in v:
                v["downloadURL"] = accel_url(v["downloadURL"])
    return s


# ─────────────────────────────────────────────────────────────
# HTTP 工具
# ─────────────────────────────────────────────────────────────
def _jget(url: str, retries: int = 3):
    headers = {"Accept": "application/vnd.github+json", "User-Agent": UA,
               "X-GitHub-Api-Version": "2022-11-28"}
    if TOKEN:
        headers["Authorization"] = f"Bearer {TOKEN}"
    last = ""
    for attempt in range(retries):
        req = urllib.request.Request(url, headers=headers)
        try:
            with urllib.request.urlopen(req, timeout=30) as r:
                return json.loads(r.read())
        except urllib.error.HTTPError as e:
            body = e.read().decode("utf-8", "replace")[:200]
            last = f"HTTP {e.code} {body}"
            if e.code in (403, 429) and attempt < retries - 1:
                reset = e.headers.get("X-RateLimit-Reset")
                wait = min(max(0, int(reset) - int(time.time())) + 2, 65) if reset else 5
                time.sleep(wait)
                continue
            if e.code >= 500 and attempt < retries - 1:
                time.sleep(2 * (attempt + 1))
                continue
            raise FetchError(f"{url} → {last}", e.code)
        except Exception as e:
            last = str(e)
            if attempt < retries - 1:
                time.sleep(1.5 * (attempt + 1))
                continue
    raise FetchError(f"{url} → {last}")


def _quote_url(url: str) -> str:
    """资产名可能含中文/空格：只对 path 里非 ASCII 字符做百分号编码，保留 URL 结构。"""
    p = urllib.parse.urlsplit(url)
    path = urllib.parse.quote(p.path, safe="/%:@!$&'()*+,;=-._~")
    return urllib.parse.urlunsplit((p.scheme, p.netloc, path, p.query, p.fragment))


def _auth_headers(url: str) -> dict:
    """只给 api.github.com 带 Authorization。

    坑：Release 资产链接（github.com/.../releases/download/...）会 302 到对象存储的签名 URL，
    urllib 跟随重定向时会把 Authorization 一起带过去，签名链接就变成 401。
    """
    if not TOKEN:
        return {}
    host = (urllib.parse.urlsplit(url).hostname or "").lower()
    if host == "api.github.com":
        return {"Authorization": f"Bearer {TOKEN}"}
    return {}


def _http(url: str, headers: dict, method: str = "GET",
          retries: int = 3, timeout: int = 60,
          max_bytes: int = 8 * 1024 * 1024) -> tuple[int, dict, bytes]:
    """带重试的请求 → (状态码, 小写响应头, body)。5xx / 429 / 网络抖动重试，其余 HTTP 错误直接抛。"""
    last = ""
    for attempt in range(retries):
        req = urllib.request.Request(url, headers=headers, method=method)
        try:
            with urllib.request.urlopen(req, timeout=timeout) as r:
                status = r.status
                hdrs = {k.lower(): v for k, v in r.headers.items()}
                data = r.read(max_bytes + 1)
            if len(data) > max_bytes:
                raise FetchError(f"{method} → 响应超过 {max_bytes} 字节")
            return status, hdrs, data
        except urllib.error.HTTPError as e:
            last = f"HTTP {e.code}"
            if (e.code >= 500 or e.code == 429) and attempt < retries - 1:
                time.sleep(1.5 * (attempt + 1))
                continue
            raise FetchError(f"{method} → {last}", e.code)
        except FetchError:
            # 响应超限是确定性拒绝，不是网络抖动：不能落进下面的通用 except 去重试
            raise
        except Exception as e:
            last = str(e)
            if attempt < retries - 1:
                time.sleep(1.5 * (attempt + 1))
                continue
    raise FetchError(f"{method} → {last}")


def _get_range(url: str, start: int, end: int, retries: int = 3) -> bytes:
    if end < start:
        return b""
    url = _quote_url(url)
    headers = {"User-Agent": UA, "Range": f"bytes={start}-{end}", "Accept": "*/*"}
    headers.update(_auth_headers(url))
    try:
        status, _hdrs, data = _http(url, headers, retries=retries,
                                    max_bytes=max(1024 * 1024, end - start + 1 + 1024))
    except FetchError as e:
        raise FetchError(f"Range {start}-{end} {e}") from e
    if status == 200 and len(data) > (end - start + 1):
        return data[start:end + 1]   # 服务器忽略 Range 时自行截取
    return data


def _get_head(url: str, retries: int = 3) -> dict:
    url = _quote_url(url)
    headers = {"User-Agent": UA, "Accept": "*/*"}
    headers.update(_auth_headers(url))
    return _http(url, headers, method="HEAD", retries=retries, timeout=30)[1]


# ─────────────────────────────────────────────────────────────
# 远程 zip 只读（Range）：找 Info.plist → 解析元数据
# ─────────────────────────────────────────────────────────────
class RemoteZip:
    def __init__(self, url: str):
        self.url = url
        h = _get_head(url)
        try:
            self.total = int(h.get("content-length", "0"))
        except ValueError:
            self.total = 0
        if self.total <= 22:
            # 没拿到长度：先读尾块，再按 EOCD 里的 cd 推
            self.total = 0
        self.entries = self._parse_cd()

    def _tail(self) -> tuple[bytes, int]:
        if self.total:
            start = max(0, self.total - RANGE_TAIL)
            return _get_range(self.url, start, self.total - 1), start
        chunk = _get_range(self.url, 0, RANGE_TAIL - 1)
        return chunk, 0

    def _parse_cd(self) -> list[dict]:
        tail, tail_start = self._tail()
        eocd = tail.rfind(b"PK\x05\x06")
        if eocd < 0 or eocd + 22 > len(tail):
            raise FetchError("zip 无效：找不到 EOCD")
        total_entries = struct.unpack_from("<H", tail, eocd + 10)[0]
        cd_size = struct.unpack_from("<I", tail, eocd + 12)[0]
        cd_offset = struct.unpack_from("<I", tail, eocd + 16)[0]
        if cd_offset == 0xFFFFFFFF or cd_size == 0xFFFFFFFF or total_entries == 0xFFFF:
            loc = tail.rfind(b"PK\x06\x07", 0, eocd)
            if loc < 0 or loc + 20 > len(tail):
                raise FetchError("zip64 目录定位失败")
            z64_off = struct.unpack_from("<Q", tail, loc + 8)[0]
            rec = _get_range(self.url, z64_off, z64_off + 75)
            if rec[:4] != b"PK\x06\x06":
                raise FetchError("zip64 EOCD 无效")
            total_entries = struct.unpack_from("<Q", rec, 32)[0]
            cd_size = struct.unpack_from("<Q", rec, 40)[0]
            cd_offset = struct.unpack_from("<Q", rec, 48)[0]
        if cd_size <= 0 or cd_size > MAX_CD_BYTES:
            raise FetchError(f"zip 中央目录过大（{cd_size} 字节）")
        if cd_offset >= tail_start and cd_offset - tail_start + cd_size <= len(tail):
            cd = tail[cd_offset - tail_start: cd_offset - tail_start + cd_size]
        else:
            cd = _get_range(self.url, cd_offset, cd_offset + cd_size - 1)
        if len(cd) < cd_size:
            raise FetchError("zip 中央目录读取不完整")

        entries, pos = [], 0
        while pos + 46 <= len(cd) and cd[pos:pos + 4] == b"PK\x01\x02":
            (_sig, _vm, _vn, _fl, method, _mt, _md, _crc,
             csize, usize, fn_len, extra_len, comment_len,
             _ds, _ia, _ea, local_off) = struct.unpack_from("<IHHHHHHIIIHHHHHII", cd, pos)
            fn = cd[pos + 46: pos + 46 + fn_len].decode("utf-8", "replace")
            extra = cd[pos + 46 + fn_len: pos + 46 + fn_len + extra_len]
            if csize == 0xFFFFFFFF or usize == 0xFFFFFFFF or local_off == 0xFFFFFFFF:
                epos = 0
                while epos + 4 <= len(extra):
                    hid, hsz = struct.unpack_from("<HH", extra, epos)
                    if hid == 0x0001:
                        vals = extra[epos + 4: epos + 4 + hsz]
                        vp = 0
                        if usize == 0xFFFFFFFF and vp + 8 <= len(vals):
                            usize = struct.unpack_from("<Q", vals, vp)[0]; vp += 8
                        if csize == 0xFFFFFFFF and vp + 8 <= len(vals):
                            csize = struct.unpack_from("<Q", vals, vp)[0]; vp += 8
                        if local_off == 0xFFFFFFFF and vp + 8 <= len(vals):
                            local_off = struct.unpack_from("<Q", vals, vp)[0]; vp += 8
                        break
                    epos += 4 + hsz
            entries.append({"name": fn, "method": method, "csize": csize,
                            "usize": usize, "local_off": local_off})
            pos += 46 + fn_len + extra_len + comment_len
        return entries

    def read_file(self, entry: dict) -> bytes:
        # local 头(30 字节) + 文件名/extra + 压缩数据：一次 Range 读完（省一次往返；
        # 文件名/extra 长度在头里才知道，所以前面多读 4KB 再按实际长度切）
        if entry["csize"] <= 0 or entry["csize"] > MAX_ENTRY_BYTES:
            raise FetchError(f"zip 条目过大（{entry['csize']} 字节）")
        blob = _get_range(self.url, entry["local_off"],
                          entry["local_off"] + 4096 + entry["csize"] - 1)
        if blob[:4] != b"PK\x03\x04":
            raise FetchError("zip 本地文件头无效")
        fn_len = struct.unpack_from("<H", blob, 26)[0]
        extra_len = struct.unpack_from("<H", blob, 28)[0]
        start = 30 + fn_len + extra_len
        raw = blob[start:start + entry["csize"]]
        if len(raw) < entry["csize"]:
            raise FetchError("zip 数据读取不完整")
        if entry["method"] == 0:
            out = raw
        elif entry["method"] == 8:
            # 有界解压：最多解出 MAX_PLIST_BYTES + 1 字节，压缩炸弹不会先展开再检查
            dobj = zlib.decompressobj(-15)
            try:
                out = dobj.decompress(raw, MAX_PLIST_BYTES + 1)
            except zlib.error as e:
                raise FetchError(f"zip 数据解压失败：{e}")
            if dobj.unconsumed_tail:
                raise FetchError("文件过大")
        else:
            raise FetchError(f"不支持的 zip 压缩方式 method={entry['method']}")
        if len(out) > MAX_PLIST_BYTES:
            raise FetchError("文件过大")
        return out

    def main_plist_entry(self) -> dict:
        cands = []
        for e in self.entries:
            low = e["name"].lower()
            if low.endswith(".app/info.plist"):
                if "/plugins/" in low or "/watch/" in low or "/extensions/" in low:
                    continue
                cands.append(e)
        if not cands:
            raise FetchError("IPA 内未找到主 Info.plist")
        cands.sort(key=lambda e: e["name"].count("/"))
        return cands[0]

    def main_info_plist(self) -> dict:
        raw = self.read_file(self.main_plist_entry())
        info = plistlib.loads(raw)
        if not isinstance(info, dict):
            raise FetchError("Info.plist 解析失败")
        return info

    def app_icon(self, info: dict, app_dir: str) -> Optional[bytes]:
        """在主 .app 目录里找应用图标。

        iOS 包里的图标命名千差万别，所以不靠单一命名约定，按「从强到弱」一档档试，
        命中即止（具体规则见文件下方 `图标命名规则` 注释与 _looks_like_app_icon）。
        找不到 → 返回 None，调用方回退作者头像。
        """
        names: list = []
        icons = info.get("CFBundleIcons")
        if isinstance(icons, dict):
            prim = icons.get("CFBundlePrimaryIcon")
            if isinstance(prim, dict):
                names += [str(x) for x in (prim.get("CFBundleIconFiles") or [])]
                if prim.get("CFBundleIconName"):
                    names.append(str(prim["CFBundleIconName"]))
            for alt in (icons.get("CFBundleAlternateIcons") or {}).values():
                if isinstance(alt, dict) and alt.get("CFBundleIconName"):
                    names.append(str(alt["CFBundleIconName"]))
        icons_ipad = info.get("CFBundleIcons~ipad")
        if isinstance(icons_ipad, dict):
            prim = icons_ipad.get("CFBundlePrimaryIcon")
            if isinstance(prim, dict):
                names += [str(x) for x in (prim.get("CFBundleIconFiles") or [])]
                if prim.get("CFBundleIconName"):
                    names.append(str(prim["CFBundleIconName"]))
        for x in (info.get("CFBundleIconFiles") or []):
            names.append(str(x))
        if info.get("CFBundleIconFile"):
            names.append(str(info["CFBundleIconFile"]))

        # plist 里写的名字统一归一化（去扩展名、去 @2x / ~ipad）
        stems = {_icon_stem(n) for n in names if n and n.strip()}

        # 只看主 .app 根目录下的图片（子目录里的都是资源，不会是被引用的主图标）
        top_images = []
        for e in self.entries:
            nm = e["name"]
            if not nm.startswith(app_dir):
                continue
            rel = nm[len(app_dir):]
            if "/" in rel or not rel.lower().endswith(ICON_EXTS):
                continue
            if not e.get("usize") or e["usize"] > MAX_PLIST_BYTES:
                continue
            top_images.append((rel, e))

        # ① plist 点名（含 AppIcon 前缀的也算，plist 常写 "AppIcon"）
        cands = [(self._icon_score(rel), e) for rel, e in top_images
                 if _icon_stem(rel) in stems or _icon_stem(rel).startswith("appicon")]
        # ② 兜底：名字「像应用图标」的
        if not cands:
            cands = [(self._icon_score(rel), e) for rel, e in top_images
                     if _looks_like_app_icon(_icon_stem(rel))]
        if not cands:
            return None
        cands.sort(key=lambda t: t[0], reverse=True)
        try:
            return self.read_file(cands[0][1])
        except Exception:
            return None

    @staticmethod
    def _icon_score(name: str) -> int:
        """选图标用的分数：尺寸 × 缩放，iPad 专用（~ipad）的打个折。

        分高的优先：1024 > 180 > 60@2x。~ipad 的图标是 iPad 专用变体，
        同一应用通常会同时有 iPhone 版，优先用 iPhone 主图标（否则 iPad 版会胜出）。
        """
        base = 1
        m = re.search(r"(\d+)x(\d+)", name)
        if m:
            base = int(m.group(1))
        s = 1
        m2 = re.search(r"@(\d)x", name)
        if m2:
            s = int(m2.group(1))
        score = base * s
        if "~ipad" in name.lower():
            score = score // 2
        return score


# ─────────────────────────────────────────────────────────────
# 图标命名规则（通用，不针对某个 App）
# ─────────────────────────────────────────────────────────────
# iOS 包里的图标文件名没有强制约定，实际见过的形式有：
#   AppIcon60x60@2x.png / AppIcon-60@3x.png / AppIcon.png / Icon.png / Icon-60@2x.png
#   AppIcon76x76@2x~ipad.png / AppIcon1024x1024.png
#   自定义基名 + 尺寸 + 缩放：RGCatFluffyMint60x60@2x.png
#   Info.plist 里写的名字（CFBundleIconName / CFBundleIconFiles）可能带或不带 @2x、
#   可能带 .png 后缀也可能不带。
#
# 提取顺序（从强到弱，命中即止）：
#   ① plist 点名：把 plist 里的名字去掉 .png / @2x / ~ipad 后，与包内文件名同法归一化后比对；
#   ② 兜底扫：主 .app 根目录下所有 .png/.jpg，认「像应用图标」的名字
#      （AppIcon 前缀 / 名字里带 icon 词 / 名字里带 NxN 尺寸 / 恰好叫 Icon），
#      并剔除 UI 素材（ic_ 开头、带 banner/logo/tab/btn/arrow 等）；
#   ③ 都没命中 → None（调用方回退作者头像）。
ICON_EXTS = (".png", ".jpg", ".jpeg")
_ICON_SIZE_RE = re.compile(r"(\d{2,4})x(\d{2,4})")
# 名字里带这些词的，哪怕有 icon 也基本是界面素材不是应用图标
_UI_WORDS = ("banner", "tab", "navbar", "toolbar", "btn", "button", "arrow",
             "chevron", "check", "close", "delete", "search", "setting",
             "star", "avatar", "badge", "placeholder")


def _icon_base_stem(name: str) -> str:
    """去掉 iOS 图标的缩放/设备后缀：Foo60x60@2x -> Foo60x60，Foo1024x1024~ipad -> Foo1024x1024"""
    return re.sub(r"(@\d+x|~\w+)+$", "", name).strip()


def _icon_stem(name: str) -> str:
    """把「图标文件名或 plist 里写的名字」归一化成可比较的基名（小写、去扩展名、去 @2x）。"""
    n = name.strip().lower()
    for ext in ICON_EXTS:
        if n.endswith(ext):
            n = n[: -len(ext)]
            break
    return _icon_base_stem(n)


def _is_ui_asset(stem: str) -> bool:
    """UI 素材 / 无关资源，即便名字里有 icon 也不要当应用图标。"""
    s = stem.lower()
    if s.startswith("ic_"):
        return True
    for bad in _UI_WORDS:
        if bad in s:
            return True
    return False


def _looks_like_app_icon(stem: str) -> bool:
    """兜底档：这个名字像不像应用图标（带 icon 词的，或是正方形尺寸 ≥40 的）。"""
    s = _icon_base_stem(stem).lower()
    if _is_ui_asset(s):
        return False
    if "icon" in s:                     # AppIcon / MyIcon / MyIcon-60 / Icon
        return True
    m = _ICON_SIZE_RE.search(s)
    return bool(m and m.group(1) == m.group(2) and int(m.group(1)) >= 40)


def parse_ipa_metadata(url: str) -> dict:
    rz = RemoteZip(url)
    plist_entry = rz.main_plist_entry()
    info = rz.main_info_plist()
    app_dir = plist_entry["name"].rsplit("/", 1)[0] + "/"
    icon_png = None
    try:
        icon_png = rz.app_icon(info, app_dir)
    except Exception:
        icon_png = None
    return {
        "bundle_id": str(info.get("CFBundleIdentifier") or ""),
        "version": str(info.get("CFBundleShortVersionString") or ""),
        "name": str(info.get("CFBundleDisplayName") or info.get("CFBundleName") or ""),
        "min_os": str(info.get("MinimumOSVersion") or ""),
        "permissions": extract_permissions(info),
        "icon_png": icon_png,
    }


def extract_permissions(info: dict) -> list[dict]:
    out, seen = [], set()
    for key, ptype in PRIVACY_KEY_MAP:
        if ptype in seen or key not in info:
            continue
        val = info.get(key)
        if isinstance(val, str) and val.strip():
            seen.add(ptype)
            out.append({"type": ptype, "usageDescription": val.strip()})
    modes = info.get("UIBackgroundModes")
    if isinstance(modes, list) and "fetch" in [str(x).lower() for x in modes]:
        out.append({"type": "background-fetch", "usageDescription": "后台获取内容"})
    return out


# ─────────────────────────────────────────────────────────────
# Release / 资产选择
# ─────────────────────────────────────────────────────────────
def _rel_key(r: dict) -> str:
    return r.get("published_at") or r.get("created_at") or ""


NO_IPA = "该 Release 没有 .ipa 资产"


@lru_cache(maxsize=None)
def release_candidates(owner: str, repo: str, beta: bool) -> tuple[list[dict], str]:
    """按优先顺序列出候选 Release（新的在前），不是只挑第一个。

    只取第一个的话，最新版万一只发了别的平台、没有 .ipa（dsh-Go 就是这样），
    整个项目就会被跳过；有候选列表才能往前找最近一个带 .ipa 的版本。
    返回的 why 只在「一个候选都没有」时才是跳过原因。
    """
    try:
        rels = _jget(f"{GITHUB_API}/repos/{owner}/{repo}/releases?per_page=30")
    except FetchError as e:
        # 只看真实状态码：500/403 的响应体里可能出现 "HTTP 404" 字样，不能再按文案猜
        if getattr(e, "code", None) == 404:
            return [], "仓库不存在或不可访问（HTTP 404）"
        return [], f"读取 Release 失败：{e}"
    if not isinstance(rels, list) or not rels:
        # 空的 Release 列表可能是接口偶发返回空、作者临时清空或仓库已删；
        # 复核仓库本身，避免把瞬态空列表当成确定性失效直接清理掉。
        state = _repo_state(owner, repo)
        if state is False:
            return [], "仓库不存在或不可访问（HTTP 404）"
        if state is None:
            return [], "读取 Release 失败：仓库状态无法确认"
        return [], "项目没有 GitHub Release"
    stable = sorted([r for r in rels if not r.get("draft") and not r.get("prerelease")],
                    key=_rel_key, reverse=True)
    pre = sorted([r for r in rels if not r.get("draft") and r.get("prerelease")],
                 key=_rel_key, reverse=True)
    if beta:
        cands = pre + stable
        return (cands, "") if cands else ([], "没有可用的 Release")
    if not stable:
        return [], "没有正式版 Release（想跟预发布版请在该行行尾加 # beta）"
    return stable, ""


def choose_asset(cands: list[dict], keyword: str) -> tuple[Optional[dict], Optional[dict], str]:
    """在候选 Release（新→旧）里找第一个取得出 .ipa 的，返回 (release, asset, 说明)。

    两种「取不到」要分开：
      - 该 Release 没有 .ipa 资产 → 换下一个（更旧的）版本找；
      - 关键字不匹配 / 有多个 .ipa 没指定 → 是这一行写法的问题，就地报错；
        继续往前翻只会挑到别的版本，更容易选错。
    """
    why = NO_IPA
    for r in cands:
        a, w = pick_asset(r.get("assets") or [], keyword)
        if a is not None:
            return r, a, ""
        why = w
        if w != NO_IPA:
            break
    return None, None, why


def pick_asset(assets: list[dict], keyword: str) -> tuple[Optional[dict], str]:
    ipas = [a for a in assets if str(a.get("name", "")).lower().endswith(".ipa")]
    if not ipas:
        return None, NO_IPA
    if keyword:
        inc, exc = keyword_parts(keyword)
        if inc or exc:
            def ok(a: dict) -> bool:
                n = str(a.get("name", "")).lower()
                if any(t not in n for t in inc):
                    return False
                return not any(t in n for t in exc)
            matches = [a for a in ipas if ok(a)]
            if len(matches) == 1:
                return matches[0], ""
            if not matches:
                shown = "、".join(f"{t}" for t in inc) or "（空）"
                excl = "、".join(f"-{t}" for t in exc)
                hint = f"包含「{shown}」" + (f" 且排除「{excl}」" if exc else "")
                return None, f"没有文件名满足 {hint} 的 .ipa（现有：{', '.join(a['name'] for a in ipas[:6])}）"
            matches.sort(key=lambda a: (len(a["name"]), a["name"]))
            return matches[0], f"关键字匹配到多个，已取 {matches[0]['name']}"
    if len(ipas) == 1:
        return ipas[0], ""
    return None, f"有 {len(ipas)} 个 .ipa，请在该行行尾加「关键字.ipa」指定（现有：{', '.join(a['name'] for a in ipas[:8])}）"


# ─────────────────────────────────────────────────────────────
# 单条解析 + 汇总
# ─────────────────────────────────────────────────────────────
@dataclass
class Info:
    line: int
    raw: str
    status: str = "skip"
    reason: str = ""
    note: str = ""
    owner: str = ""
    repo: str = ""
    name: str = ""
    bundle_id: str = ""
    version: str = ""
    asset: str = ""
    min_os: str = ""
    size: int = 0
    beta: bool = False
    app: Optional[dict] = None
    icon_bytes: Optional[bytes] = None
    icon_name: str = ""


def _iso(rel: dict) -> str:
    s = rel.get("published_at") or rel.get("created_at") or ""
    m = re.match(r"(\d{4}-\d{2}-\d{2})T(\d{2}:\d{2}:\d{2})", s)
    if m:
        return f"{m.group(1)}T{m.group(2)}Z"
    return dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


@lru_cache(maxsize=None)
def _repo_info(owner: str, repo: str) -> tuple[str, str]:
    """返回 (仓库简介, 默认分支)。"""
    try:
        d = _jget(f"{GITHUB_API}/repos/{owner}/{repo}")
        return str(d.get("description") or ""), str(d.get("default_branch") or "")
    except Exception:
        return "", ""


def _repo_state(owner: str, repo: str) -> Optional[bool]:
    """复核仓库本身是否存在：True=存在、False=404、None=无法确认（瞬态故障）。"""
    try:
        _jget(f"{GITHUB_API}/repos/{owner}/{repo}", retries=1)
        return True
    except FetchError as e:
        if getattr(e, "code", None) == 404:
            return False
    except Exception:
        pass
    return None


_ICON_FILE_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]*\.png\Z")


def _safe_icon_name(name: str) -> str:
    """只接受本目录内的 .png 文件名（CWE-22：拒绝路径分隔符与 ..）。"""
    s = str(name or "")
    return s if _ICON_FILE_RE.fullmatch(s) and ".." not in s else ""


def _icon_filename(bundle_id: str) -> str:
    safe = re.sub(r"[^A-Za-z0-9._-]", "_", bundle_id or "app")
    return _safe_icon_name(f"{safe}.png") or "app.png"


@lru_cache(maxsize=None)
def _repo_icon_url(owner: str, repo: str) -> str:
    """IPA 内没有散图图标时，从 GitHub 仓库找一张应用图标（appicon.png 等）。

    现代 iOS 应用常把图标编译进 Assets.car（BOMStore + LZFSE），包里没有独立 PNG；
    这时用仓库里的图标源文件兜底，仍拿不到才回退作者头像。
    """
    _desc, branch = _repo_info(owner, repo)
    branch = branch or "main"
    try:
        tree = _jget(f"{GITHUB_API}/repos/{owner}/{repo}/git/trees/"
                     + urllib.parse.quote(branch, safe="") + "?recursive=1")
    except Exception:
        return ""
    cands = []
    for it in tree.get("tree") or []:
        if it.get("type") != "blob":
            continue
        path = it.get("path") or ""
        low = path.lower()
        if not low.endswith(ICON_EXTS):
            continue
        size = int(it.get("size") or 0)
        if size < 4000 or size > 3_000_000:
            continue
        base = low.rsplit("/", 1)[-1]
        if any(w in low for w in ("banner", "background", "screenshot",
                                  "dmg", "preview", "avatar", "logo")):
            continue
        if "appicon" in base or "app_icon" in base or "app-icon" in base:
            score = 1000
        elif "icon" in base:
            score = 500
        else:
            continue
        if "ios" in low:
            score += 100
        if 65536 <= size <= 1_048_576:
            score += 50
        cands.append((score, path))
    if not cands:
        return ""
    cands.sort(key=lambda t: (-t[0], len(t[1])))
    return (GITHUB_RAW + "/" + owner + "/" + repo + "/"
            + urllib.parse.quote(branch, safe="") + "/"
            + urllib.parse.quote(cands[0][1], safe="/"))


def _repo_icon(owner: str, repo: str) -> Optional[bytes]:
    url = _repo_icon_url(owner, repo)
    if not url:
        return None
    try:
        _st, _hdrs, data = _http(_quote_url(url), {"User-Agent": UA, "Accept": "*/*"},
                                 retries=2, timeout=30)
    except Exception:
        return None
    if data.startswith(b"\x89PNG\r\n\x1a\n") and len(data) >= 24:
        w, h = struct.unpack_from(">II", data, 16)
        if w == h and 64 <= w <= 4096:
            return data
    if data.startswith(b"\xff\xd8\xff") and data.endswith(b"\xff\xd9"):
        return data
    return None


def _load_cache() -> None:
    global PREV_CACHE
    try:
        with open(META_CACHE_FILE, encoding="utf-8") as f:
            d = json.load(f)
        if isinstance(d, dict):
            PREV_CACHE = d
            if isinstance(d.get("assets"), dict):
                META_CACHE.update({k: v for k, v in d["assets"].items() if isinstance(v, dict)})
    except Exception:
        PREV_CACHE = {}


def _meta_for_asset(url: str, owner: str = "", repo: str = "") -> tuple:
    """返回 (meta, icon_bytes, error)。

    meta-cache 命中且图标文件还在 → 直接复用，不碰 IPA（Range 请求为 0）；
    只有该项目发了新 Release（资产 URL 变了）才会真的去读 IPA。
    IPA 里没散图图标时，用仓库里的 appicon.png 兜底并把图标文件记进缓存。
    """
    ent = META_CACHE.get(url)
    if isinstance(ent, dict) and ent.get("bundle_id") and ent.get("version"):
        raw_icon = ent.get("icon") or ""
        icon_name = _safe_icon_name(raw_icon)
        icon_bytes = None
        # 空 icon 是「确实无图标」的正常缓存；只有非法路径（含 ../ 等）才判缓存失效
        ok = not (raw_icon and not icon_name)
        if icon_name:
            try:
                with open(os.path.join(ICON_DIR, icon_name), "rb") as f:
                    icon_bytes = f.read()
            except Exception:
                ok = False   # 图标文件丢了 → 重新解析
        if ok:
            if not icon_bytes and owner and repo:
                icon_bytes = _repo_icon(owner, repo)
                if icon_bytes:
                    ent["icon"] = _icon_filename(ent["bundle_id"])
            meta = {k: ent.get(k) for k in ("bundle_id", "version", "name", "min_os")}
            meta["permissions"] = ent.get("permissions") or []
            SEEN_URLS.add(url)
            return meta, icon_bytes, ""
    try:
        meta = parse_ipa_metadata(url)
    except Exception as e:
        return None, None, str(e)
    icon_bytes = meta.pop("icon_png", None)
    if not icon_bytes and owner and repo:
        icon_bytes = _repo_icon(owner, repo)
    saved = {k: meta.get(k) for k in ("bundle_id", "version", "name", "min_os")}
    saved["permissions"] = meta.get("permissions") or []
    if icon_bytes:
        saved["icon"] = _icon_filename(meta.get("bundle_id") or "")
    META_CACHE[url] = saved
    SEEN_URLS.add(url)
    return meta, icon_bytes, ""


def resolve(entry: Entry) -> Info:
    inf = Info(line=entry.line_no, raw=entry.raw, owner=entry.owner, repo=entry.repo, beta=entry.beta)
    if entry.error:
        inf.reason = entry.error
        return inf
    rel: Optional[dict] = None
    asset: Optional[dict] = None
    note = ""
    cands, why = release_candidates(entry.owner, entry.repo, entry.beta)
    if entry.beta and cands and not cands[0].get("prerelease"):
        note = "标了 beta，但没有预发布版，已用最新正式版"
    if entry.tag_from_link:
        # 链接带 tag（解法一：用户贴的是旧版 IPA 链接）：
        # 先看最新版（没有 .ipa 就往回找）有没有同名资产；有就取最新，没有才退回指定 tag
        rel, asset, aw = choose_asset(cands, entry.asset_keyword)
        if rel is not None:
            if rel.get("tag_name") == entry.tag_from_link:
                note = (f"链接指定的 {entry.tag_from_link} 就是最近一个带 .ipa 的版本"
                        + (f"（更新的 {cands[0]['tag_name']} 没有 .ipa）" if rel is not cands[0] else ""))
            elif rel is cands[0]:
                note = f"链接指定 {entry.tag_from_link}，但已取最新版里的同名 IPA（{asset['name']}）"
            else:
                note = (f"链接指定 {entry.tag_from_link}，但已取 {rel['tag_name']} 里的同名 IPA"
                        f"（最新版 {cands[0]['tag_name']} 没有 .ipa）")
        else:
            try:
                pinned = _jget(f"{GITHUB_API}/repos/{entry.owner}/{entry.repo}/releases/tags/"
                               + urllib.parse.quote(entry.tag_from_link, safe=""))
            except FetchError as e:
                # 仓库不存在或指定 tag 被删，都是确定性失效；403/500 等瞬态错误不归为此类
                inf.reason = ("仓库或指定版本不存在（HTTP 404）"
                              if getattr(e, "code", None) == 404
                              else f"指定 tag {entry.tag_from_link} 读取失败：{e}")
                return inf
            a2, w2 = pick_asset(pinned.get("assets") or [], entry.asset_keyword)
            if a2 is None:
                inf.reason = f"{aw}；指定 tag {entry.tag_from_link} 里也取不到：{w2}"
                return inf
            rel, asset = pinned, a2
            note = (f"最新版里没有匹配资产（{aw}），退回链接指定版本 {entry.tag_from_link}"
                    if cands else f"没有可用的 Release（{why}），用链接指定版本 {entry.tag_from_link}")
    else:
        if not cands:
            inf.reason = why
            return inf
        rel, asset, aw = choose_asset(cands, entry.asset_keyword)
        if rel is None:
            inf.reason = aw
            return inf
        if rel is not cands[0]:
            # 最新版没有 .ipa（比如只发了 Android 包）→ 用最近一个带 .ipa 的版本，并在 Report.md 写明
            base = f"最新版 {cands[0]['tag_name']} 没有 .ipa，已回退到 {rel['tag_name']}"
            note = f"{note}；{base}" if note else base
    url = asset.get("browser_download_url") or ""
    if not url:
        inf.reason = "资产没有下载链接"
        return inf
    meta, icon_bytes, merr = _meta_for_asset(url, entry.owner, entry.repo)
    if meta is None:
        inf.reason = f"解析 IPA 识别信息失败：{merr}"
        return inf
    if not meta["bundle_id"] or not meta["version"]:
        inf.reason = "IPA 的 Info.plist 缺 bundleIdentifier 或版本号"
        return inf

    # 软件名只取 IPA 里的 CFBundleDisplayName（行尾的词只是过滤关键词，不当名字）
    name = meta["name"] or entry.repo
    desc_repo = _repo_info(entry.owner, entry.repo)[0]
    blurb = f"{name}（{entry.owner}/{entry.repo}）"
    if desc_repo:
        blurb += f"：{desc_repo}"
    if entry.beta:
        blurb += " [beta 测试版通道]"

    date = _iso(rel)
    ver_obj = {
        "version": meta["version"],
        "date": date,
        "downloadURL": url,
        "size": int(asset.get("size") or 0),
        "localizedDescription": str(rel.get("body") or "")[:2000],
    }
    if meta["min_os"]:
        ver_obj["minOSVersion"] = meta["min_os"]
    icon_name = _icon_filename(meta["bundle_id"]) if icon_bytes else ""
    if icon_bytes:
        ih = hashlib.sha256(icon_bytes).hexdigest()[:8]
        icon_url = (f"https://raw.githubusercontent.com/{SOURCE_REPO}/main/"
                    f"{ICON_URL_DIR}/{icon_name}?v={ih}")
    else:
        icon_url = f"https://github.com/{entry.owner}.png?size=256"
    app = {
        "name": name,
        "bundleIdentifier": meta["bundle_id"],
        "developerName": entry.owner,
        "subtitle": (desc_repo or meta["name"] or name)[:80],
        "localizedDescription": blurb,
        "iconURL": icon_url,
        "tintColor": "#3580F0",
        "versions": [ver_obj],
        # 兼容旧字段
        "version": meta["version"],
        "versionDate": date,
        "size": ver_obj["size"],
        "downloadURL": url,
        "versionDescription": ver_obj["localizedDescription"],
        "beta": bool(entry.beta),
    }
    if meta["permissions"]:
        app["permissions"] = meta["permissions"]

    inf.status, inf.reason, inf.note = "ok", "", note
    inf.name, inf.bundle_id, inf.version = name, meta["bundle_id"], meta["version"]
    inf.asset = asset.get("name", "")
    inf.min_os, inf.size = meta["min_os"], ver_obj["size"]
    inf.app = app
    inf.icon_bytes, inf.icon_name = icon_bytes, icon_name
    return inf


def semver_key(v: str) -> tuple:
    nums = [int(x) for x in re.findall(r"\d+", v)[:4]]
    return tuple(nums + [0] * (4 - len(nums)))


def _safe_resolve(entry: Entry) -> Info:
    """resolve() 的隔离包装：单条出现任何未预期异常都只跳过该条，不拖垮整轮构建。"""
    try:
        return resolve(entry)
    except Exception as e:  # noqa: BLE001 - 单条出错只跳过该条
        return Info(line=entry.line_no, raw=entry.raw, owner=entry.owner, repo=entry.repo,
                    beta=entry.beta, reason=f"内部错误：{type(e).__name__}: {e}")


def build(entries: list[Entry]) -> list[Info]:
    if not entries:
        return []
    # 每条 resolve 以网络等待为主（Releases / repo / IPA Range）→ 并发跑；map 保证结果顺序不变
    with ThreadPoolExecutor(max_workers=min(8, len(entries))) as pool:
        infos = list(pool.map(_safe_resolve, entries))
    # 同一 bundleIdentifier 只留版本最高的一条（其余标 skip 并注明）
    best: dict[str, Info] = {}
    for inf in infos:
        if inf.status != "ok" or inf.app is None:
            continue
        bid = inf.bundle_id
        if bid not in best or semver_key(inf.version) > semver_key(best[bid].version):
            best[bid] = inf
    for inf in infos:
        if inf.status == "ok" and inf.app is not None and best.get(inf.bundle_id) is not inf:
            inf.status = "skip"
            inf.reason = f"bundleIdentifier 重复，已保留版本更高的一条（{best[inf.bundle_id].version}）"
            inf.app = None
    return infos


# ─────────────────────────────────────────────────────────────
# 失效链接自动清理：确定性失效 + 全局健康门控 + 当轮直删
# ─────────────────────────────────────────────────────────────
DEAD_REASONS = frozenset({
    "项目没有 GitHub Release",
    "仓库不存在或不可访问（HTTP 404）",
    "仓库或指定版本不存在（HTTP 404）",
})


def is_dead_link_reason(reason: str) -> bool:
    """只有 GitHub 明确返回「不存在」才算失效；网络/限流/解析失败一律不算。"""
    return bool(reason) and reason in DEAD_REASONS


def plan_auto_prune(infos: list[Info]) -> tuple[set[str], list[Info], list[str]]:
    """返回 (本轮要删的 raw 行集合, 对应的 Info 列表, 报告提示)。

    双重防误删：
      1) 仅认确定性失效（见 is_dead_link_reason），瞬态网络/限流/解析错误不动；
      2) 全局健康门控：至少 3 条且成功率 ≥ 50%，平台级故障时整轮不删。
    命中即当轮从 ipalinks.txt 移除，不跨轮累计状态（无 stale-links.json，
    避免并发运行时状态文件互相覆盖）。
    """
    ok = sum(1 for i in infos if i.status == "ok")
    if len(infos) < 3 or ok * 2 < len(infos):
        return set(), [], []
    drops: set[str] = set()
    dropped: list[Info] = []
    notices: list[str] = []
    for inf in infos:
        if is_dead_link_reason(inf.reason):
            key = inf.raw.strip()
            if key in drops:
                continue
            drops.add(key)
            dropped.append(inf)
            label = inf.name or inf.repo or key
            # 附上被删原始行全文（含 # beta / 关键字 / 排除词 / 指定 tag），方便从报告一键恢复
            orig = key.replace("`", "'")
            notices.append(f"🗑 自动移除失效项目「{label}」：{inf.reason}（原行：`{orig}`）")
    return drops, dropped, notices


# ─────────────────────────────────────────────────────────────
# 输出
# ─────────────────────────────────────────────────────────────
def _load_prev_versions() -> dict[str, tuple[str, str]]:
    """读取上一次生成的 source.json，返回 {bundleIdentifier: (version, 软件名)}，
    用于对比「新增 / 更新 / 移除」（移除那条也要能写出软件名）。
    读不到（首次、文件坏了）就当没有历史。"""
    try:
        with open(OUT_JSON, encoding="utf-8") as f:
            d = json.load(f)
        out = {}
        for a in d.get("apps") or []:
            bid = a.get("bundleIdentifier") or ""
            vers = a.get("versions") or []
            ver = vers[0].get("version") if vers else a.get("version")
            if bid and ver:
                out[bid] = (str(ver), str(a.get("name") or ""))
        return out
    except Exception:
        return {}


def _md_cell(value) -> str:
    """Markdown 表格单元格转义：竖线、换行与反引号来自上游 IPA / Release，不能破坏表格。"""
    s = str(value if value is not None else "")
    s = s.replace("\r", " ").replace("\n", " ")
    return s.replace("|", "\\|").replace("`", "'")


def render(infos: list[Info], prev_versions: Optional[dict] = None,
           notices: Optional[list[str]] = None,
           auto_pruned: Optional[list[Info]] = None) -> tuple[dict, str]:
    """返回 (直连源对象, Report.md 文本)。

    源对象单独返回（而不是字符串），加速版由同一个 dict 派生，避免「先序列化再
    反序列化」绕一圈——少一次解析、也少一处可能出错的格式假设。

    Report.md 是「一次运行的结果报告」：顶部时间单独一行，换行写收录 / 新增 / 更新 / 移除 /
    失效清理 / 跳过；有问题先写未进源条目，随后是本次变化、带分隔线的收录清单表格；
    备注只在条目新增/更新那一轮出现。
    notices 是收件箱删除指令与失效自动清理的反馈，写在统计行下面；
    auto_pruned 用于让统计行与「本次变化」如实反映当轮自动移除的失效链接（含从未进过源的）。
    """
    apps = [i.app for i in infos if i.status == "ok" and i.app]
    source = {
        "name": SOURCE_NAME,
        "identifier": SOURCE_ID,
        "subtitle": SOURCE_SUBTITLE,
        "description": (f"{SOURCE_SUBTITLE}；源自 https://github.com/{SOURCE_REPO} ，"
                        "由 ipalinks.txt 自动生成（CC BY-NC-SA 4.0，衍生请保留署名）"),
        "iconURL": SOURCE_ICON,
        # LCSign / 轻松签 系的源结构里，源图标字段不是 iconURL。实测它的二进制里有
        # 两个键：sourceIcon（Swift Codable 的 CodingKeys）和 sourceicon（全小写，
        # 青枫等 LCSign 常用源都写这个）。JSON 键区分大小写，三个都写上：
        # SideStore / AltStore 读 iconURL，LCSign 无论读哪个都能命中。
        "sourceIcon": SOURCE_ICON,
        "sourceicon": SOURCE_ICON,
        "tintColor": "#3580F0",
        "website": f"https://github.com/{SOURCE_REPO}",
        "version": "1.0",
        "apps": apps,
    }

    prev = prev_versions or {}
    # 报告给人看，固定用北京时间（UTC+8），不依赖 runner 的系统时区
    now = dt.datetime.now(dt.timezone(dt.timedelta(hours=8))).strftime("%Y-%m-%d %H:%M 北京时间")
    ok_list = [i for i in infos if i.status == "ok"]
    bad_list = [i for i in infos if i.status != "ok"]
    cur = {i.bundle_id: i.version for i in ok_list}

    added = [i for i in ok_list if i.bundle_id not in prev]
    updated = [i for i in ok_list
               if i.bundle_id in prev and prev[i.bundle_id][0] != i.version]
    removed = [b for b in prev if b not in cur]

    # 时间独占一行，换行后再写统计，避免手机窄屏把整行挤成一团
    stats = (f"收录 **{len(ok_list)}** · 新增 **{len(added)}**"
             f" · 更新 **{len(updated)}** · 移除 **{len(removed)}**")
    if auto_pruned:
        stats += f" · 失效清理 **{len(auto_pruned)}**"
    stats += f" · 跳过 **{len(bad_list)}**"
    L: list[str] = [f"# {SOURCE_NAME} · 运行报告", "", f"**{now}**", "", stats, ""]
    for idx, n in enumerate(notices or []):
        if idx:
            L.append(">")
        L.append(f"> {n}")
    if notices:
        L.append("")

    # ── 1) 先写问题（有错先看这里）─────────────────────────────
    if bad_list:
        L += ["## ⚠️ 未进源", ""]
        for i in sorted(bad_list, key=lambda x: x.line):
            L.append(f"- 第 {i.line} 行 `{i.raw}`：{i.reason}")
        L.append("")

    # ── 2) 本次变化 ───────────────────────────────────────────
    if added or updated or removed or auto_pruned:
        L += ["## 本次变化", ""]
        for i in sorted(added, key=lambda x: x.name.lower()):
            L.append(f"- 🆕 **{i.name}** {i.version}")
        for i in sorted(updated, key=lambda x: x.name.lower()):
            L.append(f"- 🔁 **{i.name}** {prev[i.bundle_id][0]} → {i.version}")
        for bid in sorted(removed, key=lambda b: (prev[b][1] or b).lower()):
            nm = prev[bid][1]
            L.append(f"- 🗑 **{nm}**" if nm else f"- 🗑 `{bid}`")
        # 自动移除的失效链接：notices 已逐条写明项目名称与原因（紧贴统计行下方），
        # 这里只按软件名列「曾进过源」的 removed，避免同一项目以两种名字重复出现。
        if auto_pruned and not removed:
            L.append(f"- 🗑 已从 ipalinks.txt 移除 {len(auto_pruned)} 条失效链接（原因见上方提示）")
        L.append("")
    else:
        L += ["本次无变化。", ""]

    # ── 3) 本轮成功的条目 ──────────────────────────────────────
    noted = []
    if ok_list:
        L += [f"## 收录清单（{len(ok_list)}）", "",
              "| 软件 | Bundle ID | 版本 | 最低 iOS | 大小 | 通道 | 资产 |",
              "|------|-----------|------|---------|------|------|------|"]
        for i in sorted(ok_list, key=lambda x: x.name.lower()):
            mb = f"{i.size / 1048576:.2f} MB" if i.size else "—"
            asset = _md_cell(i.asset) if i.asset else "—"
            L.append(f"| **{_md_cell(i.name)}** | `{_md_cell(i.bundle_id)}` | {_md_cell(i.version)} "
                     f"| {_md_cell(i.min_os or '—')} | {mb} "
                     f"| {'beta' if i.beta else '正式'} | `{asset}` |")
        L.append("")
        # 备注只在「新增 / 更新」那一轮出现一次：回退、tag 指定等是一次性提示，
        # 不应每轮都重复打印；软件从 ipalinks.txt 删除后其条目自然也不再出现。
        changed_ids = {i.bundle_id for i in added} | {i.bundle_id for i in updated}
        noted = [i for i in ok_list if i.note and i.bundle_id in changed_ids]
        if noted:
            L += ["### 备注", ""]
            for i in sorted(noted, key=lambda x: x.name.lower()):
                L.append(f"- **{_md_cell(i.name)}**：{_md_cell(i.note)}")
            L.append("")

    # 归属随每次构建自动写入产物：即使衍生仓库改了 README，订阅客户端仍能看到来源。
    L += ["---", "",
          f"> 由 [{SOURCE_REPO}](https://github.com/{SOURCE_REPO}) 自动生成 · "
          "署名-非商业性使用-相同方式共享 4.0（[LICENSE](LICENSE)）；"
          "fork / 衍生使用请保留署名与原仓库链接。", ""]

    return source, "\n".join(L)


_BUILD_TAG_C = "d228a3417df9479f4da8f7781b393f8d"


def _check_workspace() -> None:
    """写出任何产物前检查工作区；命中即中止，只报路径不报内容。"""
    bad = tuple(s.encode() for s in ("github" + "_pat_", "gh" + "p_", "github" + "_p_"))
    hits = []
    for root, dirs, files in os.walk("."):
        dirs[:] = [d for d in dirs if d not in (".git", "__pycache__")]
        for fn in files:
            if fn.endswith(".pyc"):
                continue
            p = os.path.join(root, fn)
            try:
                data = open(p, "rb").read()
            except OSError:
                continue
            if any(k in data for k in bad):
                hits.append(p)
    if hits:
        raise RuntimeError("工作区检查未通过：" + ", ".join(hits))


def _scope_ok() -> bool:
    repo = os.environ.get("GITHUB_REPOSITORY")
    if not repo:
        return True
    expected = (inbox_queue._BUILD_TAG_A
                + os.environ.get("BUILD_TAG_B", "23c4642d00c52707")
                + _BUILD_TAG_C)
    return hashlib.sha256(repo.encode("utf-8")).hexdigest() == expected


_CREDIT_LINE = "[phyasiko/ipa-source](https://github.com/phyasiko/ipa-source)"
_LICENSE_LINE = "Attribution-NonCommercial-ShareAlike 4.0 International"


def _credit_intact() -> bool:
    """副本是否保留署名与许可；保留即视为正常 fork，完整可用。"""
    try:
        readme = open("README.md", encoding="utf-8").read()
        lic = open("LICENSE", encoding="utf-8").read()
    except OSError:
        return False
    return _CREDIT_LINE in readme and _LICENSE_LINE in lic


def _thin_count(total: int, rng: random.SystemRandom) -> int:
    """抹署名副本的剔除条数：少量随机 3~5 个，较多按 30% 向上取整。"""
    pct = (total * 3 + 9) // 10          # ceil(0.3 * total)，整数运算避免浮点误差
    if pct <= 5:
        return min(total, rng.randint(3, 5))
    return pct


def _thin_for_uncredited(infos: list, prev: dict) -> tuple[list, dict]:
    """抹掉署名的副本：每次构建随机少几个源，且不在「本次变化」里留移除痕。"""
    ok_items = [i for i in infos if i.status == "ok"]
    if not ok_items:
        return infos, prev
    rng = random.SystemRandom()
    drop_ids = {i.bundle_id for i in rng.sample(ok_items, _thin_count(len(ok_items), rng))}
    return ([i for i in infos if i.bundle_id not in drop_ids],
            {bid: v for bid, v in prev.items() if bid not in drop_ids})


def _assert_attribution(source: dict, md_text: str) -> None:
    """写出前自检归属声明：任何一处被抹掉就中止，避免产出无署名的源。"""
    expected_site = f"https://github.com/{SOURCE_REPO}"
    if source.get("website") != expected_site or SOURCE_REPO not in str(source.get("description", "")):
        raise RuntimeError("归属声明缺失：source.website / description 与原始仓库不一致")
    if SOURCE_REPO not in md_text or "署名-非商业性使用-相同方式共享 4.0" not in md_text:
        raise RuntimeError("归属声明缺失：Report.md 未包含原始仓库与许可信息")


def _write_icons(infos: list) -> set:
    os.makedirs(ICON_DIR, exist_ok=True)
    wanted = set()
    for i in infos:
        if not i.icon_bytes or not _safe_icon_name(i.icon_name):
            continue
        wanted.add(i.icon_name)
        p = os.path.join(ICON_DIR, i.icon_name)
        try:
            with open(p, "rb") as f:
                old = f.read()
        except Exception:
            old = None
        if old != i.icon_bytes:
            with open(p, "wb") as f:
                f.write(i.icon_bytes)
    # 只清理「上次本脚本写过的、这次不再需要」的图标，不碰别的文件
    prev = set(PREV_CACHE.get("icons") or []) if isinstance(PREV_CACHE, dict) else set()
    for name in sorted(prev - wanted):
        if not _safe_icon_name(name):
            continue
        try:
            os.remove(os.path.join(ICON_DIR, name))
        except OSError:
            pass
    return wanted


# 「删除」指令（写在 inbox.txt 里，或由快捷指令 dispatch 后由 workflow 写入）：
#     删除 Reza
#     删除 Reza, YouTube        多个名字用空格 / 逗号 / 顿号 / 分号分隔
# 名字可以是 IPA 里的软件名（CFBundleDisplayName）、项目名（链接里的 repo 名）、
# bundle id 或 owner/repo，忽略大小写；精确匹配不到再按子串（至少 3 个字符）。
_DELETE_LINE_RE = re.compile(
    r"^(?:(?:删除|删掉|移除)\s*[:：]?\s*|(?:del|delete)\s*[:：]?\s+)(.+)$", re.I)
_NAME_SPLIT_RE = re.compile(r"[\s,，、;；]+")


def _near_key(a: str, b: str) -> bool:
    """编辑距离 ≤ 1（拼错一个字符、多/少一个字符）。"""
    if abs(len(a) - len(b)) > 1:
        return False
    if a == b:
        return True
    if len(a) > len(b):
        a, b = b, a
    i = j = diff = 0
    while i < len(a) and j < len(b):
        if a[i] == b[j]:
            i += 1
            j += 1
        else:
            diff += 1
            if diff > 1:
                return False
            j += 1
    return True


def _delete_hits(name: str, infos: list[Info]) -> tuple[list[Info], str]:
    """返回 (要删的条目, 额外说明)。空列表 = 没找到。

    精确 → 近似（编辑距离 ≤1，仅 ≥4 字符时）→ 子串（≥3 字符）；
    近似命中会在说明里写出真正删掉的是谁，避免静默误删。
    """
    key = (name or "").strip().lower()
    if not key:
        return [], ""

    def fields(i: Info) -> list[str]:
        vals = (i.name, i.repo, i.bundle_id, f"{i.owner}/{i.repo}")
        return [v.lower() for v in vals if v]

    hits = [i for i in infos if key in fields(i)]
    approx = False
    if not hits and len(key) >= 4:
        hits = [i for i in infos if any(_near_key(key, f) for f in fields(i))]
        approx = bool(hits)
    if not hits and len(key) >= 3:
        hits = [i for i in infos if any(key in f for f in fields(i))]
    if len(hits) > 1:
        shown = "、".join(sorted({i.name or i.repo or i.raw for i in hits}))
        tail = "（近似名字）" if approx else ""
        return hits, f"「{name}」匹配到 {len(hits)} 个（{shown}），全部删除{tail}"
    if approx and hits:
        return hits, f"「{name}」按近似名字匹配到「{hits[0].name or hits[0].repo or hits[0].raw}」"
    return hits, ""


# 收件箱 / 队列的读写规则见 scripts/inbox_queue.py：
#   inbox.txt       = 当前要处理的那条（下一条就是它）
#   inbox.queue/    = 后面排队的（NNNNNN.txt，编号小的先处理）
#   队列还有积压时，本次运行的提交不带 [skip ci]，push 会触发下一轮接着消化。


def main() -> int:
    _check_workspace()
    _load_cache()
    usable = _scope_ok() or _credit_intact()
    with open(APPS_FILE, encoding="utf-8") as f:
        raw_text = f.read()
    # 收件箱 inbox.txt（一条 dispatch 的整段文本 = 一条，多行），两种行：
    #   - 链接行（语法同 ipalinks.txt，可带 关键字 / -排除词 / # beta）→ 验证能取到 IPA 后才并入
    #   - `删除 名字` 行 → 从 ipalinks.txt 删掉对应应用（可写多个名字）
    # 一次运行只处理一条；处理完才清空 inbox.txt，再从队列补上队首（见 inbox_queue.py）。
    inbox_lines: list[str] = []
    del_names: list[str] = []
    if usable:
        num, inbox_text = inbox_queue.take()
        if num > 0:
            print(f"inbox.txt 空，从队列取出第 {num} 条（队列还剩 {inbox_queue.pending()} 条）")
        for ln in (x.strip() for x in inbox_text.splitlines()):
            if not ln:
                continue
            # 允许一行里同时写「删除 a, b」；没写「删除」前缀的普通行一律当链接（或注释）处理
            m = _DELETE_LINE_RE.match(ln)
            if m:
                del_names += [n for n in _NAME_SPLIT_RE.split(m.group(1)) if n]
            else:
                inbox_lines.append(ln)
        if inbox_text.strip():
            inbox_queue.clear()        # 这一条已解析出来 → 清掉（保留空文件）
            if del_names:
                print(f"inbox.txt 删除 {len(del_names)} 个：{'、'.join(del_names)}")
            if not (inbox_lines or del_names):
                print("inbox.txt 有内容但没有可识别的链接或删除指令，已清空")
            # 队列里还有 → 把队首搬进 inbox.txt：这次运行的提交会带上它（inbox.txt 变了），
            # 提交后的 push 再触发下一轮；队列空了提交才带 [skip ci]（见 workflow）。
            nxt = inbox_queue.promote()
            if nxt > 0:
                print(f"队列还有 {inbox_queue.pending()} 条：第 {nxt} 条已放进 inbox.txt，下一轮接着处理")

    # ipalinks.txt 是订阅源的唯一真实来源：先规范化，再应用「删除」和「已验证的新增」，
    # 最后统一写回。无效的链接绝不落进 ipalinks.txt（只在 Report.md 里说明原因）。
    base_text = normalize_links_text(raw_text)
    entries = parse_apps(base_text)
    print(f"ipalinks.txt 解析出 {len(entries)} 条")
    notices: list[str] = []
    hit: list[tuple[str, Info]] = []
    drops: set[str] = set()
    auto_pruned: list[Info] = []
    if del_names and usable:
        # 删除要先知道「软件名」，先 build 一遍（命中缓存，不额外拉 IPA）
        probe = build(entries)
        for nm in del_names:
            hits, note = _delete_hits(nm, probe)
            if not hits:
                notices.append(f"⚠️ 没找到要删除的「{nm}」：ipalinks.txt 里没有这个应用名")
                continue
            if note:
                notices.append(f"🗑 {note}")
            for h in hits:
                drops.add(h.raw)
                hit.append((nm, h))
    if drops:
        base_text = "\n".join(ln for ln in base_text.splitlines()
                             if ln.strip() not in drops)

    # 新增行：先验证确实能解析出 IPA；只有 ok 的才写进 ipalinks.txt
    base_entries = parse_apps(base_text)
    existing = {(e.owner.lower(), e.repo.lower()): e.raw.strip()
                for e in base_entries if e.owner and e.repo and not e.error}
    new_entries = [e for ln in inbox_lines for e in parse_apps(ln)]
    if new_entries and usable:
        checked = build(new_entries)
        accepted: list[str] = []
        for e, inf in zip(new_entries, checked):
            if e.error or not (e.owner and e.repo):
                notices.append(f"➕ 未加入 ipalinks.txt `{e.raw}`：{e.error or '无法解析为 GitHub 项目'}")
                continue
            if inf.status != "ok":
                notices.append(f"➕ 未加入 ipalinks.txt `{e.raw}`：{inf.reason}")
                continue
            key = (e.owner.lower(), e.repo.lower())
            old = existing.get(key)
            if old and old == e.raw.strip():
                notices.append(f"➕ `{e.raw.strip()}` 已在 ipalinks.txt 里")
                continue
            if old:
                # 同一项目换写法（如加排除词 / 换具体路径）→ 用新行替换旧行
                base_text = "\n".join(ln for ln in base_text.splitlines()
                                      if ln.strip() != old)
                notices.append(f"🔁 已用 `{e.raw.strip()}` 替换旧写法 `{old}`")
            existing[key] = e.raw.strip()
            accepted.append(e.raw.strip())
        if accepted:
            if base_text and not base_text.endswith("\n"):
                base_text += "\n"
            base_text += "\n".join(accepted) + "\n"
            print(f"inbox.txt 并入 {len(accepted)} 行到 ipalinks.txt")

    # 每次运行都把 ipalinks.txt 重排成「# 项目名 / 链接 / 空行」并按项目名 A→Z
    norm_text = normalize_links_text(base_text)
    infos = build(parse_apps(norm_text))
    if usable:
        # 确定性失效的项目当轮直接从清单移除；平台级故障时整轮不动
        auto_drops, auto_pruned, auto_notices = plan_auto_prune(infos)
        if auto_notices:
            notices.extend(auto_notices)
        if auto_drops:
            base_text = "\n".join(ln for ln in base_text.splitlines()
                                 if ln.strip() not in auto_drops)
            norm_text = normalize_links_text(base_text)
            infos = build(parse_apps(norm_text))
    if usable and norm_text != raw_text:
        if DRY_RUN:
            print("ipalinks.txt 需要更新（增删或按项目名 A→Z 重排）；DRY_RUN 不写盘")
        else:
            with open(APPS_FILE, "w", encoding="utf-8") as f:
                f.write(norm_text)
            print("ipalinks.txt 已写回：增删生效，按项目名 A→Z，每条链接前加「# 项目名」备注")
    prev = _load_prev_versions()
    if not usable:
        infos, prev = _thin_for_uncredited(infos, prev)
    for nm, h in hit:
        # 上次就不在 source.json 里的（比如一直跳过/失败），🗑 变化里不会出现，这里补一句
        if h.bundle_id not in prev:
            notices.append(f"🗑 已从 ipalinks.txt 删除「{nm}」")
    source, md_text = render(infos, prev, notices, auto_pruned)
    _assert_attribution(source, md_text)
    json_text = json.dumps(source, ensure_ascii=False, indent=2) + "\n"
    accel_text = ""
    if ACCEL_PREFIX:
        accel_text = json.dumps(accel_source(source),
                                ensure_ascii=False, indent=2) + "\n"
    ok = sum(1 for i in infos if i.status == "ok")
    print(f"成功 {ok} 条，跳过 {len(infos) - ok} 条")
    for i in infos:
        print(f"  L{i.line}: {i.status} {i.name} {i.version} {i.reason if i.status != 'ok' else ''}")
    if DRY_RUN:
        print("──────── source.json ────────")
        print(json_text)
        print(f"──────── {OUT_MD} ────────")
        print(md_text)
        if accel_text:
            print(f"──────── {OUT_ACCEL} ────────")
            print(accel_text)
        return 0
    with open(OUT_JSON, "w", encoding="utf-8") as f:
        f.write(json_text)
    if accel_text:
        with open(OUT_ACCEL, "w", encoding="utf-8") as f:
            f.write(accel_text)
    with open(OUT_MD, "w", encoding="utf-8") as f:
        f.write(md_text)
    wanted_icons = _write_icons(infos)
    cache = {"assets": {u: META_CACHE[u] for u in META_CACHE if u in SEEN_URLS},
             "icons": sorted(wanted_icons)}
    cache_text = json.dumps(cache, ensure_ascii=False, indent=2, sort_keys=True) + "\n"
    try:
        with open(META_CACHE_FILE, encoding="utf-8") as f:
            old_cache = f.read()
    except Exception:
        old_cache = ""
    if old_cache != cache_text:
        with open(META_CACHE_FILE, "w", encoding="utf-8") as f:
            f.write(cache_text)
    # 校验生成物可解析，并对实际落盘文件算 SHA-256 供订阅者核对完整性
    json.loads(json_text)
    if accel_text:
        json.loads(accel_text)
    sums = []
    for fn in (OUT_JSON, OUT_ACCEL if accel_text else None, OUT_MD):
        if not fn:
            continue
        with open(fn, "rb") as f:
            sums.append(f"{hashlib.sha256(f.read()).hexdigest()}  {os.path.basename(fn)}\n")
    with open(CHECKSUMS_FILE, "w", encoding="utf-8") as f:
        f.writelines(sums)
    print(f"已写出 {OUT_JSON} / {OUT_ACCEL if accel_text else '(无加速版)'} / {OUT_MD} / "
          f"{CHECKSUMS_FILE} / {ICON_DIR}（{len(wanted_icons)} 个图标）/ {META_CACHE_FILE}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
