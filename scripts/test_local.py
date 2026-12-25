#!/usr/bin/env python3
"""本地自测：搭一个假 GitHub API + 假 IPA 文件（Range 服务），把 build_source.py 全流程跑一遍。"""
import json
import os
import plistlib
import subprocess
import sys
import threading
import time
import zipfile
import io
import re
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
}

# 真 IPA 字节 & 大小
IPA_DATA = {
    ("demo/single", "v2.0", "single.ipa"): make_ipa("com.demo.single", "Single应用", "2.0.0"),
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
    ("demo/dup-a", "v1.0", "dup.ipa"): make_ipa("com.demo.dup", "重复A", "1.0.0"),
    ("demo/dup-b", "v2.0", "dup.ipa"): make_ipa("com.demo.dup", "重复B", "2.0.0"),
    ("demo/reza-like", "v1.0", "reza.ipa"): make_custom_icon_ipa(
        "com.demo.reza", "Reza", "1.0.0", "RGCatFluffyMint"),
    ("demo/tag-fallback", "v2.0", "Renamed.ipa"): make_ipa("com.demo.fallback", "Fallback新", "2.0.0"),
    ("demo/tag-fallback", "v1.0", "OldName.ipa"): make_ipa("com.demo.fallback", "Fallback旧", "1.0.0"),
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


# ---------- HTTP Handler ----------
class Handler(BaseHTTPRequestHandler):
    file_hits = 0
    proxy_delay = 0.0
    proxy_bad = False
    proxy_rate = 0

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
        files = urlparse(self.path)
        # 0) 假「加速代理」：/proxy/<原 URL>，用于测速测试。可配 PROXY_DELAY / PROXY_BAD
        if p.startswith("/proxy/"):
            if Handler.proxy_bad:
                self.send_response(502); self.end_headers(); return
            time.sleep(Handler.proxy_delay)
            # 真代理的形态是 <prefix>https://host/path：这里把 "http://<host>" 前缀也剥掉
            rest = p[len("/proxy/"):]
            rm = re.match(r"^https?://[^/]+(/.*)$", rest)
            return self.do_GET_inner(rm.group(1) if rm else rest, proxied=True)
        return self.do_GET_inner(p, proxied=False)

    def do_GET_inner(self, p, proxied=False):
        # 1) releases list
        m = re.match(r"^/repos/([^/]+)/([^/]+)/releases$", p)
        if m:
            repo = f"{m.group(1)}/{m.group(2)}"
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
                return self._json({"description": REPOS[repo]["description"]})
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
            return self._serve_range(data, rate=Handler.proxy_rate if proxied else 0)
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

    def _serve_range(self, data: bytes, rate: int = 0):
        """rate > 0 时限速（字节/秒），用来让假代理比直连慢。"""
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
                self._send_body(chunk, rate)
                return
        self.send_response(200)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Accept-Ranges", "bytes")
        self.end_headers()
        self._send_body(data, rate)

    def _send_body(self, data: bytes, rate: int = 0):
        if not rate:
            self.wfile.write(data)
            return
        # 限速：每次只发一小片（≤ 32KB），片间 sleep 到「按 rate 本该这么久」。
        # 本地回环发得太快，不 sleep 客户端会瞬间读完，测不出慢。
        step = min(32768, max(1, rate // 8))
        for i in range(0, len(data), step):
            self.wfile.write(data[i:i + step])
            self.wfile.flush()
            time.sleep(step / rate)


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
"""
    with open("/tmp/test_ipalinks.txt", "w", encoding="utf-8") as f:
        f.write(apps_txt)

    env = dict(os.environ, GITHUB_API_BASE=base, GITHUB_WEB_BASE=base,
               DRY_RUN="1", APPS_FILE="/tmp/test_ipalinks.txt")
    env.pop("GH_TOKEN", None); env.pop("GITHUB_TOKEN", None)
    r = subprocess.run([sys.executable, SCRIPT], env=env, capture_output=True, text=True)
    print("EXIT", r.returncode)
    print(r.stdout)
    if r.stderr:
        print("STDERR", r.stderr[-2000:])

    # ---- 自动断言（不用肉眼看输出） ----
    import json, re as _re
    m = _re.search(r"──────── source\.json ────────\n(.*?)\n──────── APPS\.md", r.stdout, _re.S)
    assert m, "没找到 source.json 输出段"
    src = json.loads(m.group(1))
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
    from bs import _icon_stem, _looks_like_app_icon, _is_ui_asset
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
                INDEX_FILE=os.path.join(outdir, "APPS.md"),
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
    assert len(icons) == 8, icons                   # 9 个 app，其中 diff 没 PNG 图标
    for bid in ("com.demo.multi.official", "com.demo.beta", "com.demo.oldlink"):
        assert f"{bid}.png" in icons, (bid, icons)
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
    assert names == ["beta", "beta-stable", "diff-ok", "dup-a", "dup-b", "multi",
                     "multi-nokey", "noipa", "old-link", "reza-like", "single",
                     "tag-fallback"], names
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

    # ---------- 测速选路：直连快 → 加速源里该 app 的下载保持直连；代理快 → 套前缀 ----------
    # 用同一个测试端口当「直连」和「假代理」：代理前缀 = http://<host>/proxy/
    # 给代理加 0.4s 延迟 → 代理明显慢 → 全部应该选直连；再让代理更快不可能（本地服务器太快），
    # 所以只断言「代理慢 → pick=direct」和「代理 502 → 退化为 accel」两种情况。
    import importlib.util as _il
    _sp = _il.spec_from_file_location("bs_speed", SCRIPT)
    bss = _il.module_from_spec(_sp); sys.modules["bs_speed"] = bss; _sp.loader.exec_module(bss)
    bss.ACCEL_PREFIX = base + "/proxy/"
    bss.GITHUB_WEB = base   # 测试里链接是 http://127.0.0.1:port/...，让 accel_url 认它是 GitHub 链接
    bss.SPEED_BYTES = 1_000_000
    bss.SPEED_MAX_SECONDS = 3
    bss.SPEED_SKIP = 0
    bss.SPEED_SAMPLES = 1
    _u = f"{base}/files/demo/single/v2.0/single.ipa"
    Handler.proxy_rate = 100_000   # 假代理限速 100 KB/s；直连是本地回环（很快）→ 代理明显更慢
    Handler.proxy_bad = False
    _r = bss._speed_pick(_u)
    assert _r and _r["pick"] == "direct", _r
    assert _r["direct"] and _r["accel"] and _r["direct"] > _r["accel"], _r
    # 假代理直接 502 → 只测到直连 → pick=direct
    Handler.proxy_rate = 0
    Handler.proxy_bad = True
    _r2 = bss._speed_pick(_u)
    assert _r2 and _r2["pick"] == "direct" and _r2["accel"] is None, _r2
    Handler.proxy_bad = False
    # 加速版派生：SPEED_CACHE 里 pick=direct 的链接不套前缀，其它照套
    bss.SPEED_CACHE = {_u: {"direct": 1.0, "accel": 0.1, "pick": "direct", "at": 9**9}}
    _src = {"apps": [{"bundleIdentifier": "b1", "downloadURL": _u, "iconURL": "https://raw.githubusercontent.com/a/b/main/icons/x.png",
                      "versions": [{"version": "1.0", "downloadURL": _u}]}]}
    _acc = bss.accel_source(_src)
    assert _acc["apps"][0]["versions"][0]["downloadURL"] == _u, "pick=direct 的下载链接不应套代理前缀"
    assert _acc["apps"][0]["iconURL"].startswith(base + "/proxy/"), "图标仍走加速"
    # 没有测速记录的 app → 仍旧行为（套前缀）
    _u2 = f"{base}/files/demo/multi/v3.1/App-官方版.ipa"
    _src2 = {"apps": [{"bundleIdentifier": "b2", "versions": [{"version": "1.0", "downloadURL": _u2}]}]}
    _acc2 = bss.accel_source(_src2)
    assert _acc2["apps"][0]["versions"][0]["downloadURL"] == base + "/proxy/" + _u2, "无测速结果应默认套前缀"
    # 端到端：开 ACCEL_SPEED=1 跑一次（只用 1 个 app 的小清单 + 假代理），落盘 speed-cache.json
    sp_dir = os.path.join(outdir, "speed")
    os.makedirs(sp_dir, exist_ok=True)
    with open(os.path.join(sp_dir, "iplinks.txt"), "w", encoding="utf-8") as f:
        f.write(f"{base}/demo/single\n")
    env3 = dict(env2)
    env3.update(ACCEL_SPEED="1", ACCEL_PREFIX=base + "/proxy/",
                APPS_FILE=os.path.join(sp_dir, "iplinks.txt"),
                SOURCE_FILE=os.path.join(sp_dir, "source.json"),
                ACCEL_FILE=os.path.join(sp_dir, "source-accel.json"),
                INDEX_FILE=os.path.join(sp_dir, "APPS.md"),
                ICON_DIR=os.path.join(sp_dir, "icons"),
                META_CACHE=os.path.join(sp_dir, "meta-cache.json"),
                SPEED_CACHE=os.path.join(sp_dir, "speed-cache.json"),
                SPEED_BYTES="1000000", SPEED_MAX_SECONDS="3", SPEED_SKIP="0", SPEED_SAMPLES="1")
    Handler.proxy_rate = 100_000
    r4 = subprocess.run([sys.executable, SCRIPT], env=env3, capture_output=True, text=True, timeout=300)
    assert r4.returncode == 0, r4.stderr[-1500:]
    _sc = json.load(open(os.path.join(sp_dir, "speed-cache.json"), encoding="utf-8"))
    _key = next(iter(_sc))
    assert _sc[_key]["pick"] == "direct", _sc
    _sa = json.load(open(os.path.join(sp_dir, "source-accel.json"), encoding="utf-8"))
    _sd = json.load(open(os.path.join(sp_dir, "source.json"), encoding="utf-8"))
    assert _sa["apps"][0]["versions"][0]["downloadURL"] == _sd["apps"][0]["versions"][0]["downloadURL"], \
        "直连更快时，加速源里这个 app 的下载链接应保持直连"
    Handler.proxy_rate = 0

    print("\n✅ 全部断言通过：9 个 app、版本/权限/通道/源图标/软件名/应用图标/跳过原因/认证头范围/图标缓存命中、ipalinks 自动排序、加速版源、测速选路均符合预期")
    shutil.rmtree(outdir, ignore_errors=True)
    srv.shutdown()

if __name__ == "__main__":
    main()
