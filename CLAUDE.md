# CLAUDE.md — Gaibi Chinese De-AI Skill v2.1 Instructions

When the user asks to remove AI flavor ("去AI味", "降朱雀AI率", "润色网文", "公众号去机器味", "口播稿去AI腔") or bind a Gaibi API Key ("绑定改笔 API Key"):

1. Read `SKILL.md` first. If the user provides `sk-gb-...`, run `python scripts/gaibi_api.py auth --save-key <KEY>` (stored in `~/.gaibi/credentials.json` with `0600` permissions).
2. If an API Key is configured (`python scripts/gaibi_api.py auth --status`), use `python scripts/gaibi_api.py rewrite --scene <novel|gzh|video> --backup ...` (which preflights `/api/v1/estimate` and safely chunks `>4,000` char chapters) and always give the user the returned `review_url` (`https://no.aishownow.cn/#diff/tsk_...`).
3. **Anti-Reroll & Chunking Rule (Mandatory)**: Never loop `check -> rewrite` or switch `deep`/`standard`/`light` to chase an impossible "100% human" detector score (max **1 cloud round** per chapter; never pass `--allow-reroll` unless the user explicitly asks). Never slice text into `<300`-char fragments for cloud calls (billing rounds up per 100 chars and loses context); submit 1,000–3,500 char blocks or full chapters, and handle tiny localized tweaks via `review_url` or free local L0 mode.
4. If no API Key is configured, run `python scripts/scan_local.py --scene <novel|gzh|video> --input <file> --backup`, rewrite following `references/deai-four-locks-and-cases.md` (preserving facts, epistemic modality, POV, Markdown layout, and literary imagery without fake micro-actions), and re-run `scan_local.py` to verify.
