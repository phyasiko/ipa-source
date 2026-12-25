# 给下一个维护者（含 AI 助手）的交接文档

> 这份文件的目的：换个对话、换个模型、甚至换一个 AI 软件，读它就能接着干，不用重读全部历史。
> 先读本文件，再读 `README.md`（面向用户的使用说明），需要改代码时读 `scripts/build_source.py` 顶部注释。

---

## 0. 一句话说清这个仓库

`phyasiko/ipa-source` 是一个**个人 IPA 软件源**（SideStore / AltStore / LCSign 可添加）。
仓库里**不放 IPA 文件**，只放索引：GitHub Action 每天读 `ipalinks.txt` 里的上游项目，从其 Release 里挑最新 `.ipa`，用 HTTP `Range` 只读 IPA 的 `Info.plist` 拿到版本/包名/权限/图标，生成：

- `source.json`（直连源）
- `source-accel.json`（加速源，链接套 `https://gh-proxy.com/` 前缀）
- `APPS.md`（人看的索引 + 本次抓取状态）
- `icons/*.png` + `meta-cache.json`（App 图标和解析缓存）

仓库 `main` 分支的 raw 地址就是源地址：
`https://raw.githubusercontent.com/phyasiko/ipa-source/main/source.json`

---

## 1. 文件地图

| 路径 | 作用 | 谁改 |
|---|---|---|
| `ipalinks.txt` | 软件清单。加/删项目只改它（一行一个 GitHub 链接，空行分隔） | 用户手改；Action 会自动按项目名 A→Z 重排并加 `# 项目名` 备注 |
| `inbox.txt` | 收件箱（快捷指令/任何方式**覆盖**写入，语法同 `ipalinks.txt`）。Action 把它并入 `ipalinks.txt` 后清空（文件保留，内容为空） | 用户/快捷指令覆盖写；Action 读后清空 |
| `scripts/build_source.py` | 生成器（唯一的核心代码，约 1160 行） | 维护者 |
| `scripts/test_local.py` | 本地自测：起假 GitHub API + 假 IPA（支持 Range），跑全流程并断言 | 改代码后必跑 |
| `scripts/make_shortcut.py` | 生成 `放纸源快捷添加.shortcut`（未签名 binary plist）。改完要用签名服务转 AEA1 才能导入 | 维护者 |
| `放纸源快捷添加.shortcut` | **已签名（AEA1）**的 iOS 快捷指令：问链接 → GET inbox.txt 取 sha → Base64 → PUT 覆盖 inbox.txt | 由脚本生成后签名，勿手改 |
| `.github/workflows/source.yml` | Action：定时 06:00（北京时间）/ push 触发 / 手动触发；跑脚本并提交生成物 | 维护者 |
| `icon.png` | **源**图标（源列表里那个），`?v=` 自动带内容哈希 | 用户可换图 |
| `README.md` | 面向用户的说明（添加地址、语法、图标规则、常见问题） | 写给人看 |
| `source.json` / `source-accel.json` / `APPS.md` | 线上生成物，**不要手改**，由 Action 写 | 自动 |
| `meta-cache.json` | 解析缓存：`assets[downloadURL] = {bundle_id, version, build, name, min_os, permissions, icon}`；`icons = [文件名]` | 自动 |
| `icons/` | App 图标，`<bundleId>.png` | 自动 |

`.gitignore` 只有 `__pycache__/` 和 `*.pyc`。

---

## 2. 数据流（按顺序）

```
ipalinks.txt            inbox.txt（快捷指令覆盖写入，可空）
       \                 /
        └─ main() 开头：若 inbox.txt 非空 → 把它的行追加到 ipalinks.txt 末尾，然后清空 inbox.txt（文件保留）
  └─ normalize_links_text()   重排：按 repo 名 A→Z，每条前加 `# 项目名`，去重（幂等）
  └─ parse_apps()             解析成 Entry 列表（owner/repo、行尾关键词、tag、beta、行级错误）
  └─ build()                  逐条 resolve()；同 bundleIdentifier 只留版本高的
        └─ latest_release()   选 Release：默认最新正式版；`# beta` 取预发布版（没有就退回正式版）
        └─ pick_asset()       选资产：多 .ipa 用行尾关键词子串过滤；不写关键词且有多个 → 跳过并提示
        └─ _meta_for_asset()  缓存命中且图标文件还在 → 不碰 IPA；否则 parse_ipa_metadata()
              └─ RemoteZip     HTTP Range 只读 zip：HEAD 取长度 → 尾 128KB 找 EOCD → 解析中央目录
                               → 主 .app/Info.plist（排除 PlugIns/Watch/Extensions）→ zlib 解压 → plistlib
                               → app_icon() 从主 .app 根目录取一张小 PNG
              └─ extract_permissions()  NS*UsageDescription → PermissionType
        └─ 拼成 app 卡片（name/bundleIdentifier/developerName/iconURL/versions…）
  └─ render()                 返回 (直连源 dict, APPS.md 文本)
  └─ accel_source()           深拷贝直连源，改 name/identifier，所有 URL 套 ACCEL_PREFIX
  └─ main()                   写 4 个文件 + 图标 + meta-cache；DRY_RUN=1 只打印不写盘
                               （inbox.txt 非空时先并入 ipalinks.txt 再清空 inbox.txt）
```

### 关键约定（改代码前必读）

- **方案 A 纯索引**：绝不把 IPA 转存进仓库。`downloadURL` 直接指上游 Release 资产链接。
- **软件名只取 IPA 里的 `CFBundleDisplayName`（无则 `CFBundleName`）**。行尾写的 `关键字.ipa` 只是资产过滤词，不是名字。
- 每个项目只出一张卡片、只放一个版本（最新）。
- `source.json` 的源字段：`name / identifier / subtitle / description / iconURL / sourceIcon / sourceicon / tintColor / website / version / apps`。
  - 三个图标键**都要写**：SideStore/AltStore 读 `iconURL`；LCSign 系读 `sourceIcon`，且部分源（如青枫）用全小写 `sourceicon`。JSON 键区分大小写。
- 每个源字段都带 `?v=<sha256 前 8 位>` 绕缓存（换图或换图标就变）。
- **加速版**由直连源 `deepcopy` 派生，`identifier` 加 `.accel`，**名字（`name` / `subtitle`）与直连版完全一致**（2026-12-25 按用户要求改的），两个源靠 `identifier` 区分、可同时添加。
  `accel_url()` 只给 `raw.githubusercontent.com/...` 和 `github.com/...`（Release 资产）套前缀；**不碰** `github.com/<owner>.png` 头像（实测 gh-proxy 代理它会 404）。`ACCEL_PREFIX` 设空串即关闭加速版。
- **认证头只发 api.github.com**（`_auth_headers`）：Release 资产链接会 302 到对象存储签名 URL，把 `Authorization` 带过去会变 401。

---

## 3. 当前状态（截至 2026-12-25）

- 线上 `source.json` 收录 **7 个 app**：Erosion-CN、Fanqie-novel-Downloader（`com.pofl.fanqienoveldownloader`）、HotCards、iReloc、PiliPlus（`com.example.piliplus`）、Regram-ios（`Reza.ipa` → `app.swiftgram.ios`）、WQManager（`mumu.pduola.WQManager`）。
- **本轮（2026-12-25 下午）改动**：
  - `parse_apps` / `pick_asset` 支持行尾多关键词 + `-词` 排除语法（`keyword_parts()`）；`ytkace` 那行改成 `YouTube -iOS16` → 只取 `…YouTube_21.51.1.ipa`，**第 8 个 app 现在是 YouTube 21.51.1**（dry run 验证：8 条全成功、0 跳过）。下次版本号变了也照样匹配。
  - 新增 `inbox.txt` 收件箱（根目录，现为空文件）：快捷指令覆盖写入 → `main()` 开头把它并入 `ipalinks.txt` 后清空（文件保留）。workflow `paths` 加 `inbox.txt`，`git add` 也带它。
  - 测试：`test_local.py` 加 `demo/ytkace`（两个 IPA 同名前缀）+ 排除关键字断言 + inbox 端到端断言（合并/清空/空收件箱不再合并），断言文案改为 10 个 app。
  - 文档：`README.md` 补「用快捷指令添加」与排除语法，`ipalinks.txt` 头部加 2b 用法，本文件同步。
  - 待推送（推送前 Action 还是 8 条里的旧状态：ytkace 被跳过）→ 推完 Action 重跑后线上应是 8 个 app、`icons/` 8 个 PNG。
- `icons/` 有 7 个 PNG，与 7 个 app 一一对应；`meta-cache.json` 有 7 个 assets、7 个 icons。
- 本轮（2026-12-25 凌晨）已完成并验证（本地自测全过 + 真实 `DRY_RUN=1` 与线上 `apps` 相等）的改动：
  - `scripts/build_source.py`：`render()` 现在返回 `(dict, str)`，`main()` 里再 `json.dumps`；加速版直接 `accel_source(source)` 不再「序列化→反序列化」绕一圈；删掉只剩一个调用者的 `_source_dict`（内联进 `render`）；删掉没用到的 `field` import。
  - `.github/workflows/source.yml`：`paths` 补 `icon.jpg` / `icon.jpeg` / `icon.webp`（之前只监听 `icon.png`，换 jpg 图标不会触发 Action）。
  - 删除 `lcsign-test-a.json`、`lcsign-test-b.json`（LCSign 源图标对照测试源，已完成使命，无引用）。
  - 新增本文件 `HANDOVER.md`。
  - 以上已于 2026-12-25 提交并推送（提交 `275ee55`）；推送触发 Action run 20 成功，线上核对通过：直连源 7 个 app、加速源 7 个 app 的 `downloadURL`/`iconURL` 全为 `https://gh-proxy.com/` 前缀（无例外）、`APPS.md` 跳过 1 条（ytkace）。

---

## 4. 验证怎么做（改完必须跑）

```bash
# 1) 本地自测（不联网，起假 API + 假 IPA，约 1 秒）
python3 scripts/test_local.py
# 期望最后一行：✅ 全部断言通过：10 个 app、版本/权限/通道/源图标/软件名/应用图标/跳过原因/认证头范围/图标缓存命中、ipalinks 自动排序、加速版源、inbox 收件箱均符合预期

# 2) 真实数据 dry run（不写仓库文件，只打印）
GH_TOKEN=<PAT> DRY_RUN=1 python3 scripts/build_source.py
# 期望：ipalinks.txt 解析出 8 条 / 成功 8 条（ytkace 已用 `YouTube -iOS16` 排除语法收进来）
```

真实 dry run 后可以对比线上产物是否一致：
`curl -s https://raw.githubusercontent.com/phyasiko/ipa-source/main/source.json` 与 dry run 的 `source.json` 段里 `apps` 相等（`apps equal: True`）。

**规则：没跑过真实产物验证，不要宣称「修好了」。** 自测通过 ≠ 线上通过（例如测试里假 PNG，真实 IPA 的图标命名可能不一样）。

---

## 5. 踩过的坑（改之前再读一遍，别踩第二次）

| 症状 | 根因 | 修法 / 现状 |
|---|---|---|
| 下载 IPA 401 | urllib 跟随 302 把 `Authorization` 带到了对象存储签名 URL | `_auth_headers` 只给 `api.github.com` 发 token |
| LCSign 显示不了源图标 | 它读 `sourceIcon`，而有的源写全小写 `sourceicon` | `source.json` 三个键都写；已用两个测试源验证过（测试源已删） |
| 换源图标后客户端还是旧图 | raw CDN max-age=300 + 客户端缓存 | URL 带 `?v=<内容哈希>` |
| 某 App 图标取不到（如 Reza） | plist 写 `RGCatFluffyMint60x60`，包里文件叫 `RGCatFluffyMint60x60@2x.png` | `_icon_stem` 归一化：去扩展名、去 `@2x`/`~ipad` 后再比 |
| 图标取成 iPad 变体 | 多个候选时 iPad 图分数也高 | `_icon_score` 里 `~ipad` 降权一半；分数 = 尺寸 × 缩放 |
| 图标取成 UI 素材 | 包里 `ic_*`、`tab_icon` 之类名字也带 icon | `_is_ui_asset` 剔除 |
| 中文 repo 名在 `# 注释` 里变 `%E4...` 乱码 | GitHub 链接里 repo 名是百分号编码 | `normalize_links_text` 里 `urllib.parse.unquote` |
| 换 `icon.jpg` 不触发 Action | workflow `paths` 只列了 `icon.png` | 本轮已补齐 jpg/jpeg/webp |
| 关键字写「YouTube_21.51.1」下个版本失效 | 版本号写进了关键字 | 用 `-词` 排除语法（`YouTube -iOS16`），不是写版本号 |
| 排除语法把 `releases/download/<tag>/X.ipa` 行的 keyword 覆盖成空 | 新代码无条件 `keyword = " ".join(parts)` | 改成 `if parts: keyword = ...`，链接自带的关键词优先 |
| gh-proxy 加速后头像 404 | gh-proxy 不代理 `github.com/<owner>.png` | `accel_url` 跳过头像地址 |
| Action 里 403/429 | API 限流或 CDN 瞬时错误 | `_jget` / `_get_range` / `_get_head` 退避重试 3 次 |
| Action 自己触发自己死循环 | 机器人提交触发 push 事件 | 提交信息带 `[skip ci]` |

---

## 6. 这次为什么这么改（工程原则）

本轮加载并遵循了 **pstack**（工程原则系统，上游 `github.com/cursor/plugins/tree/main/pstack`）。
当时在沙箱里的路径：`/root/.workbuddy/skills/pstack/SKILL.md` → 主入口 `skills/poteto-mode/SKILL.md` → 每条原则是 `skills/principle-<kebab>/SKILL.md`。
（若路径不存在，直接在网上找 pstack 的同名原则读，或按下面的原则名执行。）

本轮实际读过 leaf 并用于决策的原则，以及它们改变了哪个选择：

| 原则 | 它改变了什么选择 |
|---|---|
| **Prove It Works** | 每步改完都跑 `test_local.py` + 真实 `DRY_RUN=1`，并比对线上 `source.json` 的 `apps` 完全相等；不靠「编译通过/看起来对」。 |
| **Subtract Before You Add** | 先减后加：删除 `lcsign-test-a.json` / `lcsign-test-b.json` 两个完成使命的测试源，再动结构。 |
| **Minimize Reader Load** | `_source_dict` 只有一个调用者 → 内联进 `render()` 并删除；`render()` 直接返回 dict，让加速版由同一对象派生，少一次序列化/反序列化、少一处格式假设。 |
| **Encode Lessons in Structure** | 规则写进脚本注释/docstring + 自测断言（如 `accel_url` 幂等、认证头范围、图标命名规则），不只写进对话或 README。 |
| **Laziness Protocol** | 最小改动：不新加抽象层，不重写模块，只改必须改的地方（`render` 签名、workflow paths）。 |

写交接文件本身就是「把上下文编码进结构」的延伸：对话会丢，文件不会。

用户对本对话的其他硬性要求：

- **PAT 不要删**：`/tmp/gh_token`（`chmod 600`，约 93 字节）中有用户提供的 GitHub PAT，**本对话里保留**，用于推送；用完不要 `rm`。
- 推送或构建 Action 这类对外动作，**先有用户明确指令**再做（pstack 默认流程在这里让位于用户规则）。
- 对 token 消耗敏感：别重复读大文件，别把长输出贴进回复。
- 用户对「AI 痕迹」敏感：不要在代码/提交/文档里写「我是 AI」「由助手生成」之类的自称或客套话；说明文字用面向读者的第二人称「你」。

---

## 7. 本轮改动记录（已完成，留档）

2026-12-25 已提交 `275ee55` 并推送，Action run 20 成功（`b117901` 为它随后的自动提交）。如需确认线上状态，按下面两步即可：

```bash
# 看最近一次 Action
curl -s -H "Authorization: Bearer $(cat /tmp/gh_token)" \
  "https://api.github.com/repos/phyasiko/ipa-source/actions/workflows/source.yml/runs?per_page=1" \
  | python3 -c "import sys,json; r=json.load(sys.stdin)['workflow_runs'][0]; print(r['run_number'], r['status'], r['conclusion'])"

# 核对线上产物（直连 7 app / 加速版链接全走 gh-proxy）
curl -s https://raw.githubusercontent.com/phyasiko/ipa-source/main/source.json | python3 -c "import sys,json; print(len(json.load(sys.stdin)['apps']))"
```

如果以后改动了需要推送：**用户明确同意后**再执行 `git push "https://x-access-token:$(cat /tmp/gh_token)@github.com/phyasiko/ipa-source.git" main`（PAT 在 `/tmp/gh_token`，用完别删文件）。

---

## 8. 常见维护任务怎么下手

- **加一个项目**：在 `ipalinks.txt` 往下追加一行 `https://github.com/owner/repo`（多 `.ipa` 就在行尾写 `关键字.ipa` 或 `含词 -排除词`，要预发布加 `# beta`）。保存到 `main` 即自动触发 Action。不用自己排序，Action 会重排。
- **用快捷指令加项目（不动 GitHub 网页）**：用 iPhone 导入 `放纸源快捷添加.shortcut`（已签名 AEA1；导入问一次 GitHub PAT），以后每次运行粘「链接 + 自定义项」就行。它把内容**覆盖**写入 `inbox.txt`（语法同 `ipalinks.txt`）；Action 一跑就把 inbox 并入 `ipalinks.txt` 后清空 inbox（文件保留）。workflow 的 `paths` 已加 `inbox.txt`，所以 push 即触发。要改快捷指令：改 `scripts/make_shortcut.py` → 生成 → 签名（`curl --form 'file=@x.shortcut' https://sign.shortcuty.app/api/v1/sign`，文件头应为 `AEA1`）。
- **删一个项目**：从 `ipalinks.txt` 删掉那一行（连同上面的 `# 项目名` 注释）。下次 Action 会把它从 `source.json` 和 `icons/` 里清掉（`_write_icons` 只清理上次自己写过的）。
- **换源图标**：替换仓库根目录的 `icon.png`（或 `icon.jpg` 等）。
- **换加速前缀 / 关闭加速版**：改 `scripts/build_source.py` 里 `ACCEL_PREFIX` 的默认值，或在 workflow 的 env 里设 `ACCEL_PREFIX`（空串关闭）。
- **改源名称 / 标识**：环境变量 `SOURCE_NAME`、`SOURCE_ID`、`SOURCE_SUBTITLE`（workflow 里注释了示例）。
- **本地调试**：`DRY_RUN=1` 只打印不写盘；`GH_TOKEN` 不设也能跑（匿名，API 限额低）。

---

## 9. 已知限制（不是 bug，别费劲修）

- 图标只能读 `Assets.car` 里解不出的编译资源时，会回退到作者头像（`https://github.com/<owner>.png?size=256`）。
- 私有仓库、需要登录的源读不到（脚本不做鉴权下载）。
- zip 解析只支持 store（0）和 deflate（8）两种压缩方式，加密包不支持。
- Action 用 `GITHUB_TOKEN`，同仓库 API 限额 1000 次/小时；项目多了要关注限额。
- `meta-cache.json` 是「按 downloadURL 缓存」，上游改了同名资产但不换链接（极少见）不会重新解析。
