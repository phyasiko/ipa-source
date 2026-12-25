# ipa-source · 个人 IPA 软件源

SideStore / AltStore 可直接添加的个人 IPA 软件源。仓库里只放**索引**（方案 A：不转存 IPA 文件），
`downloadURL` 直接指向各上游项目自己的 GitHub Release 资产链接。

## 在 SideStore / LCSign 里添加

SideStore → Sources → ＋（或 LCSign → 软件源 → ＋）填：

```
https://raw.githubusercontent.com/phyasiko/ipa-source/main/source.json
```

添加后源列表里显示的**源图标**由仓库根目录的 `icon.png` 决定（见下）。

### 加速版源（国内直连 GitHub 慢时用）

每次 Action 会同时生成一份**加速版** `source-accel.json`：结构、App 列表、版本与直连版完全一样，
只是所有 `downloadURL`、`iconURL`（以及 LCSign 读的 `sourceIcon` / `sourceicon`）前面都套了
加速前缀 `https://gh-proxy.com/`，让**下载 IPA 和加载图标**都走加速。直接加这个地址即可：

```
https://raw.githubusercontent.com/phyasiko/ipa-source/main/source-accel.json
```

也可以让源文件本身也走加速（客户端刷新源时也走代理）：

```
https://gh-proxy.com/https://raw.githubusercontent.com/phyasiko/ipa-source/main/source-accel.json
```

- 直连版与加速版**同时存在**，想用哪个加哪个（两者的 `identifier` 不同，可同时添加不会冲突）
- 两版的**名字一样**（都是「放纸源」），靠添加地址区分：用 `source.json` 还是 `source-accel.json`
- 加速前缀写成脚本的 `ACCEL_PREFIX` 环境变量（默认 `https://gh-proxy.com/`）；
  想换一个代理或关闭加速版（设为空串），在 workflow 里改这个环境变量即可
- 注意加速服务只代理 GitHub 上的 Release 资产与 `raw.githubusercontent.com`；
  极少数回退到作者头像的图标（`github.com/owner.png`）不走加速，保持直连

## 怎么维护：只改 `ipalinks.txt`

一行一个 GitHub 链接，**隔一行空一行**。空行与 `#` 开头的行忽略。

> **不想手动编辑 GitHub？** 仓库根目录还有一个 `inbox.txt` 收件箱：用快捷指令（或任何方式）**覆盖**写入
> `inbox.txt`（语法和 `ipalinks.txt` 一样，一行一个链接，可以带关键字 / `-排除词` / `# beta`），
> Action 一跑就会把它**并入 `ipalinks.txt` 并把 `inbox.txt` 清空**。所以每次都是覆盖同一个文件，
> 不会越积越多。详见 [用快捷指令添加](README.md#用快捷指令添加可选)。

**每次 Action 运行时会自动把 `ipalinks.txt` 整理成「按项目名（链接里的 repo 名）A→Z、每条前加一行 `# 项目名` 备注」的样子并写回仓库**——所以你随手往下追加就行，不用自己排序：

```text
# Erosion-CN
https://github.com/Kianuni/Erosion-CN

# iReloc
https://github.com/copymuse/iReloc

# Reza
https://github.com/RegramDev/Regram-ios  Reza.ipa
```

```text
# 1. 只有一个 .ipa：直接写仓库链接
https://github.com/owner/repo

# 2. 有多个 .ipa：行尾写「关键字.ipa」，只取文件名含该关键字的那个
https://github.com/owner/repo  落纸.ipa

# 3. 贴某个确定版本的 IPA 资产链接（解法一）：自动去查最新正式版的同名 IPA
https://github.com/owner/repo/releases/download/v1.2/app.ipa

# 4. 想跟测试版/预发布版：行尾加 # beta
https://github.com/owner/repo  # beta
https://github.com/owner/repo  落纸.ipa  # beta
```

### 选哪个版本？

| 行尾写法 | 取哪个 Release |
|---|---|
| 不写 | 最新**正式版**（自动跳过 draft / prerelease） |
| `# beta`（或 `测试版` / `测试`） | 最新**预发布版**；没有预发布版则退回最新正式版 |
| 贴了具体 IPA 链接 | 先去最新正式版找**同名**资产；最新版没有才退回你贴的那个 tag |

### 一个项目多个 IPA

- 行尾写 `关键字.ipa`（不区分大小写，子串匹配），例如 `…/repo  App-官方版.ipa`
  —— 这个关键字只用于挑资产，**不会**作为软件显示名出现在源里；源里的名字来自 IPA 的 `Info.plist`
- 想排除某个文件时，在行尾加 `-词`（可写多个词，空格 / 逗号 / 分号分隔）：
  `…/repo  YouTube -iOS16` → 文件名含 `YouTube` 且不含 `iOS16` 的那个。
  版本号变了也能匹配上（不用把版本号写进关键字）
- 或贴具体版本的具体 IPA 链接，例如 `…/repo/releases/download/v1.0/App-官方版.ipa`
- 什么都不写且有多个 `.ipa` → 该条会被跳过，并在 `APPS.md` 和 Action 日志里提示现有文件名

### 其他规则

- 同一项目写两遍：第二次自动跳过（重复条目）
- 两个项目打出同一个 Bundle ID：只留版本号高的那个
- 单条出错只跳过这一条并写原因，不影响别的条目
- 链接也可以写简写 `owner/repo`

## 自定义源图标

源列表里的**源图标** = 仓库根目录的 `icon.png`（256×256，方形/圆角都行）。
`source.json` 的 `iconURL` 会自动变成（末尾带 8 位内容哈希，换图就变）：

```
https://raw.githubusercontent.com/phyasiko/ipa-source/main/icon.png?v=1a2b3c4d
```

换图标：在 GitHub 网页上点开 `icon.png` → 右上角铅笔/上传按钮 → 直接上传你的图片替换掉即可。
因为 `icon.png` 在 workflow 的监听的路径里，推上去会自动重跑一次，把 `?v=` 更新成新图哈希。

**为什么刚换完还看到旧图（三个缓存层）：**

1. `raw.githubusercontent.com` 的 CDN：`cache-control: max-age=300`，最长 5 分钟
2. 浏览器 / GitHub 页面图片缓存（同一个 URL 会直接用本地缓存）
3. SideStore 自己会记住源的图标：源列表里拉一下刷新，或删掉源重新添加才会重新下载

`?v=` 内容哈希就是为第 1、3 层准备的：图换了 URL 就换了，缓存自然失效。
若 SideStore 还显示旧图，在源页面下拉刷新或重启 App 即可。

- 也支持 `icon.jpg` / `icon.jpeg` / `icon.webp`（优先级 `icon.png` 最高）
- 想用外链图片而不放文件：在 Action 里设 `SOURCE_ICON` 环境变量（或本地 `SOURCE_ICON=... python3 scripts/build_source.py`）
- 都没有时兜底用 GitHub 头像（`https://github.com/phyasiko.png`）
- `source.json` 里会**同时**写 `iconURL`（SideStore / AltStore 读）、`sourceIcon` 和
  `sourceicon`（LCSign / 轻松签系；JSON 键区分大小写，它两个拼法在不同位置都有出现，
  青枫等 LCSign 源实际用的是全小写 `sourceicon`），所以两个客户端都能显示源图标
- 注意这是**源**的图标（源列表里那个），不是每个 App 的图标

## App 图标（每个软件自己的图标）

每个 App 的 `iconURL` 不再用作者头像，而是**IPA 包里自带的 AppIcon**：构建时用 HTTP `Range`
只读 zip 中央目录，从主 `.app` 里取一个小 PNG（10–50 KB，不会下载整个 IPA），存到仓库
`icons/<bundleId>.png`，`iconURL` 指向它并带 `?v=<哈希>`。

**通用提取规则**（不针对某个 App，覆盖 iOS 包常见的图标命名）：

1. **Info.plist 点名**：读 `CFBundleIcons.CFBundlePrimaryIcon.CFBundleIconFiles` / `CFBundleIconName` /
   `CFBundleIcons~ipad` / `CFBundleIconFiles` / `CFBundleIconFile`；把 plist 里写的名字和包里的文件名都
   「归一化」后比对——去掉 `.png/.jpg` 扩展名，去掉 `@2x`/`@3x`/`~ipad` 这类缩放/设备后缀
   （例：plist 写 `RGCatFluffyMint60x60`，包里是 `RGCatFluffyMint60x60@2x.png`，归一化后相同 → 命中）。
2. **兜底扫描**：plist 没写、或写的不对时，扫主 `.app` 根目录下所有 `.png/.jpg/.jpeg`，认「像应用图标」的：
   以 `AppIcon` 开头、名字里带 `icon`、或名字里带正方形尺寸（`60x60`、`1024x1024`…）；同时剔除
   界面素材（`ic_` 开头、带 `banner/tab/btn/arrow/...` 等）。
3. **挑哪个**：按「尺寸 × 缩放」取分数最高的（1024 > 180 > 60@2x > 60@1x）；`~ipad` 专用变体降权一半，
   保证优先用 iPhone 主图标而不是 iPad 变体。
4. 都没有 → 回退到作者头像（极少见，一般是图标只编进 `Assets.car` 这种 Python 解不了的编译资源）。

解析结果和图标都缓存在 `meta-cache.json` + `icons/`：**只有该项目发了新 Release（资产链接变了）
才会再去读一次 IPA**；`icons/` 和 `meta-cache.json` 由 Action 自动提交，不用手动管。

## 用快捷指令添加（可选）

不想每次都开 GitHub 网页 → 编辑 → 粘贴？可以用 iOS「快捷指令」一步搞定。

**已经做好了一个签好名的快捷指令**：[`放纸源快捷添加.shortcut`](放纸源快捷添加.shortcut)
（AEA1 签名格式，iOS 15+ 可以直接导入）

**怎么用：**

1. 用 iPhone 下载/接收这个 `.shortcut` 文件（放到「文件」里，或 AirDrop / 微信传给自己）
2. 点它 → 「添加快捷指令」——**导入时会问一次 GitHub PAT**，填进去就存在快捷指令里了
3. 以后每次运行：粘贴「链接 + 自定义项」（一行一个，语法和 `ipalinks.txt` 一样），点完成

> 文件已经是 **AEA1 签名**格式（未签名的 `.shortcut` 在 iOS 15+ 上导不进去）。
> 导入时填的 PAT 想改，可以到快捷指令里编辑第 1 个「文本」动作。

**原理**：仓库根目录有个 `inbox.txt` 收件箱（现在是空文件）。快捷指令把内容**覆盖**写到它里面
（GitHub 的「创建或更新文件」接口对同一个路径就是覆盖），Action 检测到 `inbox.txt` 变了就自动跑：
把里面的行并入 `ipalinks.txt`，然后把 `inbox.txt` 清空。所以**每次都是覆盖同一个文件**，不会越积越多。

**如果不想用现成的文件，也可以自己搭（3 步）：**

1. **获取输入**：`文本`（你填的链接 + 关键字，一行一个）
2. **调用 GitHub API**（「获取 URL 内容」）：
   - URL：`https://api.github.com/repos/phyasiko/ipa-source/contents/inbox.txt`
   - 方法：`PUT`
   - 请求头：`Authorization: Bearer <你的 GitHub PAT>`、`Accept: application/vnd.github+json`
   - 请求体（JSON）：
     ```json
     {"message":"inbox: 从快捷指令添加","content":"<上面文本的 Base64>","sha":"<当前 inbox.txt 的 sha>"}
     ```
3. **把文本转 Base64** 再塞进 `content`（快捷指令有「Base64 编码」动作）；`sha` 用「获取 URL 内容」
   先 GET 同 URL 拿到的那个字段。

> 想改快捷指令内容或重新生成：`python3 scripts/make_shortcut.py 输出.shortcut`，
> 再用签名服务转成 AEA1（签名后文件头是 `AEA1`）就能导入了。

**安全提醒**：PAT 用 **Fine-grained token**，只给这个仓库的 `Contents: Read and write` 权限，
别用全权限 classic token。

## 自动更新

| 触发 | 说明 |
|---|---|
| 每天 06:00（北京时间） | 定时刷新所有项目的最新版本 |
| 保存 `ipalinks.txt` 到 `main` | 立即重新生成 |
| 保存 `inbox.txt` 到 `main` | 立即重新生成（并把收件箱并入 `ipalinks.txt` 后清空） |
| Actions 页面「Run workflow」 | 手动触发 |

每次运行后会提交 `source.json`（直连版源）、`source-accel.json`（加速版源）、`APPS.md`
（本次运行的结果报告：先是出错/跳过条目，再是新增/更新/移除，最后是成功清单与添加地址）、
`ipalinks.txt`（自动排序后的清单）、`icons/`（App 图标）和 `meta-cache.json`（解析缓存）。

## `APPS.md` 怎么看

它只记**这一次运行的结果**，从上到下：

| 段落 | 内容 |
|---|---|
| 标题行 | 时间 + 成功/跳过/新增/更新/移除 的条数 |
| ⚠️ 需要处理（本轮未进源） | 跳过的条目和原因（没资产、Bundle ID 重复、匹配不到等）——**有问题先看这里** |
| 本次变化 | 🆕 新增、🔁 版本更新（旧 → 新）、🗑 已移除 |
| 本轮收录 | 成功进入源的条目表：软件、Bundle ID、版本、最低 iOS、大小、通道、资产文件名 |
| 备注 | 有特殊情况才会出现（如关键字匹配到多个、beta 却取了正式版、链接 tag 回退） |
| 添加地址 | 直连源 / 加速源的地址 |

## 实现要点

- 版本号 / Bundle ID / 权限说明**不是**从 Release 标题猜的：用 HTTP `Range` 只读拉 IPA 的首尾
  几 KB，解析 zip 中央目录，只解出主 `Info.plist` + 一个 AppIcon PNG，所以不用下载整个 IPA
  （几十 MB 的包也只拉几百 KB，且同一版本只读一次，之后走缓存）
- 权限：从 `Info.plist` 的 `NS*UsageDescription` 映射成 SideStore 的 PermissionType（camera、photos…）
- 生成的 `source.json` 是 SideStore 官方 `Source` 结构：`versions` 列表第一条即最新版本

## 本地自测

```bash
python3 scripts/test_local.py
```

启动一个本地假 GitHub API + 假 IPA 文件（支持 Range），把 `build_source.py` 全流程跑一遍，
覆盖单 IPA、多 IPA 关键字（含 `-排除词`）、`# beta`、无 IPA、贴旧链接取新版、重复条目、简写、tag 回退、
bundle 去重、inbox 收件箱（并入后清空）等场景。
