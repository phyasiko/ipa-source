<div align="center">

# 放纸源 · ipa-source

面向 SideStore / AltStore / LCSign 的个人 IPA 软件源

[![source.json](https://img.shields.io/badge/source.json-direct-0A84FF?style=flat-square)](https://raw.githubusercontent.com/phyasiko/ipa-source/refs/heads/main/source.json)
![Clients](https://img.shields.io/badge/SideStore%20%C2%B7%20AltStore%20%C2%B7%20LCSign-34C759?style=flat-square)
![Refresh](https://img.shields.io/badge/refresh-daily%2006%3A00-555555?style=flat-square)
[![Last commit](https://img.shields.io/github/last-commit/phyasiko/ipa-source?style=flat-square&label=updated&color=8E8E93)](https://github.com/phyasiko/ipa-source/commits/main)

</div>

> **来源与许可**：本项目由 [phyasiko](https://github.com/phyasiko) 创建，原始仓库为 [phyasiko/ipa-source](https://github.com/phyasiko/ipa-source)，采用 [CC BY-NC-SA 4.0](LICENSE) 许可。
> 任何 fork、转载或衍生版本**必须保留本段署名与原仓库链接，不得移除或改写来源声明，也不得将衍生仓库宣称为原创或原始项目**。

## 简介

放纸源（`ipa-source`）是一个可直接添加到 SideStore、AltStore 与 LCSign 的个人 IPA 软件源。仓库只维护索引、不转存安装包：`source.json` 中的 `downloadURL` 直接指向上游项目公开的 GitHub Release 资产，由 GitHub Actions 每日自动生成并刷新。

## 核心优势

- **轻量索引**：不托管 IPA 文件，直链上游 Release 资产，仓库体积小；上游发布新版后源自动同步。
- **双源可用**：同时输出直连版与加速版，加速前缀同时作用于 IPA 下载与图标加载，国内网络可直接使用；前缀可通过 `ACCEL_PREFIX` 替换或关闭。
- **信息真实**：版本号、Bundle ID、最低 iOS 与权限说明均从 IPA 内 `Info.plist` 解析，不依赖 Release 标题；仅用 HTTP Range 读取 zip 中央目录，不下载整个安装包，解析结果缓存复用。
- **图标完整**：App 图标直接从 IPA 内提取（多规则匹配，仓库图标与作者头像兜底）；源图标由仓库 `icon.png` 控制，均带内容哈希避免缓存陈旧。
- **维护极简**：只需编辑 `ipalinks.txt`（一行一个 GitHub 链接），自动排序；支持多 IPA 关键字、排除词、`# beta`、具体版本链接与 `owner/repo` 简写。
- **手机端管理**：内置 `inbox.txt` 收件箱与已签名 iOS 快捷指令，一次请求即可添加或删除；连续操作按队列依次处理，队列满 36 条时顶掉最早一条，最新操作不丢。
- **健壮可控**：最多 8 路并发解析；单条出错仅跳过并记录原因；最新版无 IPA 自动回退旧版本；Bundle ID 去重；无效添加不污染清单；运行结果统一汇总到 `Report.md`。

## 添加软件源

在 SideStore → Sources → ＋（或 LCSign → 软件源 → ＋）中填入直连版地址：

```text
https://raw.githubusercontent.com/phyasiko/ipa-source/refs/heads/main/source.json
```

国内网络访问 GitHub 较慢时，改用加速版（应用列表与版本完全一致，仅下载与图标走加速前缀；`identifier` 不同，可与直连版同时添加）：

```text
https://raw.githubusercontent.com/phyasiko/ipa-source/refs/heads/main/source-accel.json
```

也可让源文件本身走加速：

```text
https://gh-proxy.com/https://raw.githubusercontent.com/phyasiko/ipa-source/refs/heads/main/source-accel.json
```

> 两版源名均为「放纸源」，以添加地址区分。加速服务仅代理 GitHub Release 资产与 `raw.githubusercontent.com`，回退到作者头像的图标保持直连。
>
> 订阅地址推荐 `refs/heads/main`（Git 精确引用写法）；实测它与 `/main/` 的 raw CDN 缓存头一致（`max-age=300`）。真正用于破缓存的是图标 URL 里的 `?v=<内容哈希>`，换图后 URL 即变。

## 维护清单

编辑 `ipalinks.txt` 即可：一行一个 GitHub 链接，条目间空一行；空行与 `#` 开头的行会被忽略。每次运行自动按项目名 A→Z 重排，并在每条前补 `# 项目名` 注释。

```text
# 1. 单一 IPA
https://github.com/owner/repo

# 2. 多个 IPA：行尾写关键字（子串匹配，不区分大小写）
https://github.com/owner/repo  落纸.ipa

# 3. 排除指定文件（多个词用空格 / 逗号 / 分号分隔）
https://github.com/owner/repo  YouTube -iOS16

# 4. 跟随预发布版（也可写 测试版 / 测试）
https://github.com/owner/repo  # beta

# 5. 贴出具体版本的 IPA 链接：自动改查最新正式版的同名资产
https://github.com/owner/repo/releases/download/v1.2/app.ipa
```

| 写法 | 取哪个版本 |
| --- | --- |
| 默认 | 最新正式版，自动跳过 draft / prerelease |
| 行尾 `# beta` | 最新预发布版；没有则退回最新正式版 |
| 贴具体 IPA 链接 | 先找最新正式版的同名资产，没有才退回所贴 tag |

- 最新版不含 `.ipa` 时自动向前回退到最近一个带 IPA 的版本，并在该条目新增/更新当轮的 `Report.md` 备注说明（如 `dsh-Go` v2.3.3 无 IPA，取 v2.3.0）。
- 关键字不匹配、多个 IPA 未指定等情况只跳过该条并写明原因，不影响其他条目。
- 同一项目重复条目自动去重；不同项目同 Bundle ID 只保留版本号高者；支持 `owner/repo` 简写。
- 行尾关键字只用于挑选资产，不决定显示名称；软件名取自 IPA 的 `CFBundleDisplayName`。

<details>
<summary>收件箱与 iOS 快捷指令（可选）</summary>

**收件箱 `inbox.txt`**：在 GitHub 网页直接编辑并保存。一行一条，链接语法同上，另可写 `删除 名字`（多个名字用空格 / 逗号 / 顿号分隔）。运行后，能解析出 IPA 的链接并入 `ipalinks.txt`，`删除` 命中条目被移除，随后清空 `inbox.txt`；解析失败的链接不写入清单，原因记入 `Report.md`。添加与删除可混写在同一段输入中。删除支持软件名、项目名、Bundle ID、`owner/repo` 精确匹配，以及编辑距离 ≤ 1 的近似名和长度 ≥ 3 的子串。

**快捷指令** [`放纸源·更新.shortcut`](scripts/放纸源·更新.shortcut)（AEA1 已签名，iOS 15+ 可直接导入）：

1. 将 `.shortcut` 下载到「文件」并点击，选择「添加快捷指令」
2. 导入时填写 GitHub PAT（Fine-grained token，本仓库 `Contents: Read and write` 即可）
3. 运行时粘贴内容（可同时含链接行与 `删除` 行），完成后立即推送；约 1 分钟后 `Report.md` 可见结果

快捷指令只发送一次 `repository_dispatch`（内容置于 `client_payload.text`）。连续多条按先进先出处理：上一条未完成时新内容进入 `inbox.queue/`（满 36 条时顶掉最早一条），处理完自动补位并再次触发。

> 请勿使用全权限 classic token。修改 PAT 可编辑快捷指令中第 2 个「文本」动作；重新生成：`python3 scripts/make_shortcut.py scripts`（需再经签名服务转为 AEA1）。

</details>

<details>
<summary>图标与解析细节</summary>

- **源图标**：取仓库根目录 `icon.png`（256×256，方形或圆角均可；亦支持 `icon.jpg/.jpeg/.webp`，`png` 优先），也可用 `SOURCE_ICON` 指定外链，均无时回退 GitHub 头像。生成的 `iconURL` / `sourceIcon` / `sourceicon`（兼容 SideStore / AltStore 与 LCSign 系）带 8 位内容哈希；换图后 Action 自动重跑并更新哈希。若仍显示旧图，多为 `raw.githubusercontent.com` CDN（最长 5 分钟）或客户端本地缓存，下拉刷新源或重启客户端即可。
- **App 图标**：构建时读取 IPA 内 `Info.plist`（`CFBundleIcons` / `CFBundleIconFiles` / `CFBundleIconName` 等）并归一化文件名后匹配图标；无匹配时扫描主 `.app` 根目录，按 `AppIcon` / `icon` / 尺寸命名识别并排除界面素材；按「尺寸 × 缩放」择优，`~ipad` 变体降权。IPA 内无散图图标（如图标编入 `Assets.car`）时，从上游仓库文件树寻找正方形图标；仍无则回退作者头像。结果存入 `icons/<bundleId>.png`，`iconURL` 带 `?v=<哈希>`。
- **缓存**：解析结果与图标缓存在 `meta-cache.json` 与 `icons/`，仅当项目发布新 Release（资产链接变化）时重新读取 IPA，无需手动维护。

</details>

## 自动更新

| 触发方式 | 说明 |
| --- | --- |
| 定时任务 | 每天 06:00（北京时间）全量刷新 |
| 推送到 `main` | 修改 `ipalinks.txt`、`inbox.txt`、`inbox.queue/**`、`scripts/**`、`icon.*` 或 workflow 后立即重新生成 |
| 快捷指令 / `repository_dispatch` | 写入收件箱并立即重新生成，多条按队列处理 |
| 手动 Run workflow | 立即重新生成 |

每次运行提交 `source.json`、`source-accel.json`、`Report.md`、`ipalinks.txt`（排序后）、`icons/` 与 `meta-cache.json`。

## 运行报告 Report.md

`Report.md` 仅记录最近一次运行结果：顶部时间与统计各占一行（收录 / 新增 / 更新 / 移除 / 失效清理 / 跳过），有未进源条目时先列出原因，随后是本次变化、详细收录清单（软件、Bundle ID、版本、最低 iOS、大小、通道、资产）；备注只在新增或更新那一轮出现，不重复保留，也不含源地址。排查问题优先看未进源条目。

## 兼容性

| 项目 | 说明 |
| --- | --- |
| 客户端 | SideStore、AltStore、LCSign（轻松签系） |
| 源格式 | AltSource v2（`versions` 首项即最新版），附 AltStore / LCSign 兼容扩展字段 |
| 运行环境 | GitHub Actions（`ubuntu-latest`）+ Python 3.11 |
| 维护入口 | `ipalinks.txt`、`inbox.txt`、iOS 快捷指令 |

## 本地运行

```bash
python3 scripts/test_local.py
```

脚本会启动本地假 GitHub API 与支持 Range 的假 IPA，完整跑通 `build_source.py` 流程，覆盖单 / 多 IPA 关键字与排除词、`# beta`、无 IPA 回退、重复条目、Bundle 去重、收件箱添加 / 删除 / 队列、仓库图标兜底等场景。

本地生成源文件：

```bash
GH_TOKEN="<你的 GitHub PAT>" python3 scripts/build_source.py
```

可选环境变量：`SOURCE_NAME`、`SOURCE_ID`、`SOURCE_SUBTITLE`、`SOURCE_ICON`、`SOURCE_REPO`、`ACCEL_PREFIX`（设为空串关闭加速版）、`DRY_RUN`。

## 注意

- 所有应用均来自第三方项目的公开 Release，本仓库仅维护索引、不托管安装包；应用内容与可用性由上游项目决定。
- 加速前缀默认 `https://gh-proxy.com/`；该公共代理的可用性与传输内容完整性由第三方服务决定，如不可用或不放心，可在 workflow 中替换 `ACCEL_PREFIX` 或置空关闭加速版。
- 快捷指令使用的 PAT 请按最小权限原则创建（Fine-grained，仅限本仓库 `Contents: Read and write`）并妥善保管，不要提交到公开位置、Issue、日志或截图；PAT 只保存在你本机的快捷指令里，建议定期到 GitHub Settings 轮换。
- 本仓库不会在日志或生成物中输出任何 token / cookie；`Report.md`、`source.json` 只含公开的 Release 信息与从 IPA 内解析的元数据。
- 基于本项目创建衍生仓库时，请在 README 显著位置标注「基于 [phyasiko/ipa-source](https://github.com/phyasiko/ipa-source) 修改」，并保留 `LICENSE` 以及 `source.json`、`source-accel.json`、`Report.md` 中的来源声明；移除署名或冒称原创不在许可范围内。
