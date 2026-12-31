<div align="center">

<img src="logo.png" width="88" alt="Gal 工房">

# Gal 工房

在 QQ 找一部想读的视觉小说，在 Playnite 开始游戏，再回来看这一周读了多久。

[安装与配置](docs/configuration.md) · [指令速查](docs/usage.md) · [Playnite 联动](docs/playnite.md) · [更新日志](CHANGELOG.md)

</div>

![Gal 工房首页，包含最近游玩、想玩清单和本周时长](docs/preview/atelier.webp)

## 在群里接着一张图聊

发送 `工房 找 简中 校园 8小时内 -恐怖`，工房会在一张图里给出至多三部作品，并写明推荐依据。引用这张图片回复 `想玩 2`，就能把第二部放进自己的清单。想先查发行情况，可以回复 `版本 2 官中`。

QQ 里无需点击图片。没法引用时，发送 `工房 看 2` 查看自己的最近结果，或用图片上的短码指定那一张，例如 `工房 看 SEA7-2`。普通聊天里的数字不会触发操作。

| 想做什么 | 发送示例 |
| --- | --- |
| 按作品名找，或查询精确条目 | `工房 找 CLANNAD`、`工房 ID v4`、`工房 BGM 13` |
| 看评分榜、角色和会社 | `工房 排行 2024 galgame`、`工房 角色 古河渚`、`工房 厂商 Key` |
| 继续找相似作品 | `工房 类似 v4 简中`、`工房 更短`、`工房 换一批` |
| 查中文版本，追踪新发行或改期 | `工房 版本 v4 Windows 官中`、`工房 关注 v4 官中` |
| 整理书架 | `工房 想玩 v4`、`工房 挑一部`、`工房 游戏库 在玩` |
| 查游玩记录 | `工房 最近`、`工房 时长`、`工房 本周` |
| 看今天的纪念日和新作 | `工房 简讯`、`工房 新作` |

## 安装

在 AstrBot 的插件管理页选择「从 URL 安装」，填入仓库地址。

```text
https://github.com/Whereis-Alice/astrbot_plugin_vn_atelier
```

安装后发送 `工房 帮助`。如果机器人配置了唤醒前缀，请加在指令前。查询公开资料无需绑定账号。启用成人内容前请确认平台与群规允许，第三方标记可能遗漏。

### 连接本机 Playnite

1. 在插件配置里填写 QQ 适配器实例、库主人、允许的群号与本机端口，按[联动指南](docs/playnite.md)配置 HTTPS 同步入口。
2. 从 [Releases](https://github.com/Whereis-Alice/astrbot_plugin_vn_atelier/releases/latest) 下载 `.pext`，交给 Playnite 安装。
3. 打开 AstrBot 插件页中的「Gal 工房 → Playnite」生成设备密钥，在 Playnite 扩展中填写同步地址和密钥，确认同步范围。

只读入选的游戏记录，支持右键纳入、排除和关联作品。管理页可根据明确的 Bangumi 外链补全 VNDB 编号。首次同步建立累计时长基线，后续新增的游玩时间才进入周报。**指定群内发出的图片对群成员可见**，请使用可信群。

### 管理推送与翻译

管理员在目标会话发送 `工房 推送 开启`。在[每日推送](docs/daily-push.md)中为各群设置时间、栏目、主题、摘要和排除词。外文作品资料可按顺序交给多个聊天供应商翻译，保留原题，全部失败时照常展示原文。自然语言查询另见 [LLM 工具指南](docs/llm-tools.md)。

## 卡片主题

保留星夜、樱色、青瓷、墨影。管理员可在管理页预览切换，或发送 `工房 主题 暮海站`。

| 暮海站 | 纸上映画 | 夜场票根 |
| :---: | :---: | :---: |
| ![海边站台上的作品档案](pages/atelier/assets/seaside.webp) | ![书刊中的作品特写](pages/atelier/assets/folio.webp) | ![电影票与胶片风格的档案](pages/atelier/assets/cinema.webp) |

示例作品、评分、游戏库与游玩记录均为虚构。[查看管理页、书架和各类卡片](docs/previews.md)。

## 进一步了解

- [配置指南](docs/configuration.md) · [完整指令](docs/usage.md) · [常见问题](docs/faq.md)
- [数据来源与评分](docs/data-sources.md) · [每日选题与投递](docs/daily-push.md) · [开发与自检](docs/development.md)
- [提交问题](https://github.com/Whereis-Alice/astrbot_plugin_vn_atelier/issues) 时请隐藏账号、群号、私人书架、令牌和 Cookie。

## 许可与来源

本项目基于 [PyuraMazo/astrbot_plugin_galgame_box](https://github.com/PyuraMazo/astrbot_plugin_galgame_box)，采用 [AGPL-3.0](LICENSE) 许可，保留原项目署名与版权声明。Logo、主题插画与示例封面均由代码绘制。
