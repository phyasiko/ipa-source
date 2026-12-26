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

> **不想手动编辑 GitHub？** 用 [快捷指令](#用快捷指令更新添加--删除可选) 一步搞定（添加、删除写在同一段输入里）。
> 也可以直接编辑仓库根目录的 `inbox.txt` 收件箱（一行一个链接，可以带关键字 / `-排除词` / `# beta`；
> 或者一行 `删除 应用名`）——Action 一跑就把**确实能解析出 IPA 的链接并入 `ipalinks.txt`、把要删的行从 `ipalinks.txt` 移除**，然后清空 `inbox.txt`。
> 解析不到 IPA 的链接**不会**写进 `ipalinks.txt`，原因写在 `APPS.md` 顶部。
> 同一条输入里可以既有链接又有 `删除 …` 行，混在一起一次生效。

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

**最新版没有 `.ipa` 时不会直接跳过**：会继续往前找最近一个带 `.ipa` 的版本（比如 `dsh-Go` 的 v2.3.3 只发了 apk，就取 v2.3.0 的 ipa），
`APPS.md` 的「备注」会写明「最新版 v2.3.3 没有 .ipa，已回退到 v2.3.0」。
但关键字不匹配、有多个 `.ipa` 没指定这类问题，仍会就地跳过并报错，不会往前翻到别的版本。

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
4. **仓库图标兜底**：IPA 里没有散图图标（比如图标全编进 `Assets.car` 的 LZFSE 资源、CloudflareBestIP 就是这种），
   就从该 GitHub 仓库的文件树里找一张正方形应用图标（优先 `appicon.png` / `AppIcon.png`，排除启动图、截图、dmg 图标等），
   下载存进 `icons/<bundleId>.png`，`iconURL` 同样指向它。
5. 连仓库里也没有 → 才回退到作者头像（`https://github.com/owner.png?size=256`）。

解析结果和图标都缓存在 `meta-cache.json` + `icons/`：**只有该项目发了新 Release（资产链接变了）
才会再去读一次 IPA**；`icons/` 和 `meta-cache.json` 由 Action 自动提交，不用手动管。

## 用快捷指令更新：添加 + 删除（可选）

仓库里有一个已经签好名的快捷指令（AEA1 格式，iOS 15+ 直接导入）：
[`放纸源·更新.shortcut`](scripts/放纸源·更新.shortcut)。

**输入就是一段文字**，按行区分：

```text
https://github.com/owner/repo  关键字 -排除词   # beta
删除 YouTube, ytkace
```

| 行 | 意思 |
|---|---|
| 链接行（语法同 `ipalinks.txt`，可带 `关键字` / `-排除词` / `# beta`） | 加项目 |
| `删除 名字`（多个用空格 / 逗号 / 顿号分开；软件名如 `YouTube`、项目名如 `ytkace`、bundle id 都认） | 删项目 |

**怎么用：**

1. 用 iPhone 下载/接收 `.shortcut` 文件（放到「文件」里，或 AirDrop / 微信传给自己）
2. 点它 → 「添加快捷指令」——**导入时会问一次 GitHub PAT**，填进去就存在快捷指令里
3. 以后每次运行：粘内容（加、删可以写在一起）→ 点完成 → 立刻提示「✅ 已推送」；等 Action 跑完（一般 1 分钟内）`APPS.md` 见结果

> 文件已经是 **AEA1 签名**格式（未签名的 `.shortcut` 在 iOS 15+ 上导不进去）。
> 导入时填的 PAT 想改，到快捷指令里编辑第 2 个「文本」动作。
> 删除的结果：`APPS.md` 的「本次变化」会多一行「🗑 软件名 + bundleId（已从 ipalinks.txt 移除）」；
> 名字没找到会写成「⚠️ 没找到要删除的「…」」。

**为什么快**：快捷指令只发**一次** `POST /repos/phyasiko/ipa-source/dispatches`
（`repository_dispatch`，204 立刻返回）——不带 sha、不 base64、不读回一大段 JSON。
内容放在 `client_payload.text`（整段原样）；Action 里由 workflow 把它写进 `inbox.txt`，
再走和手工改 `inbox.txt` 一样的路：链接行并入 `ipalinks.txt`、`删除 名字` 行从 `ipalinks.txt` 删掉，然后清空收件箱。

**连续发多条也不丢**：Action 每次只处理一条（一次运行 = inbox 里的整段文本），按到达顺序先进先出。
上一条还没被处理时又发来一条，新内容会排进 `inbox.queue/` 队列尾部（编号越小越先）；
当前这条处理完，会把队首补进 `inbox.txt`（提交变化），自动再触发下一轮，一条条消化完。
两条前后紧挨着发、内容一个加一个删也不会互相覆盖或混在一起。
（队列的写入 / 取出规则都在 `scripts/inbox_queue.py`，workflow 和生成器共用这一份。）

**删除怎么认名字**：先按 软件名 / 项目名（repo）/ bundle id / `owner/repo` 精确匹配（忽略大小写），
再按近似名字（编辑距离 ≤ 1，≥4 字符时，例如 `cilicili` → `cilicil`），最后按子串（至少 3 个字符）；
一个名字对上多个就全删，近似匹配和找不到都会在 `APPS.md` 顶部（引用块）写明真正删了谁 / 没找到谁。

**添加失败的不会污染清单**：链接行先验证能否真的解析出 IPA；项目不存在、没有正式版 Release、
多个 `.ipa` 没写关键词等情况，只在 `APPS.md` 里写「➕ 未加入 ipalinks.txt `<行>`：<原因>」，
不会留在 `ipalinks.txt` 里反复报错。同一项目重新发一条不同的写法会替换旧行。

**手工改也行**（不用快捷指令）：在 GitHub 网页上编辑仓库根目录的 `inbox.txt`，
一行一条链接、或者一行 `删除 应用名`（多个名字用空格/逗号/顿号隔开），保存后 Action 自动跑，跑完 `inbox.txt` 清空。

> 想改快捷指令或重新生成：`python3 scripts/make_shortcut.py scripts`，
> 再用签名服务转成 AEA1（签名后文件头是 `AEA1`）才能导入。

**安全提醒**：PAT 用 **Fine-grained token**，只给这个仓库的 `Contents: Read and write` 权限
（`repository_dispatch` 也只要这一项），别用全权限 classic token。

## 自动更新

| 触发 | 说明 |
|---|---|
| 每天 06:00（北京时间） | 定时刷新所有项目的最新版本 |
| 保存 `ipalinks.txt` 到 `main` | 立即重新生成 |
| 保存 `inbox.txt` 到 `main` | 立即重新生成（并把收件箱并入 `ipalinks.txt` 后清空） |
| 快捷指令 `POST .../dispatches` | 立即重新生成（`repository_dispatch`，把 `client_payload.text` 写进 `inbox.txt` 再跑；多条连发排队一条条处理） |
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
| 备注 | 有特殊情况才会出现（如关键字匹配到多个、beta 却取了正式版、链接 tag 回退、最新版无 `.ipa` 已回退到旧版） |
| 添加地址 | 直连源 / 加速源的地址 |

## 实现要点

- 版本号 / Bundle ID / 权限说明**不是**从 Release 标题猜的：用 HTTP `Range` 只读拉 IPA 的首尾
  几 KB，解析 zip 中央目录，只解出主 `Info.plist` + 一个 AppIcon PNG，所以不用下载整个 IPA
  （几十 MB 的包也只拉几百 KB，且同一版本只读一次，之后走缓存）
- 权限：从 `Info.plist` 的 `NS*UsageDescription` 映射成 SideStore 的 PermissionType（camera、photos…）
- 生成的 `source.json` 是 SideStore 官方 `Source` 结构：`versions` 列表第一条即最新版本
- 多个项目**并发**拉取（Releases / 描述 / IPA 解析最多 8 路并行），结果顺序不变，耗时 ≈ 最慢的那一条；
  每个 IPA 只读 1 次文件头 + 1 次数据（Range 请求），同一资产解析过一次就进 `meta-cache.json`，之后不再碰 IPA

## 本地自测

```bash
python3 scripts/test_local.py
```

启动一个本地假 GitHub API + 假 IPA 文件（支持 Range），把 `build_source.py` 全流程跑一遍，
覆盖单 IPA、多 IPA 关键字（含 `-排除词`）、`# beta`、无 IPA、最新版没 ipa 回退旧版、贴旧链接取新版、
重复条目、简写、tag 回退、bundle 去重、inbox 收件箱（并入/删除/混写/队列/无效新增不落清单/近似删除）、仓库图标兜底等场景。
