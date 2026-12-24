# ipa-source · 个人 IPA 软件源

SideStore / AltStore 可直接添加的个人 IPA 软件源。仓库里只放**索引**（方案 A：不转存 IPA 文件），
`downloadURL` 直接指向各上游项目自己的 GitHub Release 资产链接。

## 在 SideStore 里添加

SideStore → Sources → ＋ → 填：

```
https://raw.githubusercontent.com/phyasiko/ipa-source/main/source.json
```

## 怎么维护：只改 `apps.txt`

一行一个 GitHub 链接，**隔一行空一行**。空行与 `#` 开头的行忽略。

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
| 行尾多写一个名字 | 当作软件显示名（不写则取 IPA 的 `CFBundleDisplayName`） |

### 一个项目多个 IPA

- 行尾写 `关键字.ipa`（不区分大小写，子串匹配），例如 `…/repo  App-官方版.ipa`
- 或贴具体版本的具体 IPA 链接，例如 `…/repo/releases/download/v1.0/App-官方版.ipa`
- 什么都不写且有多个 `.ipa` → 该条会被跳过，并在 `APPS.md` 和 Action 日志里提示现有文件名

### 其他规则

- 同一项目写两遍：第二次自动跳过（重复条目）
- 两个项目打出同一个 Bundle ID：只留版本号高的那个
- 单条出错只跳过这一条并写原因，不影响别的条目
- 链接也可以写简写 `owner/repo`

## 自动更新

| 触发 | 说明 |
|---|---|
| 每天 06:00（北京时间） | 定时刷新所有项目的最新版本 |
| 保存 `apps.txt` 到 `main` | 立即重新生成 |
| Actions 页面「Run workflow」 | 手动触发 |

每次运行后会提交 `source.json`（SideStore 读的源）和 `APPS.md`（给人看的索引 + 本次抓取详情，
含哪些条目被跳过、为什么）。`APPS.md` 里也有一键复制用的添加链接。

## 实现要点

- 版本号 / Bundle ID / 权限说明**不是**从 Release 标题猜的：用 HTTP `Range` 只读拉 IPA 的首尾
  几 KB，解析 zip 中央目录，只解出主 `Info.plist`，所以不用下载整个 IPA（几 MB 的包也只拉几十 KB）
- 权限：从 `Info.plist` 的 `NS*UsageDescription` 映射成 SideStore 的 PermissionType（camera、photos…）
- 生成的 `source.json` 是 SideStore 官方 `Source` 结构：`versions` 列表第一条即最新版本

## 本地自测

```bash
python3 scripts/test_local.py
```

启动一个本地假 GitHub API + 假 IPA 文件（支持 Range），把 `build_source.py` 全流程跑一遍，
覆盖单 IPA、多 IPA 关键字、`# beta`、无 IPA、贴旧链接取新版、重复条目、简写、tag 回退、
bundle 去重等场景。
