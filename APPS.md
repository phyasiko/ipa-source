# 放纸源 · 应用索引

生成时间：2026-12-25 02:50 UTC　｜　收录 **7** 个应用，跳过 1 条

直连源（SideStore / AltStore / LCSign 添加）：

```
https://raw.githubusercontent.com/phyasiko/ipa-source/main/source.json
```

加速源（下载与图标都走加速前缀，客户端同样直接添加）：

```
https://raw.githubusercontent.com/phyasiko/ipa-source/main/source-accel.json
```

- 加速前缀：`https://gh-proxy.com/`（换前缀请改 `ACCEL_PREFIX` 环境变量后重跑 Action）
- 加速源本身也可以用代理地址添加：`https://gh-proxy.com/https://raw.githubusercontent.com/phyasiko/ipa-source/main/source-accel.json`

| 行 | 软件 | Bundle ID | 版本 | 最低 iOS | 大小 | 通道 | 加速源下载 |
|----|------|-----------|------|---------|------|------|-----------|
| 35 | **Erosion** | `com.jbdotparty.Erosion` | 1.0.19 | 26.0 | 7.15 MB | 正式 | 直连（7.193 vs 2.905 MB/s） |
| 38 | **Fanqie Novel Downloader** | `com.pofl.fanqienoveldownloader` | 2026.12.24 | 14.0 | 8.60 MB | 正式 | 直连（6.199 vs 3.0 MB/s） |
| 41 | **HotCards** | `cn.naivetomcat.hotcards` | 1.4.0 | 16.0 | 5.12 MB | 正式 | 直连（6.728 vs 3.434 MB/s） |
| 44 | **iReloc** | `com.ireloc.ios` | 1.1.0 | 16.0 | 6.53 MB | 正式 | 直连（6.695 vs 3.163 MB/s） |
| 47 | **PiliPlus** | `com.example.piliplus` | 2.2.1 | 15.0 | 23.89 MB | 正式 | 直连（5.122 vs 3.679 MB/s） |
| 50 | **Reza** | `app.swiftgram.ios` | 13.5 | 15.0 | 127.26 MB | 正式 | 代理（3.698 vs 3.931 MB/s） |
| 53 | **WQManager** | `mumu.pduola.WQManager` | 0.7.3 | 26.0 | 1.75 MB | 正式 | 直连（7.308 vs 3.784 MB/s） |

## 本次抓取详情

- ✅ 第 35 行 **Erosion** · com.jbdotparty.Erosion · 1.0.19（tag `v1.0.19` · 资产 `Erosion_v1.0.19_Bilingual.ipa`）
- ✅ 第 38 行 **Fanqie Novel Downloader** · com.pofl.fanqienoveldownloader · 2026.12.24（tag `unsigned-v2026.12.24-252-r965` · 资产 `FanqieNovelDownloader-2026.12.24-252-Fanqie.Novel.Downloader.ipa`）
- ✅ 第 41 行 **HotCards** · cn.naivetomcat.hotcards · 1.4.0（tag `v1.4.0` · 资产 `HotCards-unsigned.ipa`）
- ✅ 第 44 行 **iReloc** · com.ireloc.ios · 1.1.0（tag `1.1.0` · 资产 `iReloc-v1.1.0.ipa`）
- ✅ 第 47 行 **PiliPlus** · com.example.piliplus · 2.2.1（tag `2.2.1` · 资产 `PiliPlus_ios_2.2.1+5655.ipa`）
- ✅ 第 50 行 **Reza** · app.swiftgram.ios · 13.5（tag `v13.5-b34673` · 资产 `Reza-13.5-b34673.ipa`）
- ✅ 第 53 行 **WQManager** · mumu.pduola.WQManager · 0.7.3（tag `v0.7.3` · 资产 `WQManager-0.7.3.ipa`）
- ⚠️ 第 56 行跳过：有 2 个 .ipa，请在该行行尾加「关键字.ipa」指定（现有：YTKACE_1.3.1_YouTube_21.51.1.ipa, YTKACE_1.3.1_YouTube_iOS16_21.33.6.ipa）

## 维护说明

- 编辑 `ipalinks.txt`：一行一个 GitHub 链接（Action 会自动按项目名 A→Z 排序并给每条加 `# 项目名` 备注）
- 同一项目多个 IPA：行尾写 `关键字.ipa` 只用于过滤资产（不当软件名，名字取 IPA 里的 CFBundleDisplayName）；只贴某个版本的具体 IPA 链接时，自动取项目最新版里的同名 IPA
- 想跟预发布/测试版：行尾加 `# beta`
- 保存后自动触发 Action；每天北京时间 06:00 也会自动刷新
- 同时生成直连版 `source.json` 与加速版 `source-accel.json`（加速源的图标走 `https://gh-proxy.com/`；下载链接按测速结果定：直连快就直连，否则走加速）
- 每个项目只出一张卡片、只收最新版本（方案 A：不转存 IPA，链接直达原项目 Release）
