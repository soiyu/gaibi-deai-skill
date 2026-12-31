<div align="center">

# 🪶 Gaibi De-AI Skill v2.0 · 中文网文 / 公众号 / 口播双模保真去 AI 味 Skill

**离线免 Key 即享「四锁三镜去味法 + 本地句长心电图扫描」；绑定个人 API Key（免费体验积分可直接调用）一句话直连改笔云端垂类专训模型 + 网页双栏红绿 Diff 台。**

[快速上手](#-30-秒极速上手) · [双模架构](#-双模设计绝非空壳) · [原创四锁三镜法](references/deai-four-locks-and-cases.md) · [开放 API 协议](references/api-protocol.md) · [免费领 150 积分 & API Key](https://no.aishownow.cn/?ref=GITHUB&utm_source=github&utm_medium=readme&utm_campaign=gaibi_deai_v2#apikey) · [免登录深层检测器](https://no.aishownow.cn/checker.html?utm_source=github&utm_medium=readme&utm_campaign=gaibi_deai_v2)

</div>

---

## 为什么选择 Gaibi De-AI Skill v2.0？

通用英文 humanizer 或粗糙的“改短句去修辞”提示词放到中文创作里经常翻车：
1. **容易砍成干瘪小白流水账**：把原本有画面张力的景物与动作一刀切删成小学生记账，字数暴跌 30%；
2. **容易塞满“假真人微动作”**：满篇硬插“推了推眼镜、摸了摸鼻梁、抿了口凉茶、指节发白”；
3. **毁排版、串人称、改坏数据**：误伤公众号 `## 标题`、`**加粗**`、`> 引用`、Emoji，或在第三人称小说里漏出“我”；
4. **重度 AI 初稿洗不掉深层统计指纹**：通用大模型受自身预训练概率分布限制，很难彻底压下腾讯朱雀等中文检测器的句法分布特征。

**Gaibi De-AI Skill v2.0** 采用 **「L0 本地离线免费 + L1/L2 云端专训 API 直连」** 双模架构，全面适配 **WorkBuddy、腾讯 SkillHub、OpenClaw / ClawHub、Claude Code、Antigravity、Cursor、Codex** 与 `oh-story`。

---

## 🔀 双模设计（绝非空壳）

| 能力维度 | L0 本地免费模式（免 API Key） | L1/L2 云端专训模式（绑定 `sk-gb-...`） |
|---|---|---|
| **使用门槛** | **0 配置开箱即用**，原稿 100% 不出本机 | 注册赠 **100 体验分**，填专属码再多领 **50 分**（共 **150 分**，可直接 API 调用） |
| **覆盖体裁** | 网文短剧 `novel` / 公众号 `gzh` / 视频口播 `video` | 网文 V2.1 精修 / 公众号无损排版 / 视频口播三大垂类专训模型 |
| **核心引擎** | `scan_local.py` 本地扫描 + 原创 **「四锁三镜去味法」** | 改笔云端专训精修引擎 + 深层语义检测引擎（`/api/v1/*`） |
| **长章与防丢稿** | 自动备份至 `.gaibi_backup/` + 改后防退化复扫 | `>4,000` 字先全章预估积分再安全分块 + 本地断点续传缓存 |
| **审校体验** | 终端输出前后套话数与句长 CV 对比 | 自动返回 `review_url`，一键跳回官网 **双栏红绿逐段 Diff 台** 单段还原/手改 |

---

## ⚡ 30 秒极速上手

### 方式一：WorkBuddy / 腾讯 SkillHub / OpenClaw（零命令行，纯对话接入）
1. 在技能市场搜索安装 **`gaibi-deai-skill`**（不配 Key 即可直接离线润稿）；
2. （推荐解锁云端专训模型）打开 **[改笔 API 与 Skill 中心](https://no.aishownow.cn/?ref=WORKBUDDY&utm_source=skill_readme&utm_medium=quickstart#apikey)** 注册领取 **150 体验积分**（自动填入渠道码 `WORKBUDDY` / `SKILLHUB` / `CLAWHUB`）并点击「+ 创建新密钥」；
3. 直接在聊天框对助手说：
   ```text
   帮我绑定改笔 API Key：sk-gb-粘贴你的密钥
   ```
4. 随后一句话即可调用：
   ```text
   用改笔云端精修帮我把《第03章.md》去 AI 味，锁定人名「林默、苏晴」，改完把官网红绿对照链接发我。
   ```

### 方式二：Claude Code / Antigravity / Codex
```bash
# 1. 克隆到全局或当前写作项目技能目录
git clone https://github.com/soiyu/gaibi-deai-skill.git ~/.claude/skills/gaibi-deai-skill

# 2.（可选）绑定个人 API Key（加密权限保存在 ~/.gaibi/credentials.json，绝不污染小说 Git 仓库）
python ~/.claude/skills/gaibi-deai-skill/scripts/gaibi_api.py auth --save-key sk-gb-你的密钥

# 3. 本地离线扫描（免 Key）或云端专训改写（已绑 Key）
python ~/.claude/skills/gaibi-deai-skill/scripts/scan_local.py --scene novel --input chapter01.md
python ~/.claude/skills/gaibi-deai-skill/scripts/gaibi_api.py rewrite --scene novel --locked "林默" --backup --input chapter01.md --output chapter01_clean.md
```

### 方式三：Cursor 编辑器
将 [`cursor-rules/chinese-deai.mdc`](cursor-rules/chinese-deai.mdc) 复制到项目 `.cursor/rules/` 目录即可在写作与改稿时自动加载「四锁三镜去味法」。

---

## 📦 仓库结构

| 路径 | 说明 |
|---|---|
| [`SKILL.md`](SKILL.md) | 跨平台双模主指令（自动识别 Key 状态、零终端对话绑定、L0/L1/L2 标准执行流） |
| [`scripts/scan_local.py`](scripts/scan_local.py) | 零依赖三体裁 AI 腔 + 句长心电图（CV）+ 伪微动作/退化检测 + `.gaibi_backup/` 备份器 |
| [`scripts/gaibi_api.py`](scripts/gaibi_api.py) | 零依赖 `/api/v1` 客户端（`auth` / `account` / `check` / `rewrite`，支持超 4,000 字预检分块与断点续传） |
| [`scripts/scan_ai_cliches.py`](scripts/scan_ai_cliches.py) | 兼容旧版 CLI 与 `oh-story` 脚本调用的无缝转发入口 |
| [`references/deai-four-locks-and-cases.md`](references/deai-four-locks-and-cases.md) | 原创 **「改笔四锁三镜去味法」** 完整规范与网文/公众号/口播 9 组「改前·改后·保留边界」判例 |
| [`references/chinese-ai-cliche-50.md`](references/chinese-ai-cliche-50.md) | 中文网文 25 项 + 微信公众号 25 项高频机器套话自查表 |
| [`references/api-protocol.md`](references/api-protocol.md) | 改笔 `/api/v1/*` 开放接口完整请求/响应与错误码规范 |
| [`references/oh-story-integration.md`](references/oh-story-integration.md) | 与开源写书框架 `oh-story` 联动的逐章去味收尾指南 |
| [`cursor-rules/chinese-deai.mdc`](cursor-rules/chinese-deai.mdc) | Cursor 专用 `.mdc` 保真去味规则 |

---

## 🎁 各平台读者专属福利邀请码（注册立领 100 + 50 = 150 体验积分）

| 来源平台 | 专属邀请码 | 一键直达领码链接 |
|---|---|---|
| **WorkBuddy** | `WORKBUDDY` | [点击直达（自动填码）](https://no.aishownow.cn/?ref=WORKBUDDY&utm_source=workbuddy&utm_medium=skill#apikey) |
| **腾讯 SkillHub** | `SKILLHUB` | [点击直达（自动填码）](https://no.aishownow.cn/?ref=SKILLHUB&utm_source=skillhub&utm_medium=skill#apikey) |
| **ClawHub / OpenClaw** | `CLAWHUB` | [点击直达（自动填码）](https://no.aishownow.cn/?ref=CLAWHUB&utm_source=clawhub&utm_medium=skill#apikey) |
| **GitHub / Claude Code** | `GITHUB` | [点击直达（自动填码）](https://no.aishownow.cn/?ref=GITHUB&utm_source=github&utm_medium=skill#apikey) |

* 💻 本地 6GB 显存开源 4B 模型：[soiyu/Qwen3.5-4B-Novel-DeAI-v7.3](https://huggingface.co/soiyu/Qwen3.5-4B-Novel-DeAI-v7.3)
* 📖 配套 14 期从 0 到 1 写书教程：[soiyu/ai-novel-writing-handbook](https://github.com/soiyu/ai-novel-writing-handbook) ｜ QQ 交流群：`1125224586`

---

<div align="center">
MIT License · Maintained by <a href="https://no.aishownow.cn/?utm_source=github&utm_medium=readme&utm_campaign=gaibi_deai_v2">改笔（Gaibi）</a>
</div>
