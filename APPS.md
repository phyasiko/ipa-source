# 放纸源 · 应用索引

生成时间：2026-12-25 03:30 UTC　｜　收录 **9** 个应用，跳过 0 条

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

| 行 | 软件 | Bundle ID | 版本 | 最低 iOS | 大小 | 通道 |
|----|------|-----------|------|---------|------|------|
| 39 | **Erosion** | `com.jbdotparty.Erosion` | 1.0.19 | 26.0 | 7.15 MB | 正式 |
| 42 | **Facet** | `com.huami.facet` | 0.2.6 | 16.0 | 2.50 MB | 正式 |
| 45 | **Fanqie Novel Downloader** | `com.pofl.fanqienoveldownloader` | 2026.12.24 | 14.0 | 8.60 MB | 正式 |
| 48 | **HotCards** | `cn.naivetomcat.hotcards` | 1.4.0 | 16.0 | 5.12 MB | 正式 |
| 51 | **iReloc** | `com.ireloc.ios` | 1.1.0 | 16.0 | 6.53 MB | 正式 |
| 54 | **PiliPlus** | `com.example.piliplus` | 2.2.1 | 15.0 | 23.89 MB | 正式 |
| 57 | **Reza** | `app.swiftgram.ios` | 13.5 | 15.0 | 127.26 MB | 正式 |
| 60 | **WQManager** | `mumu.pduola.WQManager` | 0.7.3 | 26.0 | 1.75 MB | 正式 |
| 63 | **YouTube** | `com.google.ios.youtube` | 21.51.1 | 17.0 | 140.13 MB | 正式 |

## 本次抓取详情

- ✅ 第 39 行 **Erosion** · com.jbdotparty.Erosion · 1.0.19（tag `v1.0.19` · 资产 `Erosion_v1.0.19_Bilingual.ipa`）
- ✅ 第 42 行 **Facet** · com.huami.facet · 0.2.6（tag `v0.2.6` · 资产 `Facet_0.2.6.ipa`）
- ✅ 第 45 行 **Fanqie Novel Downloader** · com.pofl.fanqienoveldownloader · 2026.12.24（tag `unsigned-v2026.12.24-252-r965` · 资产 `FanqieNovelDownloader-2026.12.24-252-Fanqie.Novel.Downloader.ipa`）
- ✅ 第 48 行 **HotCards** · cn.naivetomcat.hotcards · 1.4.0（tag `v1.4.0` · 资产 `HotCards-unsigned.ipa`）
- ✅ 第 51 行 **iReloc** · com.ireloc.ios · 1.1.0（tag `1.1.0` · 资产 `iReloc-v1.1.0.ipa`）
- ✅ 第 54 行 **PiliPlus** · com.example.piliplus · 2.2.1（tag `2.2.1` · 资产 `PiliPlus_ios_2.2.1+5655.ipa`）
- ✅ 第 57 行 **Reza** · app.swiftgram.ios · 13.5（tag `v13.5-b34673` · 资产 `Reza-13.5-b34673.ipa`）
- ✅ 第 60 行 **WQManager** · mumu.pduola.WQManager · 0.7.3（tag `v0.7.3` · 资产 `WQManager-0.7.3.ipa`）
- ✅ 第 63 行 **YouTube** · com.google.ios.youtube · 21.51.1（tag `v1.3.1` · 资产 `YTKACE_1.3.1_YouTube_21.51.1.ipa`）

## 维护说明

- 编辑 `ipalinks.txt`：一行一个 GitHub 链接（Action 会自动按项目名 A→Z 排序并给每条加 `# 项目名` 备注）
- 同一项目多个 IPA：行尾写 `关键字.ipa` 只用于过滤资产（不当软件名，名字取 IPA 里的 CFBundleDisplayName）；只贴某个版本的具体 IPA 链接时，自动取项目最新版里的同名 IPA
- 想跟预发布/测试版：行尾加 `# beta`
- 保存后自动触发 Action；每天北京时间 06:00 也会自动刷新
- 同时生成直连版 `source.json` 与加速版 `source-accel.json`（后者所有下载/图标链接前加 `https://gh-proxy.com/`）
- 每个项目只出一张卡片、只收最新版本（方案 A：不转存 IPA，链接直达原项目 Release）
