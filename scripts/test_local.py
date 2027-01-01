#!/usr/bin/env python3
"""本地自测：搭一个假 GitHub API + 假 IPA 文件（Range 服务），把 build_source.py 全流程跑一遍。"""
import json
import os
import plistlib
import subprocess
import sys
import threading
import zipfile
import io
import re
import struct
import zlib
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SCRIPT = os.path.join(ROOT, "scripts", "build_source.py")

# ---------- 造假 IPA ----------
def make_custom_icon_ipa(bundle_id, name, version, icon_base):
    """Reza 那种：Info.plist 写 CFBundleIconFiles=<基名>60x60、
    CFBundleIconName=<基名>，但包里的文件叫 <基名>60x60@2x.png（带 @2x 后缀）"""
    info = {
        "CFBundleIdentifier": bundle_id,
        "CFBundleDisplayName": name,
        "CFBundleName": name,
        "CFBundleShortVersionString": version,
        "CFBundleVersion": version.replace(".", ""),
        "MinimumOSVersion": "15.0",
        "CFBundleIcons": {
            "CFBundlePrimaryIcon": {
                "CFBundleIconFiles": [icon_base + "60x60"],
                "CFBundleIconName": icon_base,
            }
        },
    }
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("Payload/" + name + ".app/Info.plist", plistlib.dumps(info, fmt=plistlib.FMT_XML))
        z.writestr("Payload/" + name + ".app/" + icon_base + "60x60@2x.png",
                   b"\x89PNG\r\n\x1a\n" + os.urandom(150_000))
    return buf.getvalue()


def make_ipa(bundle_id, name, version, min_os="17.0", extra=None, with_ext=False, corrupt=False, with_icon=True):
    info = {
        "CFBundleIdentifier": bundle_id,
        "CFBundleDisplayName": name,
        "CFBundleName": name,
        "CFBundleShortVersionString": version,
        "CFBundleVersion": version.replace(".", ""),
        "MinimumOSVersion": min_os,
        "NSCameraUsageDescription": "需要拍照",
        "NSFaceIDUsageDescription": "用于解锁",
    }
    if extra:
        info.update(extra)
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        # 先放大 filler，模拟真实 IPA 体积（让中央目录不与文件头重叠）
        if not corrupt:
            z.writestr("Payload/" + name + ".app/Info.plist", plistlib.dumps(info, fmt=plistlib.FMT_XML))
            if with_icon:
                z.writestr("Payload/" + name + ".app/AppIcon60x60@2x.png", b"\x89PNG\r\n\x1a\n" + os.urandom(200_000))
            if with_ext:
                z.writestr("Payload/" + name + ".app/PlugIns/Ext.appex/Info.plist", plistlib.dumps({"CFBundleIdentifier": "ext.id"}))
                z.writestr("Payload/" + name + ".app/Watch/W.app/Info.plist", plistlib.dumps({"CFBundleIdentifier": "watch.id"}))
        else:
            z.writestr("not-a-plist.txt", b"broken")
    return buf.getvalue()

# ---------- 假数据 ----------
REPOS = {
    "demo/single": {
        "description": "单 IPA 项目",
        "releases": [
            {"tag_name": "v2.0", "name": "v2.0", "draft": False, "prerelease": False,
             "published_at": "2026-12-01T00:00:00Z", "body": "新版说明",
             "assets": [{"name": "single.ipa", "browser_download_url": None}]},
            {"tag_name": "v1.0", "name": "v1.0", "draft": False, "prerelease": False,
             "published_at": "2026-10-01T00:00:00Z", "body": "旧版",
             "assets": [{"name": "single.ipa", "browser_download_url": None}]},
        ],
    },
    "demo/multi": {
        "description": "多 IPA 项目",
        "releases": [
            {"tag_name": "v3.1", "name": "v3.1", "draft": False, "prerelease": False,
             "published_at": "2026-12-02T00:00:00Z", "body": "",
             "assets": [
                 {"name": "App-官方版.ipa", "browser_download_url": None},
                 {"name": "App-测试版.ipa", "browser_download_url": None},
                 {"name": "readme.txt", "browser_download_url": None},
             ]},
        ],
    },
    "demo/beta": {
        "description": "只有预发布版",
        "releases": [
            {"tag_name": "v1.0-beta.2", "name": "beta", "draft": False, "prerelease": True,
             "published_at": "2026-12-03T00:00:00Z", "body": "测试版",
             "assets": [{"name": "beta.ipa", "browser_download_url": None}]},
            {"tag_name": "v0.9", "name": "0.9", "draft": False, "prerelease": False,
             "published_at": "2026-11-01T00:00:00Z", "body": "",
             "assets": [{"name": "beta.ipa", "browser_download_url": None}]},
        ],
    },
    "demo/multi-nokey": {
        "description": "多 IPA 不写关键字",
        "releases": [
            {"tag_name": "v3.1", "name": "v3.1", "draft": False, "prerelease": False,
             "published_at": "2026-12-02T00:00:00Z", "body": "",
             "assets": [
                 {"name": "App-官方版.ipa", "browser_download_url": None},
                 {"name": "App-测试版.ipa", "browser_download_url": None},
             ]},
        ],
    },
    "demo/beta-stable": {
        "description": "正式版 + 预发布版都有",
        "releases": [
            {"tag_name": "v1.0-beta", "name": "beta", "draft": False, "prerelease": True,
             "published_at": "2026-12-04T00:00:00Z", "body": "预发布",
             "assets": [{"name": "b.ipa", "browser_download_url": None}]},
            {"tag_name": "v0.9", "name": "0.9", "draft": False, "prerelease": False,
             "published_at": "2026-11-01T00:00:00Z", "body": "正式",
             "assets": [{"name": "b.ipa", "browser_download_url": None}]},
        ],
    },
    "demo/noipa": {
        "description": "没有 IPA 的项目",
        "releases": [
            {"tag_name": "v1.0", "name": "v1.0", "draft": False, "prerelease": False,
             "published_at": "2026-12-01T00:00:00Z", "body": "",
             "assets": [{"name": "source.zip", "browser_download_url": None}]},
        ],
    },
    "demo/old-link": {
        "description": "贴的是旧版具体 IPA 链接",
        "releases": [
            {"tag_name": "v5.0", "name": "新", "draft": False, "prerelease": False,
             "published_at": "2026-12-05T00:00:00Z", "body": "最新",
             "assets": [{"name": "OldLink.ipa", "browser_download_url": None}]},
            {"tag_name": "v4.0", "name": "旧", "draft": False, "prerelease": False,
             "published_at": "2026-11-05T00:00:00Z", "body": "旧",
             "assets": [{"name": "OldLink.ipa", "browser_download_url": None}]},
        ],
    },
    "demo/dup-a": {
        "description": "重复 bundle 的低版本",
        "releases": [
            {"tag_name": "v1.0", "name": "v1.0", "draft": False, "prerelease": False,
             "published_at": "2026-12-01T00:00:00Z", "body": "",
             "assets": [{"name": "dup.ipa", "browser_download_url": None}]},
        ],
    },
    "demo/dup-b": {
        "description": "重复 bundle 的高版本",
        "releases": [
            {"tag_name": "v2.0", "name": "v2.0", "draft": False, "prerelease": False,
             "published_at": "2026-12-02T00:00:00Z", "body": "",
             "assets": [{"name": "dup.ipa", "browser_download_url": None}]},
        ],
    },
    "demo/reza-like": {
        "description": "图标文件带自定义名字前缀 + @2x 后缀（Reza 那种）",
        "releases": [
            {"tag_name": "v1.0", "name": "v1.0", "draft": False, "prerelease": False,
             "published_at": "2026-12-04T00:00:00Z", "body": "",
             "assets": [{"name": "reza.ipa", "browser_download_url": None}]},
        ],
    },
    "demo/ytkace": {
        "description": "两个 IPA 名字前缀相同（YTKACE_… YouTube_21.51.1 / YouTube_iOS16_21.33.6）",
        "releases": [
            {"tag_name": "v1.3.1", "name": "v1.3.1", "draft": False, "prerelease": False,
             "published_at": "2026-12-04T00:00:00Z", "body": "",
             "assets": [
                 {"name": "YTKACE_1.3.1_YouTube_21.51.1.ipa", "browser_download_url": None},
                 {"name": "YTKACE_1.3.1_YouTube_iOS16_21.33.6.ipa", "browser_download_url": None},
                 {"name": "com.itzzace.ytkace_1.3.1_roothide.deb", "browser_download_url": None},
             ]},
        ],
    },
    "demo/tag-fallback": {
        "description": "最新版没有同名资产，要退回指定 tag",
        "releases": [
            {"tag_name": "v2.0", "name": "v2.0", "draft": False, "prerelease": False,
             "published_at": "2026-12-03T00:00:00Z", "body": "",
             "assets": [{"name": "Renamed.ipa", "browser_download_url": None}]},
            {"tag_name": "v1.0", "name": "v1.0", "draft": False, "prerelease": False,
             "published_at": "2026-11-01T00:00:00Z", "body": "",
             "assets": [{"name": "OldName.ipa", "browser_download_url": None}]},
        ],
    },
    "demo/diff-ok": {
        "description": "大体积 IPA，验证 Range/MK",
        "releases": [
            {"tag_name": "v1.0", "name": "v1.0", "draft": False, "prerelease": False,
             "published_at": "2026-12-06T00:00:00Z", "body": "",
             "assets": [{"name": "diff-ok.ipa", "browser_download_url": None}]},
        ],
    },
    "demo/ipa-fallback": {
        "description": "最新版只发了 Android 包，旧版才有 .ipa（dsh-Go 那种）",
        "releases": [
            {"tag_name": "v3.0", "name": "v3.0", "draft": False, "prerelease": False,
             "published_at": "2026-12-10T00:00:00Z", "body": "最新版只有 apk",
             "assets": [{"name": "app-3.0-arm64.apk", "browser_download_url": None}]},
            {"tag_name": "v2.5", "name": "v2.5", "draft": False, "prerelease": False,
             "published_at": "2026-12-08T00:00:00Z", "body": "还是只有 apk",
             "assets": [{"name": "app-2.5-arm64.apk", "browser_download_url": None}]},
            {"tag_name": "v2.0", "name": "v2.0", "draft": False, "prerelease": False,
             "published_at": "2026-12-01T00:00:00Z", "body": "最后一个有 ipa 的版本",
             "assets": [{"name": "app-2.0-ios-unsigned.ipa", "browser_download_url": None}]},
        ],
    },
    "demo/repo-icon": {
        "description": "IPA 内无散图图标（编译进 Assets.car），图标在仓库 build/appicon.png",
        "default_branch": "main",
        "releases": [
            {"tag_name": "v1.0", "name": "v1.0", "draft": False, "prerelease": False,
             "published_at": "2026-12-20T00:00:00Z", "body": "",
             "assets": [{"name": "app.ipa", "browser_download_url": None}]},
        ],
    },
    "demo/kw-nofallback": {
        "description": "最新版有 .ipa 但关键字不匹配 → 应报错，不能往回翻到旧版",
        "releases": [
            {"tag_name": "v2.0", "name": "v2.0", "draft": False, "prerelease": False,
             "published_at": "2026-12-10T00:00:00Z", "body": "",
             "assets": [{"name": "NewName.ipa", "browser_download_url": None}]},
            {"tag_name": "v1.0", "name": "v1.0", "draft": False, "prerelease": False,
             "published_at": "2026-12-01T00:00:00Z", "body": "",
             "assets": [{"name": "OldName.ipa", "browser_download_url": None}]},
        ],
    },
}

# 真 IPA 字节 & 大小
IPA_DATA = {
    ("demo/single", "v2.0", "single.ipa"): make_ipa("com.demo.single", "Single应用", "2.0.0"),
    ("demo/repo-icon", "v1.0", "app.ipa"): make_ipa("com.demo.repoicon", "仓库图标应用", "1.0", with_icon=False),
    ("demo/single", "v1.0", "single.ipa"): make_ipa("com.demo.single", "Single应用", "1.0.0"),
    ("demo/multi", "v3.1", "App-官方版.ipa"): make_ipa("com.demo.multi.official", "多包-官方", "3.1.0", extra={"NSPhotoLibraryUsageDescription": "选照片"}),
    ("demo/multi", "v3.1", "App-测试版.ipa"): make_ipa("com.demo.multi.beta", "多包-测试", "3.1.0"),
    ("demo/multi-nokey", "v3.1", "App-官方版.ipa"): make_ipa("com.demo.mnk.o", "多包-无关键字官方", "3.1.0"),
    ("demo/multi-nokey", "v3.1", "App-测试版.ipa"): make_ipa("com.demo.mnk.b", "多包-无关键字测试", "3.1.0"),
    ("demo/beta-stable", "v1.0-beta", "b.ipa"): make_ipa("com.demo.bs", "BS", "1.0-beta"),
    ("demo/beta-stable", "v0.9", "b.ipa"): make_ipa("com.demo.bs", "BS", "0.9.0"),
    ("demo/beta", "v1.0-beta.2", "beta.ipa"): make_ipa("com.demo.beta", "Beta应用", "1.0-beta.2"),
    ("demo/beta", "v0.9", "beta.ipa"): make_ipa("com.demo.beta", "Beta应用", "0.9.0"),
    ("demo/old-link", "v5.0", "OldLink.ipa"): make_ipa("com.demo.oldlink", "OldLink", "5.0.0"),
    ("demo/old-link", "v4.0", "OldLink.ipa"): make_ipa("com.demo.oldlink", "OldLink", "4.0.0"),
    ("demo/diff-ok", "v1.0", "diff-ok.ipa"): make_ipa("com.demo.diff", "丁凤", "1.0.0"),
    ("demo/ipa-fallback", "v2.0", "app-2.0-ios-unsigned.ipa"): make_ipa("com.demo.ipafallback", "回退应用", "2.0.0"),
    ("demo/kw-nofallback", "v2.0", "NewName.ipa"): make_ipa("com.demo.kwnf", "KW新", "2.0.0"),
    ("demo/kw-nofallback", "v1.0", "OldName.ipa"): make_ipa("com.demo.kwnf", "KW旧", "1.0.0"),
    ("demo/dup-a", "v1.0", "dup.ipa"): make_ipa("com.demo.dup", "重复A", "1.0.0"),
    ("demo/dup-b", "v2.0", "dup.ipa"): make_ipa("com.demo.dup", "重复B", "2.0.0"),
    ("demo/reza-like", "v1.0", "reza.ipa"): make_custom_icon_ipa(
        "com.demo.reza", "Reza", "1.0.0", "RGCatFluffyMint"),
    ("demo/tag-fallback", "v2.0", "Renamed.ipa"): make_ipa("com.demo.fallback", "Fallback新", "2.0.0"),
    ("demo/tag-fallback", "v1.0", "OldName.ipa"): make_ipa("com.demo.fallback", "Fallback旧", "1.0.0"),
    ("demo/ytkace", "v1.3.1", "YTKACE_1.3.1_YouTube_21.51.1.ipa"): make_ipa("com.demo.ytk", "YTKACE", "1.3.1"),
    ("demo/ytkace", "v1.3.1", "YTKACE_1.3.1_YouTube_iOS16_21.33.6.ipa"): make_ipa("com.demo.ytk16", "YTKACE16", "1.3.1"),
}
# 加一个大 IPA（5MB）验证 range
BIG_IPA = make_ipa("com.demo.diff", "丁凤", "1.0.0", extra={"NSLocationWhenInUseUsageDescription": "定位"}, with_icon=False)
# 把它补进映射（覆盖小的）
IPA_DATA[("demo/diff-ok", "v1.0", "diff-ok.ipa")] = BIG_IPA

# demo/beta 的正式通道 0.9 是正式版，prerelease=True 的 beta.2 才是 beta；正式链接 v1.0 必须有正式 1.0 版本才有意义：
# 这里故意只给 prerelease 1.0-beta.2 + 正式 0.9 -> 普通模式会取 0.9；beta 模式取 1.0-beta.2

def make_blob_encoder(payload: bytes, ctype: str):
    return payload

# 路由所需：资产 URL
BLOB_INDEX = {}  # path -> (payload, repo_key)
for (repo, tag, name), data in IPA_DATA.items():
    key = f"{repo}/{tag}/{name}"
    BLOB_INDEX[key] = (data, repo)


def make_png(size=256):
    """造一张合法正方形 PNG（供仓库图标兜底测试）。"""
    def chunk(t, d):
        return struct.pack(">I", len(d)) + t + d + struct.pack(">I", zlib.crc32(t + d) & 0xffffffff)
    ihdr = struct.pack(">IIBBBBB", size, size, 8, 6, 0, 0, 0)
    raw = b"\x00" * (1 + size * 4) * size
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", ihdr)
            + chunk(b"IDAT", zlib.compress(raw))
            + chunk(b"tEXt", b"pad\x00" + os.urandom(5000))
            + chunk(b"IEND", b""))


REPO_ICONS = {"demo/repo-icon/main/build/appicon.png": make_png()}


# ---------- HTTP Handler ----------
class Handler(BaseHTTPRequestHandler):
    file_hits = 0

    def log_message(self, *a):
        pass

    def _json(self, obj, code=200):
        body = json.dumps(obj).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        p = urlparse(self.path).path
        # 1) releases list
        m = re.match(r"^/repos/([^/]+)/([^/]+)/releases$", p)
        if m:
            repo = f"{m.group(1)}/{m.group(2)}"
            # 对抗夹具：500 响应体里故意带 "HTTP 404" 字样，验证不会误判为失效
            if repo == "demo/fake500":
                return self._json({"message": "HTTP 404 Not Found (fake)"}, 500)
            repo_data = REPOS.get(repo)
            if not repo_data:
                return self._json({"message": "Not Found"}, 404)
            out = []
            for r in repo_data["releases"]:
                assets = []
                for a in r["assets"]:
                    assets.append({"name": a["name"], "size": len(BLOB_INDEX.get(f"{repo}/{r['tag_name']}/{a['name']}", (b"",None))[0]),
                                   "browser_download_url": f"http://{self.headers['Host']}/files/{repo}/{r['tag_name']}/{a['name']}"})
                out.append(dict(r, assets=assets))
            return self._json(out)
        # 2) specific tag
        m = re.match(r"^/repos/([^/]+)/([^/]+)/releases/tags/([^/]+)$", p)
        if m:
            repo = f"{m.group(1)}/{m.group(2)}"; tag = m.group(3)
            for r in REPOS.get(repo, {}).get("releases", []):
                if r["tag_name"] == tag:
                    assets = []
                    for a in r["assets"]:
                        assets.append({"name": a["name"], "size": len(BLOB_INDEX.get(f"{repo}/{tag}/{a['name']}", (b"",None))[0]),
                                       "browser_download_url": f"http://{self.headers['Host']}/files/{repo}/{tag}/{a['name']}"})
                    return self._json(dict(r, assets=assets))
            return self._json({"message": "Not Found"}, 404)
        # 3) repo meta
        m = re.match(r"^/repos/([^/]+)/([^/]+)$", p)
        if m:
            repo = f"{m.group(1)}/{m.group(2)}"
            if repo in REPOS:
                return self._json({"description": REPOS[repo]["description"],
                                   "default_branch": REPOS[repo].get("default_branch", "main")})
            return self._json({"message": "Not Found"}, 404)
        # 4) files: HEAD range + GET
        m = re.match(r"^/files/(.+?)/([^/]+)/([^/]+)$", p)
        if m:
            key_path = m.group(1) + "/" + m.group(2) + "/" + urllib_unquote(m.group(3))
            key_path = m.group(1) + "/" + m.group(2) + "/" + m.group(3)
            if key_path not in BLOB_INDEX:
                # try unquote
                from urllib.parse import unquote
                key_path = m.group(1) + "/" + m.group(2) + "/" + unquote(m.group(3))
            if key_path not in BLOB_INDEX:
                return self._json({"message": "Not Found"}, 404)
            Handler.file_hits += 1
            data, _ = BLOB_INDEX[key_path]
            return self._serve_range(data)
        # 5) 仓库文件树（IPA 无散图图标时的兜底）
        m = re.match(r"^/repos/([^/]+)/([^/]+)/git/trees/([^/]+)$", p)
        if m:
            repo = f"{m.group(1)}/{m.group(2)}"
            tree = [{"type": "blob", "path": k.split("/", 2)[2], "size": len(v)}
                    for k, v in REPO_ICONS.items() if k.startswith(repo + "/")]
            return self._json({"tree": tree})
        # 6) raw 图标兜底
        m = re.match(r"^/([^/]+)/([^/]+)/([^/]+)/(.+)$", p)
        if m:
            key = f"{m.group(1)}/{m.group(2)}/{m.group(4)}"
            if key in REPO_ICONS:
                return self._serve_range(REPO_ICONS[key])
        return self._json({"message": "Not Found"}, 404)

    def do_HEAD(self):
        p = urlparse(self.path).path
        m = re.match(r"^/files/(.+)$", p)
        if m:
            from urllib.parse import unquote
            key = unquote(m.group(1))
            if key not in BLOB_INDEX:
                self.send_response(404); self.end_headers(); return
            Handler.file_hits += 1
            data, _ = BLOB_INDEX[key]
            self.send_response(200)
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Accept-Ranges", "bytes")
            self.end_headers()
            return
        self.send_response(404); self.end_headers()

    def _serve_range(self, data: bytes):
        rng = self.headers.get("Range")
        if rng:
            m = re.match(r"bytes=(\d+)-(\d*)", rng)
            if m:
                start = int(m.group(1)); end = int(m.group(2)) if m.group(2) else len(data) - 1
                end = min(end, len(data) - 1)
                chunk = data[start:end + 1]
                self.send_response(206)
                self.send_header("Content-Range", f"bytes {start}-{end}/{len(data)}")
                self.send_header("Content-Length", str(len(chunk)))
                self.send_header("Accept-Ranges", "bytes")
                self.end_headers()
                self.wfile.write(chunk)
                return
        self.send_response(200)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Accept-Ranges", "bytes")
        self.end_headers()
        self.wfile.write(data)


def urllib_unquote(s):
    from urllib.parse import unquote
    return unquote(s)


def main():
    srv = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    port = srv.server_address[1]
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{port}"

    # 写成 ipalinks.txt
    apps_txt = f"""
# 单 IPA：直接写仓库
{base}/demo/single

# 多 IPA：行尾「关键字.ipa」
{base}/demo/multi  App-官方版.ipa

# 多 IPA + 排除项：含 YouTube 但不含 iOS16 → 只取 YTKACE_1.3.1_YouTube_21.51.1.ipa
{base}/demo/ytkace  YouTube -iOS16

# 只有预发布版 + 行尾 beta
{base}/demo/beta  # beta

# 没有 IPA 的项目
{base}/demo/noipa

# 贴旧版具体 IPA 链接 → 应取最新 v5.0
{base}/demo/old-link/releases/download/v4.0/OldLink.ipa

# 重复项目应跳过
{base}/demo/single

# 也能用简写
demo/diff-ok  diff-ok.ipa

# 多 IPA 不写关键字 → 应跳过并提示（另建 demo/multi-nokey 避免与上面的 demo/multi 重复）
{base}/demo/multi-nokey

# 普通行遇到预发布 → 应取最新正式版 0.9（demo/beta-stable 只有 0.9 正式版 + 1.0-beta 预发布）
{base}/demo/beta-stable

# 指定旧 tag 的 IPA 链接，但新版没同名资产 → 退回指定 tag v1.0
{base}/demo/tag-fallback/releases/download/v1.0/OldName.ipa

# 两个项目同 bundle → 只留高版本 2.0.0
{base}/demo/dup-a
{base}/demo/dup-b

# 图标文件带自定义前缀 + @2x 后缀
{base}/demo/reza-like

# 最新版只有 apk（没有 .ipa）→ 回退到最近一个带 .ipa 的 v2.0（dsh-Go 那种）
{base}/demo/ipa-fallback

# 最新版有 .ipa 但关键字不匹配 → 就地报错，不回退到旧版
{base}/demo/kw-nofallback  OldName.ipa
"""
    with open("/tmp/test_ipalinks.txt", "w", encoding="utf-8") as f:
        f.write(apps_txt)

    env = dict(os.environ, GITHUB_API_BASE=base, GITHUB_WEB_BASE=base,
               GITHUB_RAW_BASE=base, DRY_RUN="1", APPS_FILE="/tmp/test_ipalinks.txt",
               INBOX_FILE="/tmp/test_inbox.txt")
    env.pop("GH_TOKEN", None); env.pop("GITHUB_TOKEN", None)
    r = subprocess.run([sys.executable, SCRIPT], env=env, capture_output=True, text=True)
    print("EXIT", r.returncode)
    print(r.stdout)
    if r.stderr:
        print("STDERR", r.stderr[-2000:])

    # ---- 自动断言（不用肉眼看输出） ----
    import json, re as _re
    m = _re.search(r"──────── source\.json ────────\n(.*?)\n──────── Report\.md", r.stdout, _re.S)
    assert m, "没找到 source.json 输出段"
    src = json.loads(m.group(1))
    # Report.md 是运行结果报告：有问题的条目（跳过/报错）要写在最上面，其次是本次变化，最后才是成功清单
    _md = _re.search(r"──────── Report\.md ────────\n(.*?)\n──────── source-accel\.json", r.stdout, _re.S)
    assert _md, "没找到 Report.md 输出段"
    _md = _md.group(1)
    assert "## ⚠️ 未进源" in _md, _md[:500]
    _bad_pos = _md.index("## ⚠️ 未进源")
    _ok_pos = _md.index("## 收录清单")
    assert _bad_pos < _ok_pos, "错误/跳过条目应该排在成功清单前面"
    # 每条跳过原因都有落文案
    for _why in ("该 Release 没有 .ipa 资产", "有 2 个 .ipa", "bundleIdentifier 重复"):
        assert _why in _md, (_why, _md[:800])
    # 首行是「运行报告」标题 + 一行统计
    assert _md.lstrip().startswith("# 放纸源 · 运行报告"), _md[:120]
    assert "收录 **11**" in _md and "跳过 **4**" in _md, _md[:300]
    # 时间独占一行，换行后再写统计；收录清单恢复带分隔线的标准 Markdown 表格
    _lines = _md.splitlines()
    assert _lines[2].startswith("**") and "北京时间" in _lines[2], _lines[:5]
    assert _lines[4].startswith("收录 **11**") and "跳过 **4**" in _lines[4], _lines[:6]
    assert "| 软件 | Bundle ID | 版本 | 最低 iOS | 大小 | 通道 | 资产 |" in _md, _md[:900]
    assert "|------|-----------|------|---------|------|------|------|" in _md, _md[:900]
    assert "Report.html" not in _md, _md[:900]
    assert "[直连源](" not in _md and "[加速源](" not in _md, _md[-400:]
    # 产物署名随构建自动写入源与报告，防止衍生仓库抹掉出处
    assert "phyasiko/ipa-source" in src["description"] and "CC BY-NC-SA 4.0" in src["description"]
    assert "phyasiko/ipa-source" in _md and "署名-非商业性使用-相同方式共享 4.0" in _md, _md[-400:]
    # 最新版无 .ipa → 回退到旧版，且 Report.md 写明回退到哪个版本（新增那一轮出现一次）
    assert "最新版 v3.0 没有 .ipa，已回退到 v2.0" in _md, _md[:1500]
    apps = {a["bundleIdentifier"]: a for a in src["apps"]}
    expect = {
        "com.demo.single": "2.0.0",
        "com.demo.multi.official": "3.1.0",
        "com.demo.beta": "1.0-beta.2",
        "com.demo.oldlink": "5.0.0",
        "com.demo.diff": "1.0.0",
        "com.demo.bs": "0.9.0",
        "com.demo.fallback": "1.0.0",
        "com.demo.dup": "2.0.0",
        "com.demo.reza": "1.0.0",
        "com.demo.ytk": "1.3.1",
        "com.demo.ipafallback": "2.0.0",
    }
    assert set(apps) == set(expect), f"app 集合不符: {sorted(apps)}"
    for bid, ver in expect.items():
        assert apps[bid]["versions"][0]["version"] == ver, (bid, apps[bid]["versions"][0]["version"], ver)
    assert apps["com.demo.beta"]["beta"] is True and apps["com.demo.beta"]["versions"][0]["version"] == "1.0-beta.2"
    assert apps["com.demo.single"]["beta"] is False
    assert apps["com.demo.single"]["versions"][0]["minOSVersion"] == "17.0"
    assert "camera" in [p["type"] for p in apps["com.demo.single"]["permissions"]]
    assert "photos" in [p["type"] for p in apps["com.demo.multi.official"]["permissions"]]
    # 源图标：仓库根目录有 icon.png → 自动用 raw 链接；
    # LCSign 读 sourceIcon / sourceicon（JSON 键区分大小写，两个都写）
    assert "/main/icon.png?v=" in src["iconURL"], src["iconURL"]
    assert src["iconURL"].startswith("https://raw.githubusercontent.com/")
    assert src["sourceIcon"] == src["iconURL"], "LCSign 源图标字段 sourceIcon 必须与 iconURL 一致"
    assert src["sourceicon"] == src["iconURL"], "LCSign 有的源写全小写 sourceicon，也必须与 iconURL 一致"
    # 软件名只认 IPA 里的 CFBundleDisplayName（行尾的关键词不当名字）
    assert apps["com.demo.multi.official"]["name"] == "多包-官方", apps["com.demo.multi.official"]["name"]
    # 排除关键字：YouTube -iOS16 → 只取 ...YouTube_21.51.1.ipa（不是 iOS16 那个）
    assert apps["com.demo.ytk"]["name"] == "YTKACE", apps["com.demo.ytk"]["name"]
    assert "YouTube_21.51.1.ipa" in apps["com.demo.ytk"]["versions"][0]["downloadURL"], \
        apps["com.demo.ytk"]["versions"][0]["downloadURL"]
    assert "com.demo.ytk16" not in apps, "排除项失败：iOS16 那个也被收进来了"
    assert apps["com.demo.diff"]["name"] == "丁凤", apps["com.demo.diff"]["name"]
    assert apps["com.demo.single"]["name"] == "Single应用"
    # app 图标：包里拿到的 PNG 写进 icons/<bundleId>.png，URL 带内容哈希
    import hashlib as _hl, zipfile as _zf
    _z = _zf.ZipFile(io.BytesIO(IPA_DATA[("demo/single", "v2.0", "single.ipa")]))
    _png = _z.read("Payload/Single应用.app/AppIcon60x60@2x.png")
    _exp = "https://raw.githubusercontent.com/phyasiko/ipa-source/main/icons/com.demo.single.png?v=" + _hl.sha256(_png).hexdigest()[:8]
    assert apps["com.demo.single"]["iconURL"] == _exp, apps["com.demo.single"]["iconURL"]
    # 没有 AppIcon PNG 的（模拟只有 Assets.car）→ 回退作者头像
    assert apps["com.demo.diff"]["iconURL"] == "https://github.com/demo.png?size=256", apps["com.demo.diff"]["iconURL"]
    # 图标文件是自定义前缀 + @2x 后缀（Reza 那种）→ 必须命中包内 PNG，不能回退头像
    _z2 = _zf.ZipFile(io.BytesIO(IPA_DATA[("demo/reza-like", "v1.0", "reza.ipa")]))
    _png2 = _z2.read("Payload/Reza.app/RGCatFluffyMint60x60@2x.png")
    _exp2 = "https://raw.githubusercontent.com/phyasiko/ipa-source/main/icons/com.demo.reza.png?v=" + _hl.sha256(_png2).hexdigest()[:8]
    assert apps["com.demo.reza"]["iconURL"] == _exp2, apps["com.demo.reza"]["iconURL"]
    # 跳过的 3 条都写了原因（重复链接在重排 ipalinks.txt 时就被去掉了，不会进解析）
    for reason in ("该 Release 没有 .ipa 资产",
                   "有 2 个 .ipa", "bundleIdentifier 重复"):
        assert reason in r.stdout, reason
    # ---------- 加速版 source-accel.json ----------
    _ma = _re.search(r"──────── source-accel\.json ────────\n(.*)\Z", r.stdout, _re.S)
    assert _ma, "没找到 source-accel.json 输出段"
    asrc = json.loads(_ma.group(1))
    ACCEL = "https://gh-proxy.com/"
    assert asrc["identifier"] == src["identifier"] + ".accel"
    assert asrc["name"] == src["name"], "加速版名字应与直连版一致"
    assert asrc["subtitle"] == src["subtitle"], "加速版副标题应与直连版一致"
    assert asrc["iconURL"] == ACCEL + src["iconURL"], asrc["iconURL"]
    assert asrc["sourceIcon"] == asrc["iconURL"] and asrc["sourceicon"] == asrc["iconURL"]
    aapps = {a["bundleIdentifier"]: a for a in asrc["apps"]}
    assert set(aapps) == set(apps), "加速版 app 集合应与直连版一致"
    for bid, a in aapps.items():
        base_icon = apps[bid]["iconURL"]
        # 作者头像（github.com/x.png?size=）代理会 404，保持直连；其余图标走加速
        if base_icon.startswith("https://github.com/") and ".png?size=" in base_icon:
            assert a["iconURL"] == base_icon, (bid, a["iconURL"])
        else:
            assert a["iconURL"] == ACCEL + base_icon, (bid, a["iconURL"])
        if "downloadURL" in apps[bid]:
            assert a["downloadURL"] == ACCEL + apps[bid]["downloadURL"], (bid, a["downloadURL"])
        assert len(a["versions"]) == len(apps[bid]["versions"])
        for av, bv in zip(a["versions"], apps[bid]["versions"]):
            assert av["downloadURL"] == ACCEL + bv["downloadURL"], (bid, av["downloadURL"])
    # 除下载/图标/名称/identifier 外，其它字段原样保留（版本、说明、权限等）
    assert asrc["apps"][0]["versions"][0]["version"] == src["apps"][0]["versions"][0]["version"]

    # 认证头只应对 api.github.com 发送（资产链接会 302 到对象存储，带 Authorization 会 401）
    import importlib.util
    spec = importlib.util.spec_from_file_location("bs", SCRIPT)
    bs = importlib.util.module_from_spec(spec); sys.modules["bs"] = bs; spec.loader.exec_module(bs)
    bs.TOKEN = "test-token"
    assert bs._auth_headers("https://api.github.com/repos/a/b") == {"Authorization": "Bearer test-token"}
    assert bs._auth_headers("https://github.com/a/b/releases/download/v1/x.ipa") == {}
    assert bs._auth_headers("https://objects.githubusercontent.com/x") == {}
    bs.TOKEN = ""
    assert bs._auth_headers("https://api.github.com/repos/a/b") == {}
    # 加速前缀：只套 GitHub 下载 / raw，头像与外部链接不动，已加速的不重复套
    assert bs.ACCEL_PREFIX == "https://gh-proxy.com/"
    _rel = "https://github.com/a/b/releases/download/v1/x.ipa"
    _raw = "https://raw.githubusercontent.com/a/b/main/icon.png?v=1"
    assert bs.accel_url(_rel) == "https://gh-proxy.com/" + _rel
    assert bs.accel_url(_raw) == "https://gh-proxy.com/" + _raw
    assert bs.accel_url("https://github.com/demo.png?size=256") == "https://github.com/demo.png?size=256"
    assert bs.accel_url("https://example.com/icon.png") == "https://example.com/icon.png"
    assert bs.accel_url(bs.accel_url(_rel)) == bs.accel_url(_rel)

    # ---------- 通用图标命名规则（不针对某个 App） ----------
    from bs import _icon_stem, _looks_like_app_icon
    _icon_score = bs.RemoteZip._icon_score
    # 常见应用图标命名 → 都算
    for nm in ("AppIcon60x60@2x.png", "AppIcon-60@3x.png", "AppIcon.png",
               "Icon.png", "Icon-60@2x.png", "AppIcon76x76@2x~ipad.png",
               "AppIcon1024x1024.png", "RGCatFluffyMint60x60@2x.png",
               "MyAppIcon.png", "appicon120.png"):
        assert _looks_like_app_icon(_icon_stem(nm)), nm
    # 界面素材 / 小图标 → 不算
    for nm in ("ic_bubble_dot@2x.png", "TabIconActive@2x.png", "ArrowIcon@2x.png",
               "banner_icon.png", "toolbar_icon@2x.png", "SettingIcon.png",
               "btn_icon.png", "ic_launcher.png", "MediaMute@2x.png",
               "TooltipArrow@2x.png", "device_iphone.png"):
        assert not _looks_like_app_icon(_icon_stem(nm)), nm
    # 归一化：@2x / ~ipad / 扩展名都去掉
    assert _icon_stem("RGCatFluffyMint60x60@2x.png") == "rgcatfluffymint60x60"
    assert _icon_stem("AppIcon76x76@2x~ipad.png") == "appicon76x76"
    assert _icon_stem("AppIcon.png") == "appicon"
    # 打分：尺寸 × 缩放；iPad 专用变体降权，iPhone 主图标优先
    assert _icon_score("AppIcon60x60@2x.png") > _icon_score("AppIcon60x60@1x.png")
    assert _icon_score("AppIcon1024x1024.png") > _icon_score("AppIcon60x60@2x.png")
    assert _icon_score("AppIcon60x60@2x.png") > _icon_score("AppIcon76x76@2x~ipad.png")

    # ---------- 第二阶段：真实落盘（非 DRY_RUN），验证 icons/ + meta-cache.json + 缓存命中 ----------
    import shutil
    outdir = "/tmp/ipa_test_out"
    shutil.rmtree(outdir, ignore_errors=True)
    os.makedirs(outdir)
    env2 = dict(env)
    env2.pop("DRY_RUN", None)
    env2.update(SOURCE_FILE=os.path.join(outdir, "source.json"),
                ACCEL_FILE=os.path.join(outdir, "source-accel.json"),
                INDEX_FILE=os.path.join(outdir, "Report.md"),
                ICON_DIR=os.path.join(outdir, "icons"),
                META_CACHE=os.path.join(outdir, "meta-cache.json"))
    Handler.file_hits = 0
    r2 = subprocess.run([sys.executable, SCRIPT], env=env2, capture_output=True, text=True)
    assert r2.returncode == 0, r2.stderr[-1500:]
    src2 = json.load(open(os.path.join(outdir, "source.json"), encoding="utf-8"))
    assert src2["apps"] == src["apps"], "两次生成 apps 不一致"
    accel2_path = os.path.join(outdir, "source-accel.json")
    assert os.path.exists(accel2_path), "没写出 source-accel.json"
    accel2 = json.load(open(accel2_path, encoding="utf-8"))
    assert accel2 == asrc, "落盘的加速版与 DRY_RUN 输出不一致"
    icons = sorted(os.listdir(os.path.join(outdir, "icons")))
    assert "com.demo.single.png" in icons, icons
    assert len(icons) == 10, icons                  # 11 个 app，其中 diff 没 PNG 图标
    for bid in ("com.demo.multi.official", "com.demo.beta", "com.demo.oldlink"):
        assert f"{bid}.png" in icons, (bid, icons)
    assert not os.path.exists(os.path.join(outdir, "Report.html")), "不应再生成 Report.html"
    assert os.path.exists(os.path.join(outdir, "meta-cache.json"))
    cache = json.load(open(os.path.join(outdir, "meta-cache.json"), encoding="utf-8"))
    assert cache.get("assets") and cache.get("icons"), "缓存结构不对"
    assert Handler.file_hits > 0, "第一次真实跑应该访问过 IPA 文件"

    # 第三次：同一份缓存再跑一遍 → 不应再对 /files/ 发任何请求（不碰 IPA）
    Handler.file_hits = 0
    r3 = subprocess.run([sys.executable, SCRIPT], env=env2, capture_output=True, text=True)
    assert r3.returncode == 0, r3.stderr[-1500:]
    assert Handler.file_hits == 0, f"缓存没生效，仍然访问了 IPA 文件 {Handler.file_hits} 次"
    src3 = json.load(open(os.path.join(outdir, "source.json"), encoding="utf-8"))
    assert src3["apps"] == src["apps"], "缓存复用后 apps 变了"

    # ---------- ipalinks.txt 自动重排：按项目名 A→Z + 每条「# 项目名」备注 ----------
    norm = open("/tmp/test_ipalinks.txt", encoding="utf-8").read()
    pairs = re.findall(r"^# ([A-Za-z0-9][\w.-]*)\n(\S+)", norm, re.M)
    names = [a for a, _ in pairs]
    assert names == ["beta", "beta-stable", "diff-ok", "dup-a", "dup-b", "ipa-fallback",
                     "kw-nofallback", "multi", "multi-nokey", "noipa", "old-link",
                     "reza-like", "single", "tag-fallback", "ytkace"], names
    # 每个备注行下面紧跟的就是那条链接（不是空行也不是别的）
    for n, url in pairs:
        assert url.startswith(("http://", "https://")) or "/" in url, (n, url)
    # 同一项目写两遍 → 重排时就去掉，只剩一份
    assert norm.count("demo/single") == 1, "重复链接没有去重"
    # 百分号编码的中文 repo 名：注释显示解码后的名字（不是 %E4... 乱码），重排仍幂等
    _cn = bs.normalize_links_text(
        "https://github.com/owner/%E4%B8%AD%E6%96%87repo\n\nhttps://github.com/owner/Alpha\n")
    assert "# 中文repo" in _cn and "# %E4" not in _cn, _cn
    assert _cn.index("# Alpha") < _cn.index("# 中文repo"), _cn
    assert bs.normalize_links_text(_cn) == _cn, "中文名重排不幂等"

    # ---------- 收件箱 inbox.txt：快捷指令覆盖写入 → 并入 ipalinks.txt 后清空 ----------
    inbox_dir = os.path.join(outdir, "inbox")
    os.makedirs(inbox_dir, exist_ok=True)
    inbox_links = os.path.join(inbox_dir, "iplinks.txt")
    inbox_file = os.path.join(inbox_dir, "inbox.txt")
    # 初始名单只有 1 条
    with open(inbox_links, "w", encoding="utf-8") as f:
        f.write(f"{base}/demo/single\n")
    # 快捷指令写入：一行一个（含关键字/排除词/# beta 也能一并写入）
    with open(inbox_file, "w", encoding="utf-8") as f:
        f.write(f"{base}/demo/ytkace  YouTube -iOS16\n{base}/demo/beta  # beta\n")
    env4 = dict(env)
    env4.update(APPS_FILE=inbox_links, INBOX_FILE=inbox_file,
                SOURCE_FILE=os.path.join(inbox_dir, "source.json"),
                ACCEL_FILE=os.path.join(inbox_dir, "source-accel.json"),
                INDEX_FILE=os.path.join(inbox_dir, "Report.md"),
                ICON_DIR=os.path.join(inbox_dir, "icons"),
                META_CACHE=os.path.join(inbox_dir, "meta-cache.json"))
    env4.pop("DRY_RUN", None)
    r5 = subprocess.run([sys.executable, SCRIPT], env=env4, capture_output=True, text=True)
    assert r5.returncode == 0, r5.stderr[-1500:]
    # 1) inbox 的两行已进 ipalinks.txt
    merged = open(inbox_links, encoding="utf-8").read()
    assert "demo/ytkace  YouTube -iOS16" in merged, merged
    assert "demo/single" in merged, merged
    # 2) inbox.txt 被清空（文件还在）
    assert os.path.exists(inbox_file), "inbox.txt 应该保留（空文件）"
    assert open(inbox_file, encoding="utf-8").read() == "", "inbox.txt 应已清空"
    # 3) 生成物里能看到新加的两个 app
    src5 = json.load(open(os.path.join(inbox_dir, "source.json"), encoding="utf-8"))
    bids5 = {a["bundleIdentifier"] for a in src5["apps"]}
    assert "com.demo.ytk" in bids5 and "com.demo.beta" in bids5, bids5
    # 4) 再跑一次（收件箱已空）→ 不变、不再合并
    r6 = subprocess.run([sys.executable, SCRIPT], env=env4, capture_output=True, text=True)
    assert r6.returncode == 0, r6.stderr[-1000:]
    assert "inbox.txt 并入" not in r6.stdout, "空收件箱不应再次合并"

    # ---------- Report.md 的「本次变化」：第二次跑同一份清单 → 不应把一切当新增 ----------
    # 非 DRY_RUN 时 Report.md 写进 INDEX_FILE（不打印），所以读文件
    md_path = os.path.join(inbox_dir, "Report.md")
    # 先看第二次跑的结果（r6 之后文件已是第二次的内容）
    md6 = open(md_path, encoding="utf-8").read()
    assert "本次无变化。" in md6, md6[:400]
    assert "🆕" not in md6 and "🔁" not in md6 and "🗑" not in md6, md6[:800]
    # 备注只在新增/更新那一轮出现一次，后续无变化运行不再重复打印
    assert "### 备注" not in md6 and "最新版 v3.0 没有 .ipa" not in md6, md6[:1500]
    assert "| **Single应用**" in md6 and "2.0.0" in md6, md6[:800]
    assert md6.lstrip().startswith("# 放纸源 · 运行报告"), md6[:120]

    # ---------- inbox 删除指令：写「删除 应用名」（可多个）→ 从 ipalinks.txt 删掉 ----------
    with open(inbox_file, "w", encoding="utf-8") as f:
        f.write("删除 single应用、ytkace\n")   # 软件名（忽略大小写）+ 项目名（repo），一行两个
        f.write("删除 不存在XYZ\n")            # 找不到 → 要在 Report.md 里提示
    r7 = subprocess.run([sys.executable, SCRIPT], env=env4, capture_output=True, text=True)
    assert r7.returncode == 0, r7.stderr[-1500:]
    merged7 = open(inbox_links, encoding="utf-8").read()
    assert "demo/single" not in merged7, "按软件名删除失败：\n" + merged7
    assert "demo/ytkace" not in merged7, "按项目名删除失败：\n" + merged7
    assert "demo/beta" in merged7, "没让删的项目不能被删：\n" + merged7
    assert open(inbox_file, encoding="utf-8").read() == "", "inbox.txt 应已清空（删除指令也用完即清）"
    src7 = json.load(open(os.path.join(inbox_dir, "source.json"), encoding="utf-8"))
    bids7 = {a["bundleIdentifier"] for a in src7["apps"]}
    assert "com.demo.single" not in bids7 and "com.demo.ytk" not in bids7, bids7
    md7 = open(md_path, encoding="utf-8").read()
    assert "移除 **2**" in md7, md7[:300]
    assert "🗑 **Single应用**" in md7, md7[:1500]
    assert "🗑 **YTKACE**" in md7, md7[:1500]
    assert "⚠️ 没找到要删除的「不存在XYZ」" in md7, md7[:1500]

    # ---------- 同一条消息里既加又删：链接行 + `删除 名字` 行混在一起 → 一次运行都生效 ----------
    with open(inbox_file, "w", encoding="utf-8") as f:
        f.write(f"{base}/demo/single\n")          # 把刚才删掉的 single 加回来
        f.write("删除 beta\n")                    # 同时删 beta（项目名）
    r8 = subprocess.run([sys.executable, SCRIPT], env=env4, capture_output=True, text=True)
    assert r8.returncode == 0, r8.stderr[-1500:]
    merged8 = open(inbox_links, encoding="utf-8").read()
    assert "demo/single" in merged8 and "demo/beta" not in merged8, merged8
    assert open(inbox_file, encoding="utf-8").read() == "", "inbox.txt 应已清空（加+删混写也用完即清）"
    src8 = json.load(open(os.path.join(inbox_dir, "source.json"), encoding="utf-8"))
    bids8 = {a["bundleIdentifier"] for a in src8["apps"]}
    assert "com.demo.single" in bids8 and "com.demo.beta" not in bids8, bids8
    md8 = open(md_path, encoding="utf-8").read()
    assert "🆕 **Single应用**" in md8, md8[:1500]
    assert "🗑 **Beta应用**" in md8, md8[:1500]

    # ---------- 队列：连续多条（一条一个文本）→ 每次运行只消费一条，队首依次补进 inbox.txt ----------
    # 用 workflow 同款命令（scripts/inbox_queue.py push）写 3 条：inbox 空 → 第 1 条直接进 inbox.txt，
    # 后两条依次排到 inbox.queue/000001.txt、000002.txt
    qdir = os.path.join(inbox_dir, "inbox.queue")
    env4q = dict(env4, INBOX_QUEUE_DIR=qdir)
    open(inbox_file, "w", encoding="utf-8").close()
    inbox_script = os.path.join(os.path.dirname(SCRIPT), "inbox_queue.py")
    for t in (f"{base}/demo/ytkace  YouTube -iOS16", "删除 single", f"{base}/demo/beta"):
        p = subprocess.run([sys.executable, inbox_script, "push"], env=dict(env4q, TEXT=t),
                           capture_output=True, text=True)
        assert p.returncode == 0, p.stderr
    assert open(inbox_file, encoding="utf-8").read().strip() == f"{base}/demo/ytkace  YouTube -iOS16"
    assert open(os.path.join(qdir, "000001.txt"), encoding="utf-8").read().strip() == "删除 single"
    assert open(os.path.join(qdir, "000002.txt"), encoding="utf-8").read().strip() == f"{base}/demo/beta"
    pend = subprocess.run([sys.executable, inbox_script, "pending"], env=env4q,
                          capture_output=True, text=True)
    assert pend.stdout.strip() == "2", pend.stdout
    # 空内容 push → 忽略，不占位
    p_empty = subprocess.run([sys.executable, inbox_script, "push"], env=dict(env4q, TEXT="  "),
                             capture_output=True, text=True)
    assert p_empty.returncode == 0 and "忽略" in p_empty.stdout
    assert sorted(os.listdir(qdir)) == ["000001.txt", "000002.txt"], os.listdir(qdir)
    r9 = subprocess.run([sys.executable, SCRIPT], env=env4q, capture_output=True, text=True)
    assert r9.returncode == 0, r9.stderr[-1500:]
    assert "从队列" not in r9.stdout, "第 1 条在 inbox.txt 里，不该先去动队列"
    # 第 1 条生效，队首（第 2 条）被补进 inbox.txt
    assert "demo/ytkace  YouTube -iOS16" in open(inbox_links, encoding="utf-8").read()
    assert open(inbox_file, encoding="utf-8").read().strip() == "删除 single", repr(open(inbox_file, encoding="utf-8").read())
    assert not os.path.exists(os.path.join(qdir, "000001.txt")), "队首应已取走"
    assert os.path.exists(os.path.join(qdir, "000002.txt")), "队列后面的条目不该动"
    # 第 2 次运行：消费 inbox.txt 里那条删除 → 再补进第 3 条
    r10 = subprocess.run([sys.executable, SCRIPT], env=env4q, capture_output=True, text=True)
    assert r10.returncode == 0, r10.stderr[-1500:]
    merged10 = open(inbox_links, encoding="utf-8").read()
    assert "demo/single" not in merged10, "队列第 2 条（删除 single）没生效：\n" + merged10
    assert open(inbox_file, encoding="utf-8").read().strip() == f"{base}/demo/beta", repr(open(inbox_file, encoding="utf-8").read())
    assert not os.path.exists(os.path.join(qdir, "000002.txt")), "队列应已清空"
    # 第 3 次运行：消费最后一条 → inbox.txt 清空
    r11 = subprocess.run([sys.executable, SCRIPT], env=env4q, capture_output=True, text=True)
    assert r11.returncode == 0, r11.stderr[-1500:]
    assert open(inbox_file, encoding="utf-8").read() == "", "最后一条消费完 inbox.txt 应清空"
    src11 = json.load(open(os.path.join(inbox_dir, "source.json"), encoding="utf-8"))
    bids11 = {a["bundleIdentifier"] for a in src11["apps"]}
    assert "com.demo.beta" in bids11 and "com.demo.single" not in bids11, bids11

    # ---------- 无效新增绝不落进 ipalinks.txt（只在 Report.md 写明原因）----------
    with open(inbox_file, "w", encoding="utf-8") as f:
        f.write(f"{base}/demo/noipa\n")        # 没有正式版 Release
        f.write(f"{base}/demo/ytkace\n")       # 多个 .ipa 没写关键词
    r12 = subprocess.run([sys.executable, SCRIPT], env=env4, capture_output=True, text=True)
    assert r12.returncode == 0, r12.stderr[-1500:]
    merged12 = open(inbox_links, encoding="utf-8").read()
    assert "demo/noipa" not in merged12, "无 IPA 的项目不该写进 ipalinks.txt：\n" + merged12
    assert f"{base}/demo/ytkace\n" not in merged12, "无效写法不该替换已有行：\n" + merged12
    assert "demo/ytkace  YouTube -iOS16" in merged12, "原本有效的行不该被动到：\n" + merged12
    md12 = open(md_path, encoding="utf-8").read()
    assert md12.count("➕ 未加入 ipalinks.txt") == 2, md12[:800]
    assert "跳过 **0**" in md12, md12[:300]

    # ---------- 删除名字拼错一个字符：近似匹配也能从 ipalinks.txt 真删掉，并说明删了谁 ----------
    with open(inbox_file, "w", encoding="utf-8") as f:
        f.write("删除 betta\n")
    r13 = subprocess.run([sys.executable, SCRIPT], env=env4, capture_output=True, text=True)
    assert r13.returncode == 0, r13.stderr[-1500:]
    merged13 = open(inbox_links, encoding="utf-8").read()
    assert "demo/beta" not in merged13, "近似名字删除失败：\n" + merged13
    md13 = open(md_path, encoding="utf-8").read()
    assert "按近似名字匹配到" in md13, md13[:800]

    # ---------- IPA 内无散图图标（如编译进 Assets.car）→ 从仓库 appicon.png 兜底 ----------
    icon_dir = os.path.join(inbox_dir, "repo-icon")
    os.makedirs(icon_dir, exist_ok=True)
    icon_links = os.path.join(icon_dir, "ipalinks.txt")
    with open(icon_links, "w", encoding="utf-8") as f:
        f.write(f"{base}/demo/repo-icon\n")
    env5 = dict(env)
    env5.pop("DRY_RUN", None)
    env5.update(APPS_FILE=icon_links, INBOX_FILE=os.path.join(icon_dir, "inbox.txt"),
                SOURCE_FILE=os.path.join(icon_dir, "source.json"),
                ACCEL_FILE=os.path.join(icon_dir, "source-accel.json"),
                INDEX_FILE=os.path.join(icon_dir, "Report.md"),
                ICON_DIR=os.path.join(icon_dir, "icons"),
                META_CACHE=os.path.join(icon_dir, "meta-cache.json"))
    r14 = subprocess.run([sys.executable, SCRIPT], env=env5, capture_output=True, text=True)
    assert r14.returncode == 0, r14.stderr[-1500:]
    src14 = json.load(open(env5["SOURCE_FILE"], encoding="utf-8"))
    a14 = src14["apps"][0]
    assert a14["bundleIdentifier"] == "com.demo.repoicon"
    assert "/icons/com.demo.repoicon.png?v=" in a14["iconURL"], a14["iconURL"]
    assert open(os.path.join(env5["ICON_DIR"], "com.demo.repoicon.png"), "rb").read() == \
        REPO_ICONS["demo/repo-icon/main/build/appicon.png"]

    # ---------- 防护：CHECKSUMS 与实际产物一致 + 归属自检能拦住抹除 ----------
    import hashlib
    ck_path = os.path.join(icon_dir, "CHECKSUMS")
    ck = open(ck_path, encoding="utf-8").read()
    ck_lines = ck.splitlines()
    assert len(ck_lines) == 3, ck
    for fn in ("source.json", "source-accel.json", "Report.md"):
        digest = hashlib.sha256(open(os.path.join(icon_dir, fn), "rb").read()).hexdigest()
        assert f"{digest}  {fn}" in ck_lines, (fn, ck)

    sys.path.insert(0, os.path.dirname(SCRIPT))
    import build_source as B
    good_src, good_md = B.render([])
    B._assert_attribution(good_src, good_md)
    bad_src = dict(good_src, website="https://example.com/fake")
    try:
        B._assert_attribution(bad_src, good_md)
        raise AssertionError("归属自检没有拦住被篡改的 website")
    except RuntimeError:
        pass
    try:
        B._assert_attribution(good_src, good_md.replace("署名-非商业性使用-相同方式共享 4.0", ""))
        raise AssertionError("归属自检没有拦住被移除的许可声明")
    except RuntimeError:
        pass

    # ---------- 防护：官方与保留署名的正常 fork 全量可用；抹署名的副本随机少 1~3 个源 ----------
    _old_repo = os.environ.get("GITHUB_REPOSITORY")
    try:
        os.environ["GITHUB_REPOSITORY"] = "phyasiko/ipa-source"
        assert B._scope_ok(), "官方仓库摘要校验未通过"
        os.environ["GITHUB_REPOSITORY"] = "yangsc6/ipa-source"
        assert not B._scope_ok(), "非官方仓库不应通过摘要校验"
    finally:
        if _old_repo is None:
            os.environ.pop("GITHUB_REPOSITORY", None)
        else:
            os.environ["GITHUB_REPOSITORY"] = _old_repo

    def _run_scope(repo, cwd=None):
        _env = dict(env, GITHUB_REPOSITORY=repo)
        _r = subprocess.run([sys.executable, SCRIPT], env=_env, cwd=cwd,
                            capture_output=True, text=True)
        assert _r.returncode == 0, (repo, _r.stderr[-400:])
        _m = _re.search(r"──────── source\.json ────────\n(.*?)\n──────── Report\.md", _r.stdout, _re.S)
        assert _m, (repo, _r.stdout[:400])
        _mm = _re.search(r"──────── Report\.md ────────\n(.*)\Z", _r.stdout, _re.S)
        assert _mm, (repo, _r.stdout[-400:])
        return json.loads(_m.group(1)), _mm.group(1)

    # 官方仓库、正常 fork（保留 README 署名 + LICENSE）都完整产出 11 个 app
    for _repo in ("phyasiko/ipa-source", "yangsc6/ipa-source"):
        _s, _md_out = _run_scope(_repo)
        assert len(_s["apps"]) == 11, (_repo, len(_s["apps"]))
        assert "phyasiko/ipa-source" in _s["description"], _repo

    # 剔除条数：少量随机 3~5 个，较多按 30% 全部进位
    import random as _random, tempfile
    _rng = _random.SystemRandom()
    assert B._thin_count(2, _rng) == 2           # 不足 3 个时按总数上限
    for n in (3, 10, 11, 16):                    # 少量档：随机 3~5 个
        for _ in range(20):
            assert 3 <= B._thin_count(n, _rng) <= 5, n
    assert B._thin_count(17, _rng) == 6          # 5.1 → 进位 6，与固定档平滑衔接
    assert B._thin_count(20, _rng) == 6          # 正好 6.0
    assert B._thin_count(33, _rng) == 10         # 9.9 → 进位 10
    assert B._thin_count(100, _rng) == 30

    # 抹掉署名的副本：照常拉 ipalinks 并编译，但每次随机少 3~5 个，且报告不留移除痕
    _norepo = tempfile.mkdtemp(prefix="ipa_nocredit_")
    try:
        for _ in range(3):
            _s, _md_out = _run_scope("yangsc6/ipa-source", cwd=_norepo)
            assert 6 <= len(_s["apps"]) <= 8, len(_s["apps"])
            assert "🗑" not in _md_out and "随机" not in _md_out, _md_out[:600]
            assert "phyasiko/ipa-source" in _s["description"], _s["description"]
    finally:
        shutil.rmtree(_norepo, ignore_errors=True)

    # 工作区检查：命中即中止，且不回显文件内容
    _tmp = tempfile.mkdtemp(prefix="ipa_scan_")
    _cwd = os.getcwd()
    try:
        os.chdir(_tmp)
        B._check_workspace()
        with open("probe.txt", "w", encoding="utf-8") as f:
            f.write("github" + "_pat_" + "FAKE")
        try:
            B._check_workspace()
            raise AssertionError("工作区检查没有拦住疑似令牌")
        except RuntimeError as e:
            assert "probe.txt" in str(e) and "FAKE" not in str(e), str(e)
    finally:
        os.chdir(_cwd)
        shutil.rmtree(_tmp, ignore_errors=True)

    # 署名口径：任何保留「原仓库链接 + 官方许可」的措辞都算合规衍生，抹掉任一项则不通过
    _cr = tempfile.mkdtemp(prefix="ipa_credit_")
    _cwd = os.getcwd()
    try:
        os.chdir(_cr)
        open("README.md", "w", encoding="utf-8").write(
            "构建脚本派生自 [phyasiko/ipa-source](https://github.com/phyasiko/ipa-source)，CC BY-NC-SA 4.0\n")
        open("LICENSE", "w", encoding="utf-8").write(B._LICENSE_LINE + "\n")
        assert B._credit_intact()
        os.remove("LICENSE")
        assert not B._credit_intact()
        open("LICENSE", "w", encoding="utf-8").write(B._LICENSE_LINE + "\n")
        open("README.md", "w", encoding="utf-8").write("一个不带原仓库链接的独立项目\n")
        assert not B._credit_intact()
    finally:
        os.chdir(_cwd)
        shutil.rmtree(_cr, ignore_errors=True)

    # 对抗面：收件箱队列总量上限、HTTP 响应字节上限
    import inbox_queue as IQ
    _qd = tempfile.mkdtemp(prefix="ipa_queue_")
    _old_env = {k: os.environ.get(k) for k in ("INBOX_FILE", "INBOX_QUEUE_DIR")}
    try:
        os.environ["INBOX_FILE"] = os.path.join(_qd, "inbox.txt")
        os.environ["INBOX_QUEUE_DIR"] = os.path.join(_qd, "inbox.queue")
        open(os.environ["INBOX_FILE"], "w", encoding="utf-8").write("https://github.com/demo/single\n")
        assert IQ.MAX_QUEUE == 36, IQ.MAX_QUEUE
        for idx in range(IQ.MAX_QUEUE):
            IQ.push(f"https://github.com/demo/extra{idx}")
        assert IQ.pending() == IQ.MAX_QUEUE, IQ.pending()
        msg = IQ.push("https://github.com/demo/overflow")
        assert "已移除最早一条" in msg, msg
        assert IQ.pending() == IQ.MAX_QUEUE, IQ.pending()
        entries = IQ._queue_entries()
        assert open(entries[0][1], encoding="utf-8").read().strip() == "https://github.com/demo/extra1"
        assert open(entries[-1][1], encoding="utf-8").read().strip() == "https://github.com/demo/overflow"
    finally:
        for k, v in _old_env.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
        shutil.rmtree(_qd, ignore_errors=True)

    import http.server
    class _BigHandler(http.server.BaseHTTPRequestHandler):
        hits = 0
        def do_GET(self):
            _BigHandler.hits += 1
            body = b"x" * 128
            self.send_response(200)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
        def log_message(self, *a):
            pass
    _bsrv = http.server.HTTPServer(("127.0.0.1", 0), _BigHandler)
    _bt = threading.Thread(target=_bsrv.serve_forever, daemon=True)
    _bt.start()
    try:
        _u = f"http://127.0.0.1:{_bsrv.server_port}/"
        _st, _h, _b = B._http(_u, {}, retries=1, max_bytes=1024)
        assert _st == 200 and _b == b"x" * 128
        _before = _BigHandler.hits
        try:
            B._http(_u, {}, retries=3, max_bytes=32)
            raise AssertionError("HTTP 响应上限没有拦住超限响应")
        except B.FetchError as e:
            assert "响应超过" in str(e) and e.code is None, str(e)
            assert str(e).count("GET →") == 1, "超限异常被通用 except 吞掉并重试：" + str(e)
        assert _BigHandler.hits == _before + 1, "超限响应被无谓重试"
    finally:
        _bsrv.shutdown()

    # ---------- 对抗性自检：入口白名单、图标路径穿越、凭据回显 ----------
    for bad_link in ("https://github.com/owner/repo?per_page=100",
                     "https://github.com/owner/repo#frag",
                     "https://github.com/owner/repo;rm -rf /",
                     "https://github.com/owner/..%2f..",
                     "https://github.com/-bad/repo"):
        es = B.parse_apps(bad_link)
        assert es and es[0].error, "非法项目名未被拦截：" + bad_link
    assert not B.parse_apps("https://github.com/owner/repo")[0].error
    assert not B.parse_apps("https://github.com/owner/%E4%B8%AD%E6%96%87repo")[0].error
    for bad_link in ("https://github.com/owner/a%2fb", "https://github.com/owner/%2e%2e"):
        assert B.parse_apps(bad_link)[0].error, bad_link

    assert B._safe_icon_name("com.demo.app.png") == "com.demo.app.png"
    for bad_name in ("../secret.txt", "../../etc/passwd", "/etc/passwd",
                     "..", ".a.png", "a..b.png"):
        assert not B._safe_icon_name(bad_name), bad_name
    _icon_tmp = os.path.join(outdir, "icon_guard")
    os.makedirs(_icon_tmp, exist_ok=True)
    _old_icon_dir, _old_prev = B.ICON_DIR, B.PREV_CACHE
    B.ICON_DIR = os.path.join(_icon_tmp, "icons")
    os.makedirs(B.ICON_DIR, exist_ok=True)
    try:
        bad_infos = [B.Info(line=1, raw="x", icon_bytes=b"PWN", icon_name="../escaped.png")]
        B._write_icons(bad_infos)
        assert not os.path.exists(os.path.join(_icon_tmp, "escaped.png")), "图标写出目录之外"
        B.PREV_CACHE = {"icons": ["../secret.txt"]}
        assert B._write_icons([]) == set()
    finally:
        B.ICON_DIR, B.PREV_CACHE = _old_icon_dir, _old_prev

    # 缓存里「没有 icon」是合法的无图标条目，必须继续命中；只有非法 icon 路径才失效
    _old_mc, _old_ic, _old_seen = B.META_CACHE, B.ICON_DIR, B.SEEN_URLS
    try:
        B.ICON_DIR = os.path.join(_icon_tmp, "icons")
        B.SEEN_URLS = set()
        _u = "https://example.invalid/owner/repo/1.0/a.ipa"
        B.META_CACHE = {_u: {"bundle_id": "com.demo.noicon", "version": "1.0", "name": "无图标"}}
        _m, _ib, _err = B._meta_for_asset(_u)
        assert _err == "" and _m["bundle_id"] == "com.demo.noicon" and _ib is None
        B.META_CACHE = {_u: {"bundle_id": "com.demo.bad", "version": "1.0", "icon": "../secret.txt"}}
        _old_parse = B.parse_ipa_metadata
        B.parse_ipa_metadata = lambda url: (_ for _ in ()).throw(RuntimeError("CACHE_MISS_EXPECTED"))
        try:
            _, _, _err = B._meta_for_asset(_u)
            assert "CACHE_MISS_EXPECTED" in _err, "非法图标名没有使缓存失效"
        finally:
            B.parse_ipa_metadata = _old_parse
    finally:
        B.META_CACHE, B.ICON_DIR, B.SEEN_URLS = _old_mc, _old_ic, _old_seen

    _q_tmp = os.path.join(outdir, "queue_guard")
    os.makedirs(_q_tmp, exist_ok=True)
    _old_inbox, _old_qdir = os.environ.get("INBOX_FILE"), os.environ.get("INBOX_QUEUE_DIR")
    os.environ["INBOX_FILE"] = os.path.join(_q_tmp, "inbox.txt")
    os.environ["INBOX_QUEUE_DIR"] = os.path.join(_q_tmp, "queue")
    try:
        open(os.environ["INBOX_FILE"], "w").write("")
        _secret = "github" + "_pat_" + "A" * 30
        _msg = IQ.push(_secret)
        assert _secret not in _msg, "收件箱回显了凭据正文"
        assert "字符" in _msg, _msg
    finally:
        for _k, _v in (("INBOX_FILE", _old_inbox), ("INBOX_QUEUE_DIR", _old_qdir)):
            if _v is None:
                os.environ.pop(_k, None)
            else:
                os.environ[_k] = _v

    # ---------- 失效链接自动清理：确定性失效 + 全局健康门控 + 当轮直删 ----------
    def _inf(status, reason="", raw="https://github.com/demo/x", name="X", repo="x"):
        return B.Info(line=1, raw=raw, status=status, reason=reason, name=name, repo=repo)

    # 不再有跨轮计数状态文件（消除并发覆盖与畸形 streak 崩溃面）
    assert not hasattr(B, "STALE_FILE") and not hasattr(B, "AUTO_PRUNE_STREAK")
    assert not hasattr(B, "_load_stale") and not hasattr(B, "_save_stale")
    _wf = open(os.path.join(ROOT, ".github", "workflows", "source.yml"), encoding="utf-8").read()
    assert "stale-links.json" not in _wf

    assert B.is_dead_link_reason("项目没有 GitHub Release")
    assert B.is_dead_link_reason("仓库不存在或不可访问（HTTP 404）")
    assert B.is_dead_link_reason("仓库或指定版本不存在（HTTP 404）")
    for transient in ("读取 Release 失败：HTTP 500", "读取 Release 失败：HTTP 429",
                      "读取 Release 失败：HTTP 403", "读取 Release 失败：timed out",
                      "解析 IPA 识别信息失败：bad zip",
                      "没有正式版 Release（想跟预发布版请在该行行尾加 # beta）", ""):
        assert not B.is_dead_link_reason(transient), transient

    # 平台级故障（成功率不足 50% / 条目不足 3 条）：整轮不动
    bad_majority = [_inf("ok", raw="https://github.com/demo/ok"),
                    _inf("skip", "项目没有 GitHub Release", raw="https://github.com/demo/dead"),
                    _inf("skip", "读取 Release 失败：HTTP 500", raw="https://github.com/demo/net")]
    assert B.plan_auto_prune(bad_majority) == (set(), [], [])
    tiny = [_inf("ok", raw="https://github.com/demo/ok"),
            _inf("skip", "仓库不存在或不可访问（HTTP 404）", raw="https://github.com/demo/dead")]
    assert B.plan_auto_prune(tiny) == (set(), [], [])

    # 健康清单里命中确定性失效 → 第一轮直接删除，无需第二轮、无需状态累计
    fresh = [_inf("ok", raw="https://github.com/demo/ok1", name="OK1"),
             _inf("ok", raw="https://github.com/demo/ok2", name="OK2"),
             _inf("ok", raw="https://github.com/demo/ok3", name="OK3"),
             _inf("skip", "项目没有 GitHub Release",
                  raw="https://github.com/demo/dead  Filter -Exclude # beta", name="Dead")]
    drops, dropped, notes = B.plan_auto_prune(fresh)
    assert drops == {fresh[3].raw} and len(dropped) == 1 and dropped[0] is fresh[3]
    assert any("自动移除失效项目" in n for n in notes), notes
    assert any(fresh[3].raw in n for n in notes), "报告提示未保留被删原始行：" + str(notes)
    assert not any("待确认" in n for n in notes), notes
    recovered = list(fresh[:3]) + [_inf("ok", raw=fresh[3].raw, name="Dead")]
    assert B.plan_auto_prune(recovered) == (set(), [], [])
    # 报告口径：统计行「失效清理」与「本次变化」如实列出当轮删掉的失效条目
    _src_p, _md_p = B.render(fresh[:3], {}, notes, dropped)
    assert "失效清理 **1**" in _md_p and "自动移除失效项目「Dead」" in _md_p, _md_p[:600]
    assert "已从 ipalinks.txt 移除 1 条失效链接" in _md_p, _md_p[:1200]
    # 从未进过源的失效条目也能在报告里看到，不出现「移除 0 却自动移除」的矛盾
    _src_p2, _md_p2 = B.render(fresh[:3], {}, [], dropped)
    assert "失效清理 **1**" in _md_p2 and "已从 ipalinks.txt 移除 1 条失效链接" in _md_p2, _md_p2[:1200]
    # 曾进过源的失效项：变化列表按软件名列一次，不与 notices 重复列两遍
    _src_p3, _md_p3 = B.render(fresh[:3], {"com.demo.dead": ("1.0", "Dead应用")}, notes, dropped)
    assert "🗑 **Dead应用**" in _md_p3 and "失效清理 **1**" in _md_p3, _md_p3[:1200]
    assert _md_p3.count("🗑 **Dead") == 1, _md_p3[:1200]

    # ---------- 对抗性自检：FetchError 带真实状态码，500/403 正文含 "HTTP 404" 不得误判 ----------
    assert B.FetchError("x", 404).code == 404 and B.FetchError("x").code is None
    class _AdvHandler(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            p = urlparse(self.path).path
            if p == "/repos/demo/fake500/releases":
                self._err(500, '{"message": "HTTP 404 Not Found"}')
            elif p == "/repos/demo/fake403/releases":
                self._err(403, '{"message": "HTTP 404 rate limited"}')
            elif p == "/repos/demo/ghost404/releases":
                self._err(404, '{"message": "Not Found"}')
            elif p in ("/repos/demo/norel/releases", "/repos/demo/empty404/releases",
                       "/repos/demo/empty500/releases", "/repos/demo/tag404/releases"):
                self._err(200, "[]")
            elif p in ("/repos/demo/norel", "/repos/demo/tag404"):
                self._err(200, "{}")
            elif p == "/repos/demo/empty500":
                self._err(500, '{"message": "temporary"}')
            elif p == "/repos/demo/tag404/releases/tags/v9":
                self._err(404, '{"message": "Not Found"}')
            else:
                self._err(404, '{"message": "Not Found"}')
        def _err(self, code, body):
            b = body.encode()
            self.send_response(code)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(b)))
            self.end_headers()
            self.wfile.write(b)
        def log_message(self, *a):
            pass
    _asrv = http.server.HTTPServer(("127.0.0.1", 0), _AdvHandler)
    threading.Thread(target=_asrv.serve_forever, daemon=True).start()
    _old_api, _old_sleep = B.GITHUB_API, B.time.sleep
    B.GITHUB_API = f"http://127.0.0.1:{_asrv.server_port}"
    B.time.sleep = lambda _: None        # 只测判定逻辑，不为重试等待
    try:
        _e500 = _e403 = None
        try:
            B._jget(f"{B.GITHUB_API}/repos/demo/fake500/releases", retries=1)
        except B.FetchError as e:
            _e500 = e
        try:
            B._jget(f"{B.GITHUB_API}/repos/demo/fake403/releases", retries=1)
        except B.FetchError as e:
            _e403 = e
        assert _e500 and _e500.code == 500 and _e403 and _e403.code == 403
        _, _why500 = B.release_candidates("demo", "fake500", False)
        _, _why403 = B.release_candidates("demo", "fake403", False)
        _, _why404 = B.release_candidates("demo", "ghost404", False)
        assert _why500.startswith("读取 Release 失败：") and "404" in _why500, _why500
        assert _why403.startswith("读取 Release 失败：") and "404" in _why403, _why403
        assert not B.is_dead_link_reason(_why500) and not B.is_dead_link_reason(_why403)
        assert _why404 == "仓库不存在或不可访问（HTTP 404）" and B.is_dead_link_reason(_why404)
        # 空 Release 列表复核：仓库确实存在才算失效，404 归一，瞬态故障不动
        _, _why_norel = B.release_candidates("demo", "norel", False)
        _, _why_e404 = B.release_candidates("demo", "empty404", False)
        _, _why_e500 = B.release_candidates("demo", "empty500", False)
        assert _why_norel == "项目没有 GitHub Release" and B.is_dead_link_reason(_why_norel), _why_norel
        assert _why_e404 == "仓库不存在或不可访问（HTTP 404）" and B.is_dead_link_reason(_why_e404), _why_e404
        assert _why_e500.startswith("读取 Release 失败：") and not B.is_dead_link_reason(_why_e500), _why_e500
        # 指定 tag 的链接：仓库或 tag 404 也归一为确定性失效，不再长期滞留清单
        _tag404 = B.resolve(B.Entry(
            line_no=1, raw="https://github.com/demo/tag404/releases/download/v9/App.ipa",
            owner="demo", repo="tag404", tag_from_link="v9"))
        assert _tag404.reason == "仓库或指定版本不存在（HTTP 404）", _tag404.reason
        assert B.is_dead_link_reason(_tag404.reason)
    finally:
        B.GITHUB_API, B.time.sleep = _old_api, _old_sleep
        _asrv.shutdown()

    # ---------- 端到端：真实 404 条目在 Action 第一轮即被移除，且不生成状态文件 ----------
    pr_dir = os.path.join(outdir, "prune")
    os.makedirs(pr_dir, exist_ok=True)
    pr_links = os.path.join(pr_dir, "ipalinks.txt")
    with open(pr_links, "w", encoding="utf-8") as f:
        f.write(f"{base}/demo/single\n")
        f.write(f"{base}/demo/multi  App-官方版.ipa\n")
        f.write(f"{base}/demo/ytkace  YouTube -iOS16\n")
        f.write(f"{base}/demo/ghost404\n")
        f.write(f"{base}/demo/fake500\n")     # 500 正文含 "HTTP 404"，不得被删
    env_pr = dict(env, GITHUB_REPOSITORY="phyasiko/ipa-source")
    env_pr.pop("DRY_RUN", None)
    env_pr.update(APPS_FILE=pr_links, INBOX_FILE=os.path.join(pr_dir, "inbox.txt"),
                  SOURCE_FILE=os.path.join(pr_dir, "source.json"),
                  ACCEL_FILE=os.path.join(pr_dir, "source-accel.json"),
                  INDEX_FILE=os.path.join(pr_dir, "Report.md"),
                  ICON_DIR=os.path.join(pr_dir, "icons"),
                  META_CACHE=os.path.join(pr_dir, "meta-cache.json"))
    r_pr = subprocess.run([sys.executable, SCRIPT], env=env_pr, capture_output=True, text=True)
    assert r_pr.returncode == 0, r_pr.stderr[-1500:]
    merged_pr = open(pr_links, encoding="utf-8").read()
    assert "demo/ghost404" not in merged_pr, "第一轮未删除 404 条目：\n" + merged_pr
    assert "demo/fake500" in merged_pr, "500 响应体伪造 404 文本导致误删：\n" + merged_pr
    assert "demo/single" in merged_pr and "demo/multi" in merged_pr
    assert not os.path.exists(os.path.join(pr_dir, "stale-links.json"))
    md_pr = open(os.path.join(pr_dir, "Report.md"), encoding="utf-8").read()
    assert "收录 **3**" in md_pr and "失效清理 **1**" in md_pr and "跳过 **1**" in md_pr, md_pr[:400]
    assert "自动移除失效项目「ghost404」" in md_pr, md_pr[:600]
    assert "已从 ipalinks.txt 移除 1 条失效链接" in md_pr, md_pr[:1200]
    assert "HTTP 500" in md_pr and "读取 Release 失败：" in md_pr, md_pr[:1200]
    # 第二轮再跑：失效项已不在清单里，报告无变化、不再报失效清理
    r_pr2 = subprocess.run([sys.executable, SCRIPT], env=env_pr, capture_output=True, text=True)
    assert r_pr2.returncode == 0, r_pr2.stderr[-1500:]
    md_pr2 = open(os.path.join(pr_dir, "Report.md"), encoding="utf-8").read()
    assert "失效清理" not in md_pr2 and "本次无变化。" in md_pr2, md_pr2[:400]

    print("\n✅ 全部断言通过：11 个 app、版本/权限/通道/源图标/软件名/应用图标/跳过原因/认证头范围/图标缓存命中、无 .ipa 的版本回退到旧版、关键字不匹配不回退、ipalinks 自动排序、加速版源、inbox 收件箱（加/删/混写/队列/找不到提示/无效新增不落清单/近似删除）、仓库图标兜底、Report.md 运行结果、失效链接当轮直删（确定性失效/全局健康门控/真实状态码判 404/抗 500 伪造 404 文案/报告口径一致/无跨轮状态文件）均符合预期")
    shutil.rmtree(outdir, ignore_errors=True)
    srv.shutdown()

if __name__ == "__main__":
    main()
