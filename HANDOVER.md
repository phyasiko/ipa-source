# 给下一个维护者（含 AI 助手）的交接文档

> 这份文件的目的：换个对话、换个模型、甚至换一个 AI 软件，读它就能接着干，不用重读全部历史。
> 先读本文件，再读 `README.md`（面向用户的使用说明），需要改代码时读 `scripts/build_source.py` 顶部注释。

---

## 0. 一句话说清这个仓库

`phyasiko/ipa-source` 是一个**个人 IPA 软件源**（SideStore / AltStore / LCSign 可添加）。
仓库里**不放 IPA 文件**，只放索引：GitHub Action 每天读 `ipalinks.txt` 里的上游项目，从其 Release 里挑最新 `.ipa`，用 HTTP `Range` 只读 IPA 的 `Info.plist` 拿到版本/包名/权限/图标，生成：

- `source.json`（直连源）
- `source-accel.json`（加速源，链接套 `https://gh-proxy.com/` 前缀）
- `Report.md`（人看的索引 + 本次抓取状态）
- `icons/*.png` + `meta-cache.json`（App 图标和解析缓存）

仓库 `main` 分支的 raw 地址就是源地址：
`https://raw.githubusercontent.com/phyasiko/ipa-source/main/source.json`

---

## 1. 文件地图

| 路径 | 作用 | 谁改 |
|---|---|---|
| `ipalinks.txt` | 软件清单。加/删项目只改它（一行一个 GitHub 链接，空行分隔） | 用户手改；Action 会自动按项目名 A→Z 重排并加 `# 项目名` 备注 |
| `inbox.txt` | 收件箱：`快捷指令 dispatch` 由 workflow 写进来，或人工在网页上写。两种行：链接（语法同 `ipalinks.txt`）/ `删除 应用名`（可混在同一条里）。**一条 dispatch = 一条条目（整段文本）**，Action 每次只处理一条，处理完清空（文件保留，内容为空） | 用户手改；workflow 写入；Action 清空 |
| `inbox.queue/` | 排队目录（**要入 git**，跨 run 传递）：`inbox.txt` 已有内容（上一条还没被处理）又来了新一条 → 新来的排进队尾 `inbox.queue/NNNNNN.txt`（编号越小越先，先进先出）。Action 消费完当前条会把队首补回 `inbox.txt` | workflow 写入；Action 消费 |
| `scripts/inbox_queue.py` | 收件箱队列（先进先出）的唯一实现：`push / take / promote / pending / clear`。workflow 调 `push`、`pending`；生成器 import 同一份 | 维护者 |
| `scripts/build_source.py` | 生成器（核心代码，约 1500 行） | 维护者 |
| `scripts/test_local.py` | 本地自测：起假 GitHub API + 假 IPA（支持 Range），跑全流程并断言 | 改代码后必跑 |
| `scripts/make_shortcut.py` | 生成 `scripts/放纸源·更新.shortcut`（未签名 binary plist）。改完要用签名服务转 AEA1 才能导入 | 维护者 |
| `scripts/放纸源·更新.shortcut` | **已签名（AEA1）**的 iOS 快捷指令：问一段文字（链接行 = 加，`删除 名字` 行 = 删，可混写）→ 一次 `POST /dispatches` → 显示「已推送」 | 由脚本生成后签名，勿手改 |
| `.github/workflows/source.yml` | Action：定时 06:00（北京时间）/ push 触发 / 手动触发；跑脚本并提交生成物 | 维护者 |
| `icon.png` | **源**图标（源列表里那个），`?v=` 自动带内容哈希 | 用户可换图 |
| `README.md` | 面向用户的说明（添加地址、语法、图标规则、常见问题） | 写给人看 |
| `source.json` / `source-accel.json` / `Report.md` | 线上生成物，**不要手改**，由 Action 写 | 自动 |
| `meta-cache.json` | 解析缓存：`assets[downloadURL] = {bundle_id, version, name, min_os, permissions, icon}`；`icons = [文件名]` | 自动 |
| `icons/` | App 图标，`<bundleId>.png` | 自动 |

`.gitignore` 只有 `__pycache__/` 和 `*.pyc`。

---

## 2. 数据流（按顺序）

```
ipalinks.txt            inbox.txt（可空；来源：快捷指令 dispatch → workflow `inbox_queue.py push` / 人工网页编辑）
       \                 /          inbox.queue/*.txt（排队；同上写入）
        └─ main() 开头：inbox_queue.take()（inbox.txt，空则队首）；按行分两类：
                        · 链接行 → 先 build 验证能取到 IPA；只有 ok 的才并入 ipalinks.txt，
                                   失败的只写 Report.md 提示「➕ 未加入 ipalinks.txt」，不落清单
                        · `删除 名字` → 先 build（缓存）拿软件名，按 名字 匹配要删的 Entry，从 ipalinks.txt 真删
           然后 inbox_queue.clear()；inbox_queue.promote() 把队首搬进 inbox.txt（提交变化触发下一轮）
  └─ normalize_links_text()   重排：按 repo 名 A→Z，每条前加 `# 项目名`，去重（幂等）
  └─ parse_apps()             解析成 Entry 列表（owner/repo、行尾关键词、tag、beta、行级错误）
  └─ build()                  并发（ThreadPoolExecutor，最多 8 路）逐条 resolve()；同 bundleIdentifier 只留版本高的
        └─ release_candidates() 列候选 Release：默认正式版；`# beta` 预发布在前（没有就退回正式版）
        └─ choose_asset()     选资产：该版本没有 .ipa 就往更旧的版本找（如 dsh-Go 取 v2.3.0）；
                              关键字不匹配 / 多个 .ipa 没指定 → 就地跳过并提示（不往回翻）
        └─ _meta_for_asset()  缓存命中且图标文件还在 → 不碰 IPA；否则 parse_ipa_metadata()
              └─ RemoteZip     HTTP Range 只读 zip：HEAD 取长度 → 尾 128KB 找 EOCD → 解析中央目录
                               → 主 .app/Info.plist（排除 PlugIns/Watch/Extensions）→ zlib 解压 → plistlib
                               → app_icon() 从主 .app 根目录取一张小 PNG
              └─ _repo_icon()     IPA 内无散图（如图标编进 Assets.car）→ 仓库文件树找 appicon.png 正方形图兜底
              └─ extract_permissions()  NS*UsageDescription → PermissionType
        └─ 拼成 app 卡片（name/bundleIdentifier/developerName/iconURL/versions…）
  └─ render()                 返回 (直连源 dict, Report.md 文本)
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

## 3. 当前状态（截至 2026-12-25 下午，最终版）

- **2026-12-29 报告更名与精简**：`APPS.md` 更名为 `Report.md`；`build_source.py` 默认 `INDEX_FILE=Report.md`，workflow 提交 `Report.md`（`git rm --ignore-unmatch --cached APPS.md` 兜底删除旧名），报告结构为「标题 + 一行统计（收录 / 新增 / 更新 / 移除 / 跳过）→ ⚠️ 未进源 → 本次变化 → 收录清单（软件 / Bundle ID / 版本 / 最低 iOS / 大小 / 通道 / 资产）→ 备注」，移除重复的添加说明与「与上一版相同」计数，不再输出直连/加速源链接；备注只在条目新增或更新那一轮出现一次（此前每轮重复打印回退提示）；`make_shortcut.py` 的完成文案同步改为 Report.md（已签名快捷指令需重新生成并签名才会更新提示）。
- **2026-12-29 修复 run 96 提交步骤失败**：workflow 仍 `git add ... APPS.md` 导致 `fatal: pathspec 'APPS.md' did not match any files`（APPS.md 已删除），改为只 add `Report.md` 并用 `git rm --ignore-unmatch --cached APPS.md` 兜底。

- 线上 `source.json` 收录 **11 个 app**：3uFPSync-iOS（1.0.6 —— 最新版 v1.0.7 没有 .ipa，回退）、Build Bash、Cloudflare Best IP、DSH Go（2.3.0 —— 最新版 v2.3.3 没有 .ipa，回退到 v2.3.0）、Erosion-CN、Facet、Fanqie-novel-Downloader、HotCards、PiliPlus、Reza（`app.swiftgram.ios`）、WQManager；`icons/` 随收录数自动增减。
- **2026-12-26 bugfix（ipalinks 增删落盘 + 无效新增拦截 + 仓库图标兜底）**：
  - `main()` 改为「先验证、后写回 `ipalinks.txt`」：删除从 ipalinks.txt 真删（近似名字编辑距离 ≤1，≥4 字符时，如 `cilicili` → `cilicil`，并在 Report.md 说明删了谁）；新增链接先 `build` 验证能取到 IPA，失败只在 Report.md 写「➕ 未加入 ipalinks.txt `<行>`：<原因>」，不再把无效行留在清单里反复报错；同一 repo 换写法会替换旧行。
  - `_repo_icon()`：IPA 内无散图图标（如 CloudflareBestIP 把图标编进 `Assets.car`）时，查 GitHub 仓库文件树找 `appicon.png` 等正方形位图存进 `icons/`，仍拿不到才回退作者头像；结果记入 `meta-cache.json`。
  - 自测新增：无效新增不落 ipalinks、近似删除、仓库图标兜底；`GITHUB_RAW_BASE` 环境变量供本地假服务测试。
  - 线上实测（`727d94b`，run 65）：Cloudflare Best IP 拿到 512×512 仓库图标 `icons/com.sinspired.cloudflarebestip.png`；run 66 一条混写 dispatch（`https://github.com/phyasiko/__no_such_repo_xyz__` + `删除 3uFPSync-iO`）→ 404 链接未落 ipalinks、`3uFPSync-iO` 近似删掉真链接并在 Report.md 写明；run 67/68 复原并清理测试痕迹，最终 11 个 app / 跳过 0 / 图标 11 个。
- **2026-12-25 下午 收尾（最终版）**：
  - dsh-Go：最新版没有 .ipa 不再整条跳过 —— `release_candidates()` 列候选、`choose_asset()` 往回找最近一个带 .ipa 的版本（dsh-Go → v2.3.0），Report.md 备注写明「最新版 v2.3.3 没有 .ipa，已回退到 v2.3.0」；关键字不匹配 / 多个 .ipa 没指定仍就地报错，不往回翻。
  - 去冗余：删 `usage_descriptions` / `build` 字段与 `Info.tag` / `Info.date`；`_get_range` / `_get_head` 的重复重试合并进 `_http()`；`parse_apps` 关键词解析、`_looks_like_app_icon` 简化；`latest_release()` 并入 `release_candidates()`。
  - 提取 `scripts/inbox_queue.py`：队列规则（push/take/promote/pending/clear）一处实现；workflow 的「写入收件箱」不再内嵌 Python（改 `python3 scripts/inbox_queue.py push`），提交步骤的积压计数也用 `pending`。
  - 加速：`build()` 并发 resolve（最多 8 路）；`RemoteZip.read_file()` 一次 Range 读完 local 头+数据（原 2 次）；`release_candidates` / `_repo_desc` 进程内 `lru_cache`（删除后二次 build 不再重复打 API）；workflow `push.paths` 改 `scripts/**`。
  - 验证：`test_local.py` 全绿（11 个 app 断言 + 回退 + 队列 `push`/`pending` CLI）；推送后 Action 成功，线上 10 个 app、跳过 0。
- **2026-12-25 中午 的改动（留档）**：
  - `Report.md` 改成「运行结果报告」：统计行 → ⚠️ 需要处理（顶部）→ 本次变化（🆕/🔁/🗑）→ 本轮收录表格 → 备注 → 添加地址；`_load_prev_versions()` 返回 `{bundleId: (version, name)}`，🗑 行能写软件名。
  - 收件箱 `删除 名字` 指令（`_DELETE_LINE_RE` / `_delete_hits`）：软件名 / repo / bundle id / owner/repo 精确匹配（忽略大小写），否则子串（≥3 字符）；多个命中全删并写提示；找不到写 `⚠️ 没找到要删除的「…」`。
  - 触发 `repository_dispatch`（`types: [shortcut]`）；快捷指令合并成一个 `放纸源·更新.shortcut`（5 个动作、一次 POST，输入里可混写链接行与 `删除 名字` 行）；旧的 添加/删除 两个已删。
  - `inbox.queue/` 先进先出（**要入 git**），队列有积压时提交不带 `[skip ci]`，清空后带。
  - 并发：写入前先 `git pull --rebase` 再决定写 inbox 还是队列；`git push` 被拒时 `git fetch` + `git pull --rebase -X ours` 重试（最多 3 次）；`inbox.queue` 不存在时不 `git add`（避免 pathspec 错）。
- 凭据只放在本机环境变量（如 `GH_TOKEN`）或 CI Secrets 中，禁止写进仓库文件、脚本、文档或提交信息；曾在文档里出现过的 PAT 位置一律视为已泄露，应到 GitHub Settings 撤销并轮换。推送用 `git push "https://x-access-token:${GH_TOKEN}@github.com/phyasiko/ipa-source.git" main`。

---

## 4. 验证怎么做（改完必须跑）

```bash
# 1) 本地自测（不联网，起假 API + 假 IPA，约 1–2 秒）
python3 scripts/test_local.py
# 期望最后一行：✅ 全部断言通过：11 个 app、…、inbox 收件箱（加/删/混写/队列/找不到提示）、Report.md 运行结果均符合预期

# 2) 真实数据 dry run（不写仓库文件，只打印）
GH_TOKEN=<PAT> DRY_RUN=1 python3 scripts/build_source.py
# 期望：ipalinks.txt 全部解析成功、跳过 0 条（个别项目最新版无 .ipa 时按设计回退到旧版）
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
| 快捷指令加一个链接要等很久 | 先 GET inbox.txt 取 sha 再 PUT，最后把整段 JSON 响应显示出来 | 改 `repository_dispatch`：一次 POST 204 返回，末步只显示两行短文案 |
| `.shortcut` 里嵌套 JSON 字典（`client_payload`）导入后是空的 | 嵌套字典 `WFValue` 要套**两层** `WFDictionaryFieldValue`（`WFItemType=1`） | 用 cherri 编译对照过结构（`WFValue.Value = {Value:{WFDictionaryFieldValueItems}, WFSerializationType}`） |
| 未签名的 `.shortcut` iOS 15+ 导不进去 | 系统只认 AEA1 签名容器 | 用 `https://sign.shortcuty.app/api/v1/sign` 签，回读文件头为 `AEA1` |
| 导入问题填的 PAT 没写进对的动作 | `WFWorkflowImportQuestions.ActionIndex` 是 `WFWorkflowActions` 的下标（注释动作占了 0） | 脚本里 `PAT_ACTION_INDEX = 1`；签名后回读校验过指向 `gettext` |
| 删除按「应用名」怎么才能删掉 | 用户嘴里的是软件名（YouTube/Reza），链接里是 repo 名（ytkace/Regram-ios）；也可能拼错一两个字符 | 先精确匹配 name/repo/bundleId/owner-repo，再近似（编辑距离 ≤1，≥4 字符），最后子串（≥3 字符）|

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

- **凭据不落盘**：PAT 只通过本机环境变量 `GH_TOKEN` 传入，不要写入仓库内的任何文件、脚本、文档或项目资产；用过的 PAT 应定期到 GitHub Settings 轮换。
- 推送或构建 Action 这类对外动作，**先有用户明确指令**再做（pstack 默认流程在这里让位于用户规则）。
- 对 token 消耗敏感：别重复读大文件，别把长输出贴进回复。
- 用户对「AI 痕迹」敏感：不要在代码/提交/文档里写「我是 AI」「由助手生成」之类的自称或客套话；说明文字用面向读者的第二人称「你」。

---

## 7. 本轮改动记录（已完成，留档）

2026-12-25 已提交 `275ee55` 并推送，Action run 20 成功（`b117901` 为它随后的自动提交）。如需确认线上状态，按下面两步即可：

```bash
# 看最近一次 Action
curl -s -H "Authorization: Bearer ${GH_TOKEN}" \
  "https://api.github.com/repos/phyasiko/ipa-source/actions/workflows/source.yml/runs?per_page=1" \
  | python3 -c "import sys,json; r=json.load(sys.stdin)['workflow_runs'][0]; print(r['run_number'], r['status'], r['conclusion'])"

# 核对线上产物（直连源的 app 数量）
curl -s https://raw.githubusercontent.com/phyasiko/ipa-source/main/source.json | python3 -c "import sys,json; print(len(json.load(sys.stdin)['apps']))"
```

如果以后改动了需要推送：**用户明确同意后**再执行 `git push "https://x-access-token:${GH_TOKEN}@github.com/phyasiko/ipa-source.git" main`（`GH_TOKEN` 只从环境变量读取，不要写进任何文件）。

---

## 8. 常见维护任务怎么下手

- **加一个项目**：在 `ipalinks.txt` 往下追加一行 `https://github.com/owner/repo`（多 `.ipa` 就在行尾写 `关键字.ipa` 或 `含词 -排除词`，要预发布加 `# beta`）。保存到 `main` 即自动触发 Action。不用自己排序，Action 会重排。
- **用快捷指令加 / 删项目（不动 GitHub 网页）**：用 iPhone 导入 `scripts/放纸源·更新.shortcut`（已签名 AEA1；导入问一次 GitHub PAT）。它只发**一次** `POST /repos/phyasiko/ipa-source/dispatches`（`repository_dispatch`，204，`client_payload = {text}`，`text` 就是整段输入，按行区分链接 / `删除 名字`），workflow 的「写入收件箱」步骤把它写进 `inbox.txt`（inbox 非空 → 新内容排到 `inbox.queue/` 队尾，先进先出），后续与手工改 inbox 同路。要改快捷指令：改 `scripts/make_shortcut.py` → `python3 scripts/make_shortcut.py scripts` → 签名（`curl --form 'file=@x.shortcut' https://sign.shortcuty.app/api/v1/sign`，文件头应为 `AEA1`，读完能回读 5 个动作）。
- **删一个项目**：从 `ipalinks.txt` 删掉那一行（连同上面的 `# 项目名` 注释）。下次 Action 会把它从 `source.json` 和 `icons/` 里清掉（`_write_icons` 只清理上次自己写过的）。
- **换源图标**：替换仓库根目录的 `icon.png`（或 `icon.jpg` 等）。
- **换加速前缀 / 关闭加速版**：改 `scripts/build_source.py` 里 `ACCEL_PREFIX` 的默认值，或在 workflow 的 env 里设 `ACCEL_PREFIX`（空串关闭）。
- **改源名称 / 标识**：环境变量 `SOURCE_NAME`、`SOURCE_ID`、`SOURCE_SUBTITLE`（workflow 里注释了示例）。
- **本地调试**：`DRY_RUN=1` 只打印不写盘；`GH_TOKEN` 不设也能跑（匿名，API 限额低）。

---

## 9. 已知限制（不是 bug，别费劲修）

- 图标编进 `Assets.car` 且仓库里也找不到 `appicon.png` 这类位图时，才回退到作者头像（`https://github.com/<owner>.png?size=256`）。
- 私有仓库、需要登录的源读不到（脚本不做鉴权下载）。
- zip 解析只支持 store（0）和 deflate（8）两种压缩方式，加密包不支持。
- Action 用 `GITHUB_TOKEN`，同仓库 API 限额 1000 次/小时；项目多了要关注限额。
- `meta-cache.json` 是「按 downloadURL 缓存」，上游改了同名资产但不换链接（极少见）不会重新解析。
