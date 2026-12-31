# 与 `oh-story` 网文写作工作流无缝衔接指南（v2.0 双模版）

如果你正在使用开源网文框架 **`oh-story`**（或任何本地文件夹式 AI 写书工作流）生成章节初稿，推荐在 **成稿 → 剧情审稿 → 去 AI 味终修** 这一环接入 `gaibi-deai-skill v2.0`：

## 推荐逐章收尾链路（每章 1~3 分钟）

1. **方式 A：已绑定改笔 API Key（黄金三章 / 连载主力章推荐）**
   - 先前往 **[改笔 API 与 Skill 中心](https://no.aishownow.cn/?ref=GITHUB&utm_source=github&utm_medium=skill_ref&utm_campaign=gaibi-deai-skill&utm_content=oh-story-apikey#apikey)** 免费领 **150 体验积分**（注册 100 + 专属码 `GITHUB` 多领 50 分）并绑定密钥：
     ```bash
     python scripts/gaibi_api.py auth --save-key sk-gb-你的密钥
     ```
   - 对写好的 `正文/第01章.md` 一键调用改笔云端网文专训精修模型（超过 4,000 字的大章会自动预检总积分并按自然段安全分块）：
     ```bash
     python scripts/gaibi_api.py rewrite \
       --scene novel \
       --intensity deep \
       --locked "主角名,关键功法,核心地名" \
       --backup \
       --input 正文/第01章.md \
       --output 正文/第01章.md
     ```
   - 点击终端输出的 `review_url`（`https://no.aishownow.cn/#diff/tsk_...`），即可在网页双栏红绿 Diff 台逐段复核或单段一键还原。

2. **方式 B：未配 Key 纯本地离线精修（日常草稿 / 零联网环境）**
   - 前置扫描并自动创建 `.gaibi_backup/` 快照：
     ```bash
     python scripts/scan_local.py --scene novel --input 正文/第01章.md --backup
     ```
   - 由当前 Agent 按 `SKILL.md` 与 `references/deai-four-locks-and-cases.md` 的 **「改笔四锁三镜去味法」** 原地精修（锁定人物卡、战力账本与伏笔触发点，拒绝砍成小白流水账，拒绝硬塞伪人味微动作）；
   - 改后复跑 `python scripts/scan_local.py --scene novel --input 正文/第01章.md` 验收套话清零与句长 CV。

> 配套 14 期从 0 到 1 教程与全套模板：[AI 实战写网文开源手册](https://github.com/soiyu/ai-novel-writing-handbook) ｜ [免梯子在线教程专区](https://no.aishownow.cn/#tutorials)
