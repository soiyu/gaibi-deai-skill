# 改笔开放接口（`/api/v1`）原生协议规范

> 本规范供 `scripts/gaibi_api.py` 及第三方写作工具 / Agent 工作流直接调用。改笔采用原生异步长文本 REST 接口，无需安装任何第三方 SDK。

## 1. 认证与基础信息

- **Base URL**：`https://no.aishownow.cn/api/v1`
- **认证请求头**（二选一）：
  - `Authorization: Bearer sk-gb-<40位十六进制>`（推荐）
  - `X-API-Key: sk-gb-<40位十六进制>`
- **Skill 版本检测与自动提醒**：客户端每次请求携带 `User-Agent: gaibi-deai-skill/<ver>` 与 `X-Gaibi-Skill-Version: <ver>`。若客户端低于服务端最新推荐版本（可通过 `GET /api/public/skill-latest` 免鉴权查询），后端会在响应头附带 `X-Gaibi-Skill-Latest`、`X-Gaibi-Skill-Upgrade: true`，并在 `/account`、`/estimate`、`/check`、`/rewrite` 响应体内附带 `skill_update` 对象（含 `upgrade_command` 与 GitHub/Gitee 双源地址），供客户端通过 `python scripts/gaibi_api.py upgrade` 一键原地升级。
- **权限隔离说明**：`sk-gb-...` 个人密钥仅可访问 `/api/v1/*` 下的去 AI 味精修与检测接口，与官网密码修改、支付订单及后台管理完全物理隔离；用户在官网 `https://no.aishownow.cn/#apikey` 点击「作废」后毫秒级断流。
- **免费体验积分支持**：新用户注册赠 `100` 体验积分（填写渠道专属邀请码 `WORKBUDDY` / `SKILLHUB` / `CLAWHUB` / `GITHUB` 额外多领 `50` 体验积分，合计 `150` 分，72 小时内有效），可直接通过个人 API Key 调用。
- **统一并发约定**：全等级普通账号（免费版 / Plus / Pro）单账号同时在途（`queued` + `running`）API 改写任务统一上限为 **`1` 篇**；超长章节请通过 `scripts/gaibi_api.py rewrite` 自动串行分块提交。
- **整篇任务合并计费与保底规则**：单次改写正文须满足 **`50 ~ 4,000` 字**（低于 50 字返回 `400 TEXT_TOO_SHORT`）；按每 100 字向上取整计费，**单笔独立调用保底最低扣 2 积分**。同一篇多块调用传入相同 `job_id` 时，后端会**按该任务组累计整体总字数扣分**（消除分块边界重复向上取整损耗，单组支持 24 小时内最多 60 块 / 10 万字）。开发者自行编写脚本直调 API 时请务必自查字数与扣分明细，切勿拆成短句循环调用。同时，平台深层检测为自研校准模型参考分，并不等同外部平台真实分数，处于可控安全放行区间即直接放行，**严禁 Agent 无限循环重抽**。

---

## 2. 接口清单

### 2.1 查询账号余额与限额：`GET /api/v1/account`
返回当前账号可用积分池（`permanent` 永久分、`member` 会员分、`trial` 体验分、`usable_via_api` API 可用总分）、当前密钥消费统计与消费上限（`effective_available`）、单账号并发（`user_concurrency`）及今日剩余检测次数（`check_remaining_today`）。

### 2.2 查询支持体裁与计费标准：`GET /api/v1/models`
返回三大专训体裁：
- `novel`（别名 `gaibi-novel`）：网文小说 / 短剧剧本精修（支持 `intensity`: `light` / `standard` / `deep`；`paragraph_mode`: `smart` / `preserve`）
- `gzh`（别名 `gaibi-gzh`）：微信公众号 / 深度专栏无损排版精修（原位锁定 Markdown 标题、粗体、引用、列表与 Emoji）
- `video`（别名 `gaibi-video`）：短视频口播 / 解说词精修（保留互动称呼、圈层热词与朗读气口）

### 2.3 提交前积分预估（支持多块整篇合并计费预检）：`POST /api/v1/estimate`
**请求体**：
```json
{
  "scene": "novel",
  "job_id": "job_ch03_optional",
  "chunks": ["第一块正文...", "第二块正文..."]
}
```
**响应重点字段**：
- `points_estimated`：预计总消耗积分（按所有分块**合并后的整体总字数**计费；传入已有 `job_id` 时自动扣除该任务组已计费字数，仅返回增量补扣分）
- `effective_available`：考虑账号余额与当前 API Key `points_limit` 后的实际可用积分
- `affordable`：`true` / `false`
- `reason`：不可负担时的原因码（`INSUFFICIENT_POINTS` / `KEY_LIMIT_EXCEEDED` / `API_TRIAL_POINTS_DISABLED`）及对应的 `topup_url` / `manage_url`。
- `billing_tip`（可选）：当存在 `< 200` 字的极短分块时自动返回的省分与上下文连贯性提醒。

### 2.4 云端深层 AI 味检测（含可控安全分数线）：`POST /api/v1/check`
**请求体**：
```json
{
  "scene": "novel",
  "text": "待检测中文正文（至少 60 个有效字，单次上限 3,000 字）"
}
```
- 不消耗改写积分，按账号每日配额计次（免费账号默认 `10` 次/天，会员或充值用户默认 `100` 次/天；24 小时内完全相同文本命中缓存不重复扣次）。
- **可控分数线与自动止损字段**（供 Agent 直接读取判定，无需猜测阈值）：
  - `pass`（`bool`）：综合 AI 倾向分处于安全人工区间且无重度 AI 段落时为 `true`；
  - `recommended_action`：`publish_ok`（直接放行，严禁再改）/ `rewrite_once_or_manual`（轻度疑似，未改过可整块精修 1 轮，已改过则只手改）/ `rewrite_once`（显著 AI，整块单轮精修 1 次）；
  - `max_cloud_rewrites`：`0`（已达安全线）或 `1`（最多 1 轮，严禁无限重抽）；
  - `safe_band`：`{ pass_max_pct, borderline_max_pct, current_pct, zone, label, explanation }`（经实测对照校准后网文默认安全线 `≤ 28%`、公众号默认 `≤ 35%`、显著 AI 警戒线 `≥ 45%`，由服务端热配置统一校准）。

### 2.5 提交异步去 AI 味精修任务：`POST /api/v1/rewrite`
**请求体**：
```json
{
  "title": "第三章 夜探旧宅",
  "scene": "novel",
  "intensity": "deep",
  "paragraph_mode": "smart",
  "locked_terms": ["林默", "青冥剑"],
  "job_id": "job_ch03_a1b2c3d4",
  "idempotency_key": "skill_ch03_chunk1",
  "text": "50 ~ 4,000 字待精修正文"
}
```
**成功响应（`200 OK`）**：
```json
{
  "ok": true,
  "task_id": "tsk_8f91c2a01b2e3d4f",
  "status": "queued",
  "scene": "novel",
  "source_chars": 3120,
  "points_estimated": 64,
  "points_remaining": 86,
  "poll_url": "https://no.aishownow.cn/api/v1/tasks/tsk_8f91c2a01b2e3d4f",
  "review_url": "https://no.aishownow.cn/#diff/tsk_8f91c2a01b2e3d4f",
  "topup_url": "https://no.aishownow.cn/#plans?utm_source=api&utm_medium=skill"
}
```

### 2.6 轮询任务进度与成稿：`GET /api/v1/tasks/{task_id}`
- 建议轮询间隔：`2.5s ~ 4.0s`（读接口限流 60 次/分钟）。
- `status`:
  - `queued` / `running`：继续轮询，可读取 `phase_pct` 与 `status_message`；
  - `completed`：`result_text` 返回完整精修成稿，`points_charged` 为实扣积分，`review_url` 可直接在浏览器打开双栏红绿逐段 Diff 台；
  - `failed` / `blocked` / `cancelled`：预冻积分与密钥额度均已自动全额退回。

### 2.7 取消排队中任务：`POST /api/v1/tasks/{task_id}/cancel`
- 仅 `status = "queued"` 的任务可取消，取消后预冻积分立即原路退回。

---

## 3. 标准错误码与 Agent 交互指引

| HTTP 状态码 | `code` | Agent 应向用户展示的处理建议 |
|---|---|---|
| `400` | `TEXT_TOO_SHORT` | 单次改写正文不足 `50` 字，请合并相邻段落至 `1,000 ~ 3,500` 字整块提交；局部短句请通过网页红绿对照台或本地 L0 模式微调 |
| `401` | `MISSING_API_KEY` / `INVALID_API_KEY` | 提示用户前往 `https://no.aishownow.cn/#apikey` 生成新密钥，并在对话框发送 `帮我绑定改笔 API Key：sk-gb-...` |
| `402` | `INSUFFICIENT_POINTS` | 展示所需积分与当前余额，附上响应中的 `topup_url`（¥6.9 起加油包永久不过期），或询问用户是否改走 L0 本地离线精修 |
| `403` | `KEY_LIMIT_EXCEEDED` | 当前 API Key 触发了用户自设的积分消费上限，引导前往 `manage_url` 调高或取消上限 |
| `403` | `API_TRIAL_POINTS_DISABLED` | 免费体验分当前仅限网页端使用，引导前往 `web_url` 网页改写台免费使用，或通过 `topup_url` 充值任意永久积分包解锁 API |
| `426` | `UPGRADE_REQUIRED` | 本地 Skill 低于最低兼容版本，立即执行 `python scripts/gaibi_api.py upgrade`（或 `git pull --ff-only origin main`）升级后再重试 |
| `429` | `USER_API_CONCURRENCY_LIMIT` | 单账号同时限运行 1 篇 API 任务，等待上一篇完成后自动继续串行提交 |
| `429` | `FREE_API_BUSY` / `DAILY_CHECK_LIMIT` | 免费 API 通道繁忙或今日检测次数用尽，可跳往 `web_url` 网页端处理或升级会员 |
