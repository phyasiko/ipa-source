#!/usr/bin/env python3
"""
ipa-source 生成器：读取 ipalinks.txt（一行一个 GitHub 链接），生成：
  - source.json        直连版软件源（AltSource v2，SideStore / AltStore / LCSign 可直接添加）
  - source-accel.json  加速版软件源：结构相同，但 downloadURL 与图标 URL 都套了加速前缀
  - APPS.md             人类可读的索引与本次抓取状态（含跳过原因）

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
  ICON_DIR / META_CACHE     图标目录 / 解析缓存路径（默认 icons / meta-cache.json）
  DRY_RUN=1                 不写文件，只打印
"""
from __future__ import annotations

import copy
import datetime as dt
import hashlib
import json
import os
import plistlib
import re
import struct
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
import zlib
from dataclasses import dataclass
from typing import Optional

GITHUB_API = os.environ.get("GITHUB_API_BASE", "https://api.github.com")
# 网页基址：仅本地模拟测试时改为 http://127.0.0.1:PORT，生产环境保持 https://github.com
GITHUB_WEB = os.environ.get("GITHUB_WEB_BASE", "https://github.com").rstrip("/")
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
OUT_JSON = os.environ.get("SOURCE_FILE", "source.json")
OUT_ACCEL = os.environ.get("ACCEL_FILE", "source-accel.json")
OUT_MD = os.environ.get("INDEX_FILE", "APPS.md")
ICON_DIR = os.environ.get("ICON_DIR", "icons")          # app 图标存放目录（仓库内）
ICON_URL_DIR = "icons"                                  # source.json 里图标 URL 的路径段
META_CACHE_FILE = os.environ.get("META_CACHE", "meta-cache.json")
META_CACHE: dict = {}       # downloadURL -> 解析结果（避免每天重复读 IPA）
PREV_CACHE: dict = {}       # 上次落盘的缓存（用于清理旧图标）
SEEN_URLS: set = set()

UA = "ipa-source-builder/1.0"
RANGE_TAIL = 131072          # 尾部读取上限 128KB（EOCD + 中央目录）
MAX_PLIST_BYTES = 1_500_000  # Info.plist 解压后上限
BETA_FLAGS = {"beta", "测试版", "测试"}

# 速测（决定每个 app 在「加速源」里走直连还是走代理）：
#   没配 ACCEL_SPEED=1 就不测速，加速源里的链接全部套代理（旧行为，本地自测默认走这条）。
#   配了则对每个 app 的资产链接做一次 Range 小窗口测速，取中位数，谁快用谁：
#   直连快 → 加速源里这个 app 也用直连链接；代理快 → 用带前缀的链接。
SPEED_CHECK = os.environ.get("ACCEL_SPEED") == "1"
SPEED_SKIP = int(os.environ.get("SPEED_SKIP", "524288"))          # 跳过开头（避开 TLS/首包）
SPEED_BYTES = int(os.environ.get("SPEED_BYTES", "800000"))       # 每边最多读这么多字节
SPEED_MAX_SECONDS = float(os.environ.get("SPEED_MAX_SECONDS", "5"))   # 每边最长读这么久
SPEED_SAMPLES = int(os.environ.get("SPEED_SAMPLES", "2"))          # 每边采样次数，取中位数
SPEED_CACHE_FILE = os.environ.get("SPEED_CACHE", "speed-cache.json")
SPEED_CACHE: dict = {}       # asset_url -> {direct, accel, pick, at}
SPEED_TTL = 7 * 24 * 3600    # 同一资产 URL 的测速结果 7 天内复用（每天 Action 不必重测）
SPEED_HYSTERESIS = 1.2       # 快慢 < 20% 视为持平（测速噪声内），沿用上次选择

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
    pass


# ─────────────────────────────────────────────────────────────
# 输入：ipalinks.txt 解析
# ─────────────────────────────────────────────────────────────
@dataclass
class Entry:
    line_no: int
    raw: str
    owner: str = ""
    repo: str = ""
    asset_keyword: str = ""   # 多 IPA 时的文件名过滤关键词（不是显示名）
    tag_from_link: str = ""   # 链接里的 releases/download/<tag>/ 或 releases/tag/<tag>
    beta: bool = False
    error: str = ""           # 行级错误（无法解析/重复）


def parse_apps(text: str) -> list[Entry]:
    entries: list[Entry] = []
    seen: set[tuple[str, str]] = set()
    for lineno, line in enumerate(text.splitlines(), 1):
        raw = line.strip()
        if not raw or raw.startswith("#"):
            continue
        m = re.search(r"https?://" + re.escape(GITHUB_WEB.replace("https://", "").replace("http://", ""))
                      + r"/([^/\s]+)/([^/\s]+)(\S*)", raw)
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

        # 行尾：不带 # 的 token 一律当「过滤关键词」（有没有 .ipa 后缀都行），
        # 只用于在多个 .ipa 里挑资产，绝不当软件显示名（名字取 IPA 里的 CFBundleDisplayName）。
        # # 后面的只认 beta 标记和「关键字.ipa」，其余当注释。
        head, hash_part = (tail.split("#", 1) + [""])[:2] if "#" in tail else (tail, "")
        for tok in re.split(r"[\s,;]+", head.strip()):
            if not tok:
                continue
            if tok.lower() in BETA_FLAGS:
                beta = True
            elif not keyword:
                keyword = tok[:-4] if tok.lower().endswith(".ipa") else tok
        for tok in re.split(r"[\s,;]+", hash_part.strip()):
            if not tok:
                continue
            if tok.lower() in BETA_FLAGS:
                beta = True
            elif not keyword and tok.lower().endswith(".ipa"):
                keyword = tok[:-4]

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
    """由直连版源对象派生加速版源：名字与直连版一致，只有 identifier 加 .accel 区分。

    加速源里每个 app 的下载链接走直连还是走代理，由测速结果决定（SPEED_CACHE[url]["pick"]）：
      "accel"  → 前缀套 ACCEL_PREFIX
      "direct" → 保持直连
    没有测速结果的（没测过 / 测速失败）沿用旧行为：全部套前缀。
    图标（app iconURL、源 iconURL）保持走加速，不做测速。
    """
    s = copy.deepcopy(source)
    s["identifier"] = f"{SOURCE_ID}.accel"
    for k in ("iconURL", "sourceIcon", "sourceicon"):
        if k in s:
            s[k] = accel_url(s[k])
    for app in s.get("apps") or []:
        if "iconURL" in app:
            app["iconURL"] = accel_url(app["iconURL"])
        # 下载链接按测速结果逐条决定（直连快就保持直连，否则套前缀）；没有测速结果则套前缀。
        if "downloadURL" in app:
            app["downloadURL"] = _accel_or_direct(app["downloadURL"])
        for v in app.get("versions") or []:
            if "downloadURL" in v:
                v["downloadURL"] = _accel_or_direct(v["downloadURL"])
    return s


def _accel_or_direct(url: str) -> str:
    """加速源里单个下载链接：测过硬且直连更快 → 不加前缀；否则加前缀。"""
    return url if (SPEED_CACHE.get(url) or {}).get("pick") == "direct" else accel_url(url)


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
            raise FetchError(f"{url} → {last}")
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


def _get_range(url: str, start: int, end: int, retries: int = 3) -> bytes:
    if end < start:
        return b""
    url = _quote_url(url)
    headers = {"User-Agent": UA, "Range": f"bytes={start}-{end}", "Accept": "*/*"}
    headers.update(_auth_headers(url))
    last = ""
    for attempt in range(retries):
        req = urllib.request.Request(url, headers=headers)
        try:
            with urllib.request.urlopen(req, timeout=60) as r:
                data = r.read()
                if r.status == 200 and len(data) > (end - start + 1):
                    return data[start:end + 1]   # 服务器忽略 Range 时自行截取
                return data
        except urllib.error.HTTPError as e:
            last = f"HTTP {e.code}"
            # 5xx / 429 多为 CDN 瞬时错误，重试
            if (e.code >= 500 or e.code == 429) and attempt < retries - 1:
                time.sleep(1.5 * (attempt + 1))
                continue
            raise FetchError(f"Range {start}-{end} → {last}")
        except Exception as e:
            last = str(e)
            if attempt < retries - 1:
                time.sleep(1.5 * (attempt + 1))
                continue
            raise FetchError(f"Range {start}-{end} → {last}")
    raise FetchError(f"Range {start}-{end} → {last}")


def _get_head(url: str, retries: int = 3) -> dict:
    url = _quote_url(url)
    headers = {"User-Agent": UA, "Accept": "*/*"}
    headers.update(_auth_headers(url))
    last = ""
    for attempt in range(retries):
        req = urllib.request.Request(url, headers=headers, method="HEAD")
        try:
            with urllib.request.urlopen(req, timeout=30) as r:
                return {k.lower(): v for k, v in r.headers.items()}
        except urllib.error.HTTPError as e:
            last = f"HTTP {e.code}"
            if (e.code >= 500 or e.code == 429) and attempt < retries - 1:
                time.sleep(1.5 * (attempt + 1))
                continue
            raise FetchError(f"HEAD → {last}")
        except Exception as e:
            last = str(e)
            if attempt < retries - 1:
                time.sleep(1.5 * (attempt + 1))
                continue
            raise FetchError(f"HEAD → {last}")
    raise FetchError(f"HEAD → {last}")


# ─────────────────────────────────────────────────────────────
# 测速：决定加速源里每个 app 的下载链接走直连还是走代理
# ─────────────────────────────────────────────────────────────
def _speed_bytes(url: str, skip: int, cap: int, maxs: float) -> Optional[float]:
    """用 Range 读一小段，返回字节/秒。超时/出错返回 None。

    读满 cap 字节就停（所以上限只受带宽影响）；读得慢则到 maxs 秒就停，用已读的字节算。
    返回 None 表示这一边不可用（连不上 / 一个字节都没读到）——不能当成「速度 0」，
    否则刚好网络抖动会把这一边误判成永远更差。
    """
    url = _quote_url(url)
    req = urllib.request.Request(url, headers={
        "User-Agent": UA, "Accept": "*/*",
        "Range": f"bytes={skip}-{skip + cap - 1}"})
    t0 = time.time()
    got = 0
    try:
        with urllib.request.urlopen(req, timeout=maxs) as r:
            while got < cap:
                if time.time() - t0 >= maxs:
                    break
                b = r.read(65536)
                if not b:
                    break
                got += len(b)
    except Exception:
        dt = time.time() - t0
        return (got / dt) if got else None
    dt = time.time() - t0
    return (got / dt) if got and dt > 0 else None


def _sample_speed(url: str) -> Optional[float]:
    """同一 URL 采 SPEED_SAMPLES 次取中位数（一次抖动不代表真实速度）。"""
    vals = [v for v in (_speed_bytes(url, SPEED_SKIP, SPEED_BYTES, SPEED_MAX_SECONDS)
                        for _ in range(max(1, SPEED_SAMPLES))) if v]
    if not vals:
        return None
    vals.sort()
    return vals[len(vals) // 2]


def _speed_pick(url: str) -> Optional[dict]:
    """测一个资产链接：直连 vs 加速，返回写进 SPEED_CACHE 的记录。
    两边都测不到 → None；只有一边测到 → 选测到的那边；两边都测到 → 比大小，
    差距小于 SPEED_HYSTERESIS 时沿用上次的选择（噪声内不来回跳）。
    """
    prev = SPEED_CACHE.get(url) or {}
    d = _sample_speed(url)
    a = _sample_speed(accel_url(url)) if ACCEL_PREFIX else None
    if d is None and a is None:
        return None
    if a is None:
        pick = "direct"
    elif d is None:
        pick = "accel"
    elif d >= a * SPEED_HYSTERESIS:
        pick = "direct"
    elif a >= d * SPEED_HYSTERESIS:
        pick = "accel"
    else:
        pick = prev.get("pick") or ("direct" if d >= a else "accel")
    return {"direct": round(d / 1048576, 3) if d else None,
            "accel": round(a / 1048576, 3) if a else None,
            "pick": pick, "at": int(time.time())}


def load_speed_cache() -> None:
    global SPEED_CACHE
    try:
        with open(SPEED_CACHE_FILE, encoding="utf-8") as f:
            d = json.load(f)
        if isinstance(d, dict):
            SPEED_CACHE = {k: v for k, v in d.items() if isinstance(v, dict)}
    except Exception:
        SPEED_CACHE = {}


def speed_check(infos: list) -> None:
    """对本次成功的 app 逐个测速，结果写进 SPEED_CACHE（未过期的直接复用）。

    只对「下载链接」测速（iconURL 不测）：一个 app 一次两小段 800KB 的 Range 读，
    7 个 app 约 12MB 流量、10-50 秒，对 Action（限 20 分钟）没问题；项目多了也只
    按资产 URL 缓存 7 天，没发新版的 app 不会重测。
    """
    now = int(time.time())
    for i in infos:
        if i.status != "ok" or not i.app:
            continue
        u = (i.app.get("versions") or [{}])[0].get("downloadURL") or ""
        if not u:
            continue
        prev = SPEED_CACHE.get(u)
        if isinstance(prev, dict) and prev.get("pick") and now - int(prev.get("at") or 0) < SPEED_TTL:
            continue
        r = _speed_pick(u)
        if r:
            SPEED_CACHE[u] = r
            print(f"  测速 {i.name}: 直连 {r['direct']} MB/s · 加速 {r['accel']} MB/s → {r['pick']}")
        else:
            print(f"  测速 {i.name}: 两边都测不到，加速源里沿用加速链接")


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
        lh = _get_range(self.url, entry["local_off"], entry["local_off"] + 4096)
        if lh[:4] != b"PK\x03\x04":
            raise FetchError("zip 本地文件头无效")
        fn_len = struct.unpack_from("<H", lh, 26)[0]
        extra_len = struct.unpack_from("<H", lh, 28)[0]
        start = entry["local_off"] + 30 + fn_len + extra_len
        raw = _get_range(self.url, start, start + entry["csize"] - 1)
        if entry["method"] == 0:
            out = raw
        elif entry["method"] == 8:
            out = zlib.decompress(raw, -15)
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
    """兜底档：这个名字像不像应用图标。"""
    s = _icon_base_stem(stem).lower()
    if _is_ui_asset(s):
        return False
    if s.startswith("appicon"):
        return True
    if s == "icon":
        return True
    if "icon" in s:
        # 例如 "MyIcon"、"MyIcon-60" —— 但排除 "LogoIcon"/"BannerIcon" 这类（已在 _UI_WORDS 里拦）
        return True
    m = _ICON_SIZE_RE.search(s)
    if m:
        a, b = int(m.group(1)), int(m.group(2))
        if a == b and a >= 40:      # 正方形、且不是 16/24/32 这种小素材
            return True
    return False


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
        "build": str(info.get("CFBundleVersion") or ""),
        "name": str(info.get("CFBundleDisplayName") or info.get("CFBundleName") or ""),
        "min_os": str(info.get("MinimumOSVersion") or ""),
        "permissions": extract_permissions(info),
        "usage_descriptions": {k: str(v) for k, v in info.items()
                               if isinstance(k, str) and k.startswith("NS") and k.endswith("UsageDescription")},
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


def latest_release(owner: str, repo: str, beta: bool) -> tuple[Optional[dict], str]:
    try:
        rels = _jget(f"{GITHUB_API}/repos/{owner}/{repo}/releases?per_page=30")
    except FetchError as e:
        return None, f"读取 Release 失败：{e}"
    if not isinstance(rels, list) or not rels:
        return None, "项目没有 GitHub Release"
    stable = [r for r in rels if not r.get("draft") and not r.get("prerelease")]
    pre = [r for r in rels if not r.get("draft") and r.get("prerelease")]
    if beta:
        if pre:
            return sorted(pre, key=_rel_key, reverse=True)[0], ""
        if stable:
            return sorted(stable, key=_rel_key, reverse=True)[0], "标了 beta，但没有预发布版，已用最新正式版"
        return None, "没有可用的 Release"
    if not stable:
        return None, "没有正式版 Release（想跟预发布版请在该行行尾加 # beta）"
    return sorted(stable, key=_rel_key, reverse=True)[0], ""


def pick_asset(assets: list[dict], keyword: str) -> tuple[Optional[dict], str]:
    ipas = [a for a in assets if str(a.get("name", "")).lower().endswith(".ipa")]
    if not ipas:
        return None, "该 Release 没有 .ipa 资产"
    if keyword:
        base = keyword[:-4] if keyword.lower().endswith(".ipa") else keyword
        matches = [a for a in ipas if base.lower() in a["name"].lower()]
        if len(matches) == 1:
            return matches[0], ""
        if not matches:
            return None, f"没有文件名含「{base}」的 .ipa（现有：{', '.join(a['name'] for a in ipas[:6])}）"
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
    tag: str = ""
    asset: str = ""
    min_os: str = ""
    size: int = 0
    date: str = ""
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


def _repo_desc(owner: str, repo: str) -> str:
    try:
        return str(_jget(f"{GITHUB_API}/repos/{owner}/{repo}").get("description") or "")
    except Exception:
        return ""


def _icon_filename(bundle_id: str) -> str:
    safe = re.sub(r"[^A-Za-z0-9._-]", "_", bundle_id or "app")
    return f"{safe or 'app'}.png"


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


def _meta_for_asset(url: str) -> tuple:
    """返回 (meta, icon_bytes, error)。

    meta-cache 命中且图标文件还在 → 直接复用，不碰 IPA（Range 请求为 0）；
    只有该项目发了新 Release（资产 URL 变了）才会真的去读 IPA。
    """
    ent = META_CACHE.get(url)
    if isinstance(ent, dict) and ent.get("bundle_id") and ent.get("version"):
        icon_name = ent.get("icon") or ""
        icon_bytes = None
        ok = True
        if icon_name:
            try:
                with open(os.path.join(ICON_DIR, icon_name), "rb") as f:
                    icon_bytes = f.read()
            except Exception:
                ok = False   # 图标文件丢了 → 重新解析
        if ok:
            meta = {k: ent.get(k) for k in ("bundle_id", "version", "build", "name", "min_os")}
            meta["permissions"] = ent.get("permissions") or []
            SEEN_URLS.add(url)
            return meta, icon_bytes, ""
    try:
        meta = parse_ipa_metadata(url)
    except Exception as e:
        return None, None, str(e)
    icon_bytes = meta.pop("icon_png", None)
    saved = {k: meta.get(k) for k in ("bundle_id", "version", "build", "name", "min_os")}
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
    note = ""
    if entry.tag_from_link:
        # 链接带 tag（解法一：用户贴的是旧版 IPA 链接）：
        # 先看最新版有没有同名资产；有就取最新，没有才退回指定 tag
        rel_latest, why = latest_release(entry.owner, entry.repo, entry.beta)
        if rel_latest is not None:
            a, aw = pick_asset(rel_latest.get("assets") or [], entry.asset_keyword)
            if a is not None:
                rel = rel_latest
                note = f"链接指定 {entry.tag_from_link}，但已取最新版里的同名 IPA（{a['name']}）"
            else:
                try:
                    rel = _jget(f"{GITHUB_API}/repos/{entry.owner}/{entry.repo}/releases/tags/"
                                + urllib.parse.quote(entry.tag_from_link, safe=""))
                    note = f"最新版里没有匹配资产（{aw}），退回链接指定版本 {entry.tag_from_link}"
                except FetchError as e:
                    inf.reason = f"指定 tag {entry.tag_from_link} 读取失败：{e}"
                    return inf
        else:
            try:
                rel = _jget(f"{GITHUB_API}/repos/{entry.owner}/{entry.repo}/releases/tags/"
                            + urllib.parse.quote(entry.tag_from_link, safe=""))
            except FetchError as e:
                inf.reason = f"{why}；指定 tag 也读取失败：{e}"
                return inf
    else:
        rel, why = latest_release(entry.owner, entry.repo, entry.beta)
        if rel is None:
            inf.reason = why
            return inf
        if "beta" in why:
            note = why

    asset, why = pick_asset(rel.get("assets") or [], entry.asset_keyword)
    if asset is None:
        inf.reason = why
        return inf
    url = asset.get("browser_download_url") or ""
    if not url:
        inf.reason = "资产没有下载链接"
        return inf
    meta, icon_bytes, merr = _meta_for_asset(url)
    if meta is None:
        inf.reason = f"解析 IPA 识别信息失败：{merr}"
        return inf
    if not meta["bundle_id"] or not meta["version"]:
        inf.reason = "IPA 的 Info.plist 缺 bundleIdentifier 或版本号"
        return inf

    # 软件名只取 IPA 里的 CFBundleDisplayName（行尾的词只是过滤关键词，不当名字）
    name = meta["name"] or entry.repo
    desc_repo = _repo_desc(entry.owner, entry.repo)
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
    inf.tag = str(rel.get("tag_name") or "")
    inf.asset = asset.get("name", "")
    inf.min_os, inf.size, inf.date = meta["min_os"], ver_obj["size"], date
    inf.app = app
    inf.icon_bytes, inf.icon_name = icon_bytes, icon_name
    return inf


def semver_key(v: str) -> tuple:
    nums = [int(x) for x in re.findall(r"\d+", v)[:4]]
    return tuple(nums + [0] * (4 - len(nums)))


def build(entries: list[Entry]) -> list[Info]:
    infos = [resolve(e) for e in entries]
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
# 输出
# ─────────────────────────────────────────────────────────────
def render(infos: list[Info]) -> tuple[dict, str]:
    """返回 (直连源对象, APPS.md 文本)。

    源对象单独返回（而不是字符串），加速版由同一个 dict 派生，避免「先序列化再
    反序列化」绕一圈——少一次解析、也少一处可能出错的格式假设。
    """
    apps = [i.app for i in infos if i.status == "ok" and i.app]
    source = {
        "name": SOURCE_NAME,
        "identifier": SOURCE_ID,
        "subtitle": SOURCE_SUBTITLE,
        "description": f"{SOURCE_SUBTITLE}；由 ipalinks.txt 每日自动生成（GitHub Actions）",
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

    now = dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    skipped = [i for i in infos if i.status != "ok"]
    direct_url = f"https://raw.githubusercontent.com/{SOURCE_REPO}/main/{OUT_JSON}"
    accel_url_direct = f"https://raw.githubusercontent.com/{SOURCE_REPO}/main/{OUT_ACCEL}"
    accel_url_proxied = accel_url(accel_url_direct)
    ok_count = sum(1 for i in infos if i.status == "ok")
    L = [f"# {SOURCE_NAME} · 应用索引", "",
         f"生成时间：{now}　｜　收录 **{ok_count}** 个应用，跳过 {len(skipped)} 条", "",
         "直连源（SideStore / AltStore / LCSign 添加）：", "",
         "```", direct_url, "```", "",
         "加速源（下载与图标都走加速前缀，客户端同样直接添加）：", "",
         "```", accel_url_direct, "```", "",
         f"- 加速前缀：`{ACCEL_PREFIX}`（换前缀请改 `ACCEL_PREFIX` 环境变量后重跑 Action）",
         f"- 加速源本身也可以用代理地址添加：`{accel_url_proxied}`",
         "",
         "| 行 | 软件 | Bundle ID | 版本 | 最低 iOS | 大小 | 通道 | 加速源下载 |",
         "|----|------|-----------|------|---------|------|------|-----------|"]
    for i in infos:
        if i.status != "ok":
            continue
        mb = f"{i.size / 1048576:.2f} MB" if i.size else "?"
        u = (i.app or {}).get("downloadURL") or ""
        sp = SPEED_CACHE.get(u) or {}
        if sp.get("pick") == "direct":
            # 直连更快 → 加速源里这个 app 的下载也用直连
            accel_col = (f"直连（{sp['direct']} vs {sp['accel']} MB/s）" if sp.get("direct") and sp.get("accel")
                         else "直连")
        elif sp.get("pick") == "accel":
            accel_col = (f"代理（{sp['direct']} vs {sp['accel']} MB/s）" if sp.get("direct") and sp.get("accel")
                         else "代理")
        else:
            accel_col = "代理（未测速）"
        L.append(f"| {i.line} | **{i.name}** | `{i.bundle_id}` | {i.version} | {i.min_os or '—'} | {mb} | {'beta' if i.beta else '正式'} | {accel_col} |")
    L += ["", "## 本次抓取详情", ""]
    for i in sorted(infos, key=lambda x: x.line):
        if i.status == "ok":
            L.append(f"- ✅ 第 {i.line} 行 **{i.name}** · {i.bundle_id} · {i.version}（tag `{i.tag}` · 资产 `{i.asset}`）")
            if i.note:
                L.append(f"  - {i.note}")
        else:
            L.append(f"- ⚠️ 第 {i.line} 行跳过：{i.reason}")
    L += ["", "## 维护说明", "",
          "- 编辑 `ipalinks.txt`：一行一个 GitHub 链接（Action 会自动按项目名 A→Z 排序并给每条加 `# 项目名` 备注）",
          "- 同一项目多个 IPA：行尾写 `关键字.ipa` 只用于过滤资产（不当软件名，名字取 IPA 里的 CFBundleDisplayName）；只贴某个版本的具体 IPA 链接时，自动取项目最新版里的同名 IPA",
          "- 想跟预发布/测试版：行尾加 `# beta`",
          "- 保存后自动触发 Action；每天北京时间 06:00 也会自动刷新",
          f"- 同时生成直连版 `{OUT_JSON}` 与加速版 `{OUT_ACCEL}`（加速源的图标走 `{ACCEL_PREFIX}`；下载链接按测速结果定：直连快就直连，否则走加速）",
          "- 每个项目只出一张卡片、只收最新版本（方案 A：不转存 IPA，链接直达原项目 Release）", ""]
    return source, "\n".join(L)


def _write_icons(infos: list) -> set:
    os.makedirs(ICON_DIR, exist_ok=True)
    wanted = set()
    for i in infos:
        if not i.icon_bytes or not i.icon_name:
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
        try:
            os.remove(os.path.join(ICON_DIR, name))
        except OSError:
            pass
    return wanted


def _write_speed_cache(infos: list) -> None:
    """把本次用到的资产 URL 的测速结果落盘（过期的旧条目丢掉）。"""
    urls = set()
    for i in infos:
        if i.status == "ok" and i.app:
            for u in [i.app.get("downloadURL")] + [v.get("downloadURL") for v in (i.app.get("versions") or [])]:
                if u:
                    urls.add(u)
    now = int(time.time())
    out = {u: v for u, v in SPEED_CACHE.items()
           if u in urls and isinstance(v, dict) and now - int(v.get("at") or 0) < SPEED_TTL}
    try:
        with open(SPEED_CACHE_FILE, encoding="utf-8") as f:
            old = json.load(f)
    except Exception:
        old = None
    if old != out:
        with open(SPEED_CACHE_FILE, "w", encoding="utf-8") as f:
            json.dump(out, f, ensure_ascii=False, indent=2, sort_keys=True)
            f.write("\n")


def main() -> int:
    _load_cache()
    with open(APPS_FILE, encoding="utf-8") as f:
        raw_text = f.read()
    # 每次运行都把 ipalinks.txt 重排成「# 项目名 / 链接 / 空行」并按项目名 A→Z
    norm_text = normalize_links_text(raw_text)
    if norm_text != raw_text:
        if DRY_RUN:
            print("ipalinks.txt 需要重排（项目名 A→Z + # 项目名 备注）；DRY_RUN 不写盘")
        else:
            with open(APPS_FILE, "w", encoding="utf-8") as f:
                f.write(norm_text)
            print("ipalinks.txt 已重排：按项目名 A→Z，每条链接前加「# 项目名」备注")
    entries = parse_apps(norm_text)
    print(f"ipalinks.txt 解析出 {len(entries)} 条")
    infos = build(entries)
    if SPEED_CHECK:
        load_speed_cache()
        speed_check(infos)
    source, md_text = render(infos)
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
        print("──────── APPS.md ────────")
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
    if SPEED_CHECK:
        _write_speed_cache(infos)
    # 校验生成物可解析
    json.loads(json_text)
    if accel_text:
        json.loads(accel_text)
    print(f"已写出 {OUT_JSON} / {OUT_ACCEL if accel_text else '(无加速版)'} / {OUT_MD} / "
          f"{ICON_DIR}（{len(wanted_icons)} 个图标）/ {META_CACHE_FILE}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
