#!/usr/bin/env python3
"""Gaibi Open API v1 Zero-Dependency Client for AI Agents (WorkBuddy / SkillHub / ClawHub / Claude Code).

Features:
- 100% Python 3 standard library (zero pip install required)
- Conversational one-command credential binding to ~/.gaibi/credentials.json (0600 permissions, never inside git repo)
- UTF-8 stdout forced + utf-8-sig BOM-safe file reading for Windows GBK terminals & Notepad files
- Preflight /api/v1/estimate before multi-chunk (>4,000 chars) rewrites so insufficient balance aborts cleanly before partial deduction
- Structure-safe splitting (Markdown heading & code-fence aware for gzh; paragraph-boundary aware for novel/video)
- Resumable local chunk cache (~/.gaibi/cache/) so network retries never double-charge completed chunks
- Always prints clickable review_url (https://no.aishownow.cn/#diff/<task_id>) for side-by-side red/green Diff editing
"""

from __future__ import annotations

import argparse
import hashlib
import io
import json
import os
from pathlib import Path
import re
import shutil
import stat
import subprocess
import sys
import tempfile
import time
from typing import Any, Dict, List, Optional, Tuple
import urllib.error
import urllib.request
import zipfile

from scan_local import backup_file, read_text_safe

SKILL_VERSION = "2.3.1"
DEFAULT_BASE_URL = "https://no.aishownow.cn/api/v1"
DEFAULT_SKILL_LATEST_URL = "https://no.aishownow.cn/api/public/skill-latest"
SKILL_REPO_GITHUB = "https://github.com/soiyu/gaibi-deai-skill"
SKILL_REPO_GITEE = "https://gitee.com/soi_yu/gaibi-deai-skill"
DEFAULT_WEB_SIGNUP = "https://no.aishownow.cn/?utm_source=skill&utm_medium=cli&utm_campaign=gaibi_deai_v2#apikey"
MIN_INPUT_CHARS = 50
MAX_SINGLE_CHUNK_CHARS = 4000
TARGET_CHUNK_MIN = 2800
TARGET_CHUNK_MAX = 3600
SHORT_CHUNK_WARN_CHARS = 200
REROLL_GUARD_WINDOW_SEC = 86400
_UPDATE_NOTICE_SHOWN = False


def _ensure_utf8_stdio() -> None:
    for stream_name in ("stdout", "stderr"):
        stream = getattr(sys, stream_name, None)
        if stream is not None and hasattr(stream, "reconfigure"):
            try:
                stream.reconfigure(encoding="utf-8", errors="replace")
            except Exception:
                pass
        elif stream is not None and hasattr(stream, "buffer"):
            try:
                setattr(
                    sys,
                    stream_name,
                    io.TextIOWrapper(stream.buffer, encoding="utf-8", errors="replace"),
                )
            except Exception:
                pass


def _gaibi_home() -> Path:
    custom = os.environ.get("GAIBI_HOME", "").strip()
    if custom:
        return Path(custom).expanduser().resolve()
    return Path.home() / ".gaibi"


def _cred_path() -> Path:
    return _gaibi_home() / "credentials.json"


def _cache_dir() -> Path:
    return _gaibi_home() / "cache"


def _mask_key(raw: str) -> str:
    s = raw.strip()
    if len(s) <= 14:
        return "sk-gb-****"
    return f"{s[:10]}****{s[-4:]}"


def load_credentials() -> Tuple[str, str, str]:
    """Return (api_key, base_url, source)."""
    env_key = os.environ.get("GAIBI_API_KEY", "").strip()
    env_base = os.environ.get("GAIBI_API_BASE", "").strip()
    file_key = ""
    file_base = ""
    cp = _cred_path()
    if cp.is_file():
        try:
            data = json.loads(cp.read_text(encoding="utf-8"))
            file_key = str(data.get("api_key", "")).strip()
            file_base = str(data.get("api_base", "")).strip()
        except Exception:
            pass
    api_key = env_key or file_key
    base_url = (env_base or file_base or DEFAULT_BASE_URL).rstrip("/")
    source = "env:GAIBI_API_KEY" if env_key else (str(cp) if file_key else "none")
    return api_key, base_url, source


def save_credentials(api_key: str, base_url: Optional[str] = None) -> Path:
    clean_key = api_key.strip()
    if not clean_key.startswith("sk-gb-") or len(clean_key) < 20:
        raise ValueError("无效的改笔 API Key 格式（应以 sk-gb- 开头）")
    home = _gaibi_home()
    home.mkdir(parents=True, exist_ok=True)
    cp = _cred_path()
    existing: Dict[str, Any] = {}
    if cp.is_file():
        try:
            existing = json.loads(cp.read_text(encoding="utf-8"))
        except Exception:
            existing = {}
    existing["api_key"] = clean_key
    if base_url and base_url.strip():
        existing["api_base"] = base_url.strip().rstrip("/")
    elif "api_base" not in existing:
        existing["api_base"] = DEFAULT_BASE_URL
    cp.write_text(json.dumps(existing, ensure_ascii=False, indent=2), encoding="utf-8")
    try:
        os.chmod(cp, stat.S_IRUSR | stat.S_IWUSR)
    except Exception:
        pass
    return cp


def clear_credentials() -> bool:
    cp = _cred_path()
    if cp.exists():
        cp.unlink()
        return True
    return False


class GaibiAPIError(Exception):
    def __init__(self, status: int, code: str, detail: str, payload: Optional[Dict[str, Any]] = None):
        super().__init__(detail)
        self.status = status
        self.code = code
        self.detail = detail
        self.payload = payload or {}


def _parse_semver(ver: str) -> Optional[Tuple[int, int, int]]:
    clean = ver.strip().lower().lstrip("v")
    if not clean:
        return None
    clean = re.split(r"[-+]", clean, maxsplit=1)[0]
    parts = clean.split(".")
    if not parts or len(parts) > 4:
        return None
    nums: List[int] = []
    for p in parts[:3]:
        if not p.isdigit():
            return None
        nums.append(int(p))
    while len(nums) < 3:
        nums.append(0)
    return (nums[0], nums[1], nums[2])


def _is_version_older(current: str, latest: str) -> bool:
    c = _parse_semver(current)
    l = _parse_semver(latest)
    return bool(c is not None and l is not None and c < l)


def _derive_skill_latest_url(base_url: str) -> str:
    clean = (base_url or DEFAULT_BASE_URL).strip().rstrip("/")
    if clean.endswith("/api/v1"):
        return clean[:-3] + "/public/skill-latest"
    return DEFAULT_SKILL_LATEST_URL


def _maybe_print_skill_update_notice(parsed: Dict[str, Any], resp_headers: Any = None) -> None:
    global _UPDATE_NOTICE_SHOWN
    if _UPDATE_NOTICE_SHOWN:
        return
    upd = parsed.get("skill_update") if isinstance(parsed, dict) else None
    if isinstance(upd, dict) and upd.get("upgrade_recommended"):
        _UPDATE_NOTICE_SHOWN = True
        cur = upd.get("current_version") or SKILL_VERSION
        latest = upd.get("latest_version") or "最新版"
        msg = upd.get("message") or f"发现改笔 Skill 新版本 v{latest}（当前 v{cur}）。"
        cmd = upd.get("upgrade_command") or "python scripts/gaibi_api.py upgrade"
        print(f"\n[改笔 Skill 升级提醒] {msg}", file=sys.stderr)
        print(f"  -> 一键原地升级: {cmd}", file=sys.stderr)
        return
    if resp_headers is not None:
        flag = str(resp_headers.get("X-Gaibi-Skill-Upgrade", "")).strip().lower()
        latest = str(resp_headers.get("X-Gaibi-Skill-Latest", "")).strip()
        if flag == "true" and latest:
            _UPDATE_NOTICE_SHOWN = True
            print(
                f"\n[改笔 Skill 升级提醒] 当前版本 v{SKILL_VERSION} 已有新版 v{latest}，"
                "建议执行 `python scripts/gaibi_api.py upgrade` 一键升级。",
                file=sys.stderr,
            )


def api_request(
    method: str,
    path: str,
    api_key: str,
    base_url: str,
    body: Optional[Dict[str, Any]] = None,
    timeout: int = 45,
) -> Dict[str, Any]:
    url = f"{base_url.rstrip('/')}/{path.lstrip('/')}"
    data: Optional[bytes] = None
    headers = {
        "Authorization": f"Bearer {api_key}",
        "Accept": "application/json",
        "User-Agent": f"gaibi-deai-skill/{SKILL_VERSION}",
        "X-Gaibi-Skill-Version": SKILL_VERSION,
    }
    if body is not None:
        data = json.dumps(body, ensure_ascii=False).encode("utf-8")
        headers["Content-Type"] = "application/json; charset=utf-8"

    req = urllib.request.Request(url, data=data, headers=headers, method=method.upper())
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw = resp.read().decode("utf-8", errors="replace")
            parsed = json.loads(raw) if raw.strip() else {}
            _maybe_print_skill_update_notice(parsed, resp.headers)
            return parsed
    except urllib.error.HTTPError as err:
        raw_err = ""
        try:
            raw_err = err.read().decode("utf-8", errors="replace")
        except Exception:
            pass
        parsed: Dict[str, Any] = {}
        if raw_err.strip():
            try:
                parsed = json.loads(raw_err)
            except Exception:
                parsed = {}
        code = str(parsed.get("code") or f"HTTP_{err.code}")
        detail = str(parsed.get("detail") or parsed.get("error") or parsed.get("message") or raw_err or err.reason)
        raise GaibiAPIError(err.code, code, detail, parsed) from None
    except urllib.error.URLError as err:
        raise GaibiAPIError(0, "NETWORK_ERROR", f"连接改笔云端接口失败: {err.reason}") from None


def split_blocks_preserving_seps(text: str, scene: str) -> List[Tuple[str, str]]:
    """Split text into atomic blocks (block_text, trailing_separator) without breaking Markdown code fences."""
    norm = text.replace("\r\n", "\n")
    if scene == "gzh" and "```" in norm:
        tokens: List[Tuple[str, str]] = []
        pos = 0
        fence_re = re.compile(r"```[\s\S]*?```")
        for m in fence_re.finditer(norm):
            before = norm[pos : m.start()]
            if before:
                tokens.extend(_split_plain_paras(before))
            end_pos = m.end()
            sep_m = re.match(r"[ \t]*\n(?:\s*\n)*", norm[end_pos:])
            sep = sep_m.group(0) if sep_m else ""
            tokens.append((m.group(0), sep))
            pos = end_pos + len(sep)
        if pos < len(norm):
            tokens.extend(_split_plain_paras(norm[pos:]))
        return [(b, s) for b, s in tokens if b]
    return _split_plain_paras(norm)


def _split_plain_paras(segment: str) -> List[Tuple[str, str]]:
    parts: List[Tuple[str, str]] = []
    pos = 0
    sep_re = re.compile(r"\n(?:[ \t]*\n)+|\n")
    for m in sep_re.finditer(segment):
        blk = segment[pos : m.start()]
        if blk:
            parts.append((blk, m.group(0)))
        elif parts:
            prev_b, prev_s = parts[-1]
            parts[-1] = (prev_b, prev_s + m.group(0))
        pos = m.end()
    tail = segment[pos:]
    if tail:
        parts.append((tail, ""))
    return parts


def _split_oversized_block(block: str, max_len: int = TARGET_CHUNK_MAX) -> List[Tuple[str, str]]:
    """Fallback sentence-boundary split when a single giant paragraph exceeds 4,000 chars."""
    if len(block) <= MAX_SINGLE_CHUNK_CHARS:
        return [(block, "")]
    pieces: List[Tuple[str, str]] = []
    cur = ""
    for sent in re.findall(r"[^。！？!?；;\n]+[。！？!?；;\n]*", block):
        if len(sent) > MAX_SINGLE_CHUNK_CHARS:
            if cur:
                pieces.append((cur, ""))
                cur = ""
            for idx in range(0, len(sent), max_len):
                pieces.append((sent[idx : idx + max_len], ""))
            continue
        if cur and len(cur) + len(sent) > max_len:
            pieces.append((cur, ""))
            cur = sent
        else:
            cur += sent
    if cur:
        pieces.append((cur, ""))
    return pieces


def build_chunks(text: str, scene: str) -> List[Tuple[str, str]]:
    """Split arbitrary length manuscript into safe <= 4,000 char chunks: [(chunk_body, trailing_sep)]."""
    stripped = text.strip()
    if len(stripped) <= MAX_SINGLE_CHUNK_CHARS:
        return [(stripped, "")]

    raw_blocks = split_blocks_preserving_seps(stripped, scene)
    blocks: List[Tuple[str, str]] = []
    for blk, sep in raw_blocks:
        if len(blk) > MAX_SINGLE_CHUNK_CHARS:
            sub = _split_oversized_block(blk)
            for idx, (sb, _) in enumerate(sub):
                blocks.append((sb, sep if idx == len(sub) - 1 else ""))
        else:
            blocks.append((blk, sep))

    chunks: List[Tuple[str, str]] = []
    cur_parts: List[str] = []
    cur_seps: List[str] = []
    cur_len = 0

    def flush() -> None:
        nonlocal cur_parts, cur_seps, cur_len
        if not cur_parts:
            return
        body = ""
        for idx, p in enumerate(cur_parts):
            body += p
            if idx < len(cur_parts) - 1:
                body += cur_seps[idx]
        trail = cur_seps[-1] if cur_seps else "\n\n"
        chunks.append((body, trail))
        cur_parts = []
        cur_seps = []
        cur_len = 0

    heading_re = re.compile(r"^#{1,3}\s+\S")
    for blk, sep in blocks:
        add_len = len(blk) + (len(cur_seps[-1]) if cur_seps else 0)
        is_heading = scene == "gzh" and bool(heading_re.match(blk.lstrip()))
        if cur_parts and (
            cur_len + add_len > MAX_SINGLE_CHUNK_CHARS
            or (is_heading and cur_len >= TARGET_CHUNK_MIN // 2)
            or (cur_len >= TARGET_CHUNK_MAX)
        ):
            flush()
        cur_parts.append(blk)
        cur_seps.append(sep)
        cur_len = sum(len(x) for x in cur_parts) + sum(len(x) for x in cur_seps[:-1])

    flush()

    # Balance tiny trailing chunk (< MIN_INPUT_CHARS) so multi-chunk chapters never hit 400 TEXT_TOO_SHORT
    if len(chunks) >= 2 and len(chunks[-1][0].strip()) < MIN_INPUT_CHARS:
        prev_body, prev_sep = chunks[-2]
        last_body, last_sep = chunks[-1]
        merged = prev_body + prev_sep + last_body
        if len(merged) <= MAX_SINGLE_CHUNK_CHARS:
            chunks[-2] = (merged, last_sep)
            chunks.pop()
        else:
            mid = len(merged) // 2
            split_at = merged.rfind("\n", MIN_INPUT_CHARS, mid + 300)
            if split_at < MIN_INPUT_CHARS or len(merged) - split_at < MIN_INPUT_CHARS:
                split_at = mid
            left_body = merged[:split_at].rstrip()
            right_body = merged[split_at:].lstrip()
            sep_between = merged[len(left_body) : len(merged) - len(right_body)] or "\n\n"
            if len(left_body) >= MIN_INPUT_CHARS and len(right_body) >= MIN_INPUT_CHARS and len(left_body) <= MAX_SINGLE_CHUNK_CHARS and len(right_body) <= MAX_SINGLE_CHUNK_CHARS:
                chunks[-2] = (left_body, sep_between)
                chunks[-1] = (right_body, last_sep)
    return chunks


def _print_api_error(err: GaibiAPIError) -> None:
    print(f"[改笔云端接口错误] ({err.status} {err.code}) {err.detail}", file=sys.stderr)
    if err.code == "UPGRADE_REQUIRED":
        print("  -> 一键原地升级 Skill: python scripts/gaibi_api.py upgrade", file=sys.stderr)
    topup = err.payload.get("topup_url")
    manage = err.payload.get("manage_url")
    web = err.payload.get("web_url")
    if topup:
        print(f"  -> 充值积分 / 升级会员: {topup}", file=sys.stderr)
    if manage:
        print(f"  -> 管理密钥额度上限: {manage}", file=sys.stderr)
    if web and not topup:
        print(f"  -> 前往改笔官网: {web}", file=sys.stderr)


def _require_key_or_guide(args_base: Optional[str] = None) -> Tuple[str, str]:
    api_key, base_url, _ = load_credentials()
    if args_base:
        base_url = args_base.rstrip("/")
    if not api_key:
        print(
            "[未检测到改笔 API Key]\n"
            "  1) 免费领取 100~150 体验积分并生成 Key: " + DEFAULT_WEB_SIGNUP + "\n"
            "  2) 一句话保存 Key: python scripts/gaibi_api.py auth --save-key sk-gb-你的密钥\n"
            "  3) 若暂不配 Key，可直接使用本地免费扫描与「四锁三镜去味法」: python scripts/scan_local.py --input <文件>",
            file=sys.stderr,
        )
        raise SystemExit(2)
    return api_key, base_url


def cmd_auth(args: argparse.Namespace) -> int:
    if args.clear:
        removed = clear_credentials()
        print("已清除本机保存的改笔 API Key。" if removed else "本机当前未保存改笔 API Key。")
        return 0

    if args.save_key:
        try:
            saved_path = save_credentials(args.save_key, args.base_url)
        except ValueError as exc:
            print(f"保存失败: {exc}", file=sys.stderr)
            return 1
        api_key, base_url, _ = load_credentials()
        print(f"✓ 已安全保存改笔 API Key（{_mask_key(api_key)}）至 {saved_path}")
        try:
            acc = api_request("GET", "/account", api_key, base_url)
            pts = acc.get("points", {})
            lim = acc.get("limits", {})
            print(
                f"✓ 连接验证成功！账号: {acc.get('username')} (ID:{acc.get('uid')}) | "
                f"API可用积分: {pts.get('usable_via_api', 0)} (体验分 {pts.get('trial', 0)} / 永久分 {pts.get('permanent', 0)}) | "
                f"今日剩余检测: {lim.get('check_remaining_today', 0)}/{lim.get('check_per_day', 0)} 次"
            )
            return 0
        except GaibiAPIError as err:
            _print_api_error(err)
            return 1

    api_key, base_url, source = load_credentials()
    out = {
        "configured": bool(api_key),
        "masked_key": _mask_key(api_key) if api_key else "",
        "source": source,
        "api_base": base_url,
        "signup_url": DEFAULT_WEB_SIGNUP,
    }
    if args.json:
        print(json.dumps(out, ensure_ascii=False, indent=2))
    else:
        if api_key:
            print(f"[已配置] 密钥={out['masked_key']} | 来源={source} | 接口={base_url}")
        else:
            print(f"[未配置] 当前处于 L0 离线免费模式。前往领取免费体验积分与 API Key: {DEFAULT_WEB_SIGNUP}")
    return 0


def cmd_account(args: argparse.Namespace) -> int:
    api_key, base_url = _require_key_or_guide(args.base_url)
    try:
        acc = api_request("GET", "/account", api_key, base_url)
    except GaibiAPIError as err:
        _print_api_error(err)
        return 1

    if args.json:
        print(json.dumps(acc, ensure_ascii=False, indent=2))
        return 0

    pts = acc.get("points", {})
    key_info = acc.get("api_key", {})
    lim = acc.get("limits", {})
    urls = acc.get("urls", {})
    print(f"[改笔账号状态] {acc.get('username')} (ID: {acc.get('uid')}) | 等级: {acc.get('tier')}")
    print(
        f"  - API 可用积分: {pts.get('usable_via_api', 0)} "
        f"(当前密钥有效额度: {key_info.get('effective_available', 0)} | 永久分: {pts.get('permanent', 0)} | "
        f"会员分: {pts.get('member', 0)} | 体验分: {pts.get('trial', 0)})"
    )
    print(
        f"  - 当前密钥累计: 已用 {key_info.get('points_used', 0)} 分 | 处理中 {key_info.get('points_frozen', 0)} 分 | "
        f"上限: {key_info.get('points_limit') or '不限'}"
    )
    print(
        f"  - 并发与限额: 单账号统一并发 {lim.get('user_concurrency', 1)} 篇 | "
        f"写频率 {lim.get('write_rpm', 6)} 次/分钟 | 今日检测剩余 {lim.get('check_remaining_today', 0)}/{lim.get('check_per_day', 10)} 次"
    )
    print(f"  - 密钥与充值: {urls.get('manage_keys')} | {urls.get('topup')}")
    return 0


def cmd_check(args: argparse.Namespace) -> int:
    api_key, base_url = _require_key_or_guide(args.base_url)
    text = read_text_safe(args.input).strip()
    if not text:
        print("待检测正文为空", file=sys.stderr)
        return 1

    # /api/v1/check supports up to 3,000 chars per call; take representative window if oversized
    sample = text[:3000] if len(text) > 3000 else text
    try:
        res = api_request("POST", "/check", api_key, base_url, {"scene": args.scene, "text": sample})
    except GaibiAPIError as err:
        _print_api_error(err)
        return 1

    if args.json:
        print(json.dumps(res, ensure_ascii=False, indent=2))
        return 0

    lim = res.get("limits", {})
    sb = res.get("safe_band") or {}
    is_pass = bool(res.get("pass"))
    rec_act = res.get("recommended_action") or ("publish_ok" if is_pass else "rewrite_once")
    max_rw = res.get("max_cloud_rewrites", 0 if is_pass else 1)
    v_title = res.get("verdict_title") or res.get("verdict_label") or res.get("verdict_level")
    print(
        f"[改笔云端深层检测] 引擎={res.get('engine')} | 结论={v_title} ({res.get('verdict_level')}) | "
        f"综合AI风险={res.get('ai_risk_pct')}% | 重度AI段={res.get('hard_ai_ratio')}% | 疑似AI段={res.get('suspected_ratio')}% | 自然人类段={res.get('human_ratio')}%"
    )
    if sb:
        pass_tag = "PASS（安全人工区间，直接放行，无需调用 rewrite）" if is_pass else f"未达安全线（建议操作={rec_act}，云端最多精修 {max_rw} 轮，禁止循环重抽）"
        print(
            f"  - 可控分数线判定: {pass_tag} | "
            f"安全线 ≤ {sb.get('pass_max_pct')}% / 轻度疑似 {sb.get('pass_max_pct')}%~{sb.get('borderline_max_pct')}% / 显著AI ≥ {sb.get('borderline_max_pct')}%"
        )
    print(
        f"  - 切片窗口: {res.get('window_count', '-')} 段 | 高频套话命中: {res.get('cliche_count', 0)} 处 | "
        f"今日剩余检测: {lim.get('remaining_today', '-')}/{lim.get('per_day', '-')} 次"
        + (" (命中缓存未扣次数)" if res.get("cached") else "")
    )
    summary_txt = res.get("verdict_summary") or res.get("summary")
    if summary_txt:
        print(f"  - 诊断建议: {summary_txt}")
    return 0


def _chunk_cache_file(sig: str) -> Path:
    cdir = _cache_dir()
    cdir.mkdir(parents=True, exist_ok=True)
    return cdir / f"rw_{sig}.json"


def _body_history_file(body_sig: str) -> Path:
    cdir = _cache_dir()
    cdir.mkdir(parents=True, exist_ok=True)
    return cdir / f"body_{body_sig}.json"


def _load_recent_body_history(body_sig: str) -> Optional[Dict[str, Any]]:
    fp = _body_history_file(body_sig)
    if not fp.is_file():
        return None
    try:
        obj = json.loads(fp.read_text(encoding="utf-8"))
        ts = float(obj.get("ts") or 0)
        if ts > 0 and (time.time() - ts) <= REROLL_GUARD_WINDOW_SEC:
            return obj
    except Exception:
        return None
    return None


def _save_body_history(body_sig: str, payload: Dict[str, Any]) -> None:
    try:
        _body_history_file(body_sig).write_text(
            json.dumps(payload, ensure_ascii=False),
            encoding="utf-8",
        )
    except Exception:
        pass


def cmd_rewrite(args: argparse.Namespace) -> int:
    api_key, base_url = _require_key_or_guide(args.base_url)
    raw_text = read_text_safe(args.input)
    stripped_input = raw_text.strip()
    if not stripped_input:
        print("待改写正文为空", file=sys.stderr)
        return 1

    if len(stripped_input) < MIN_INPUT_CHARS:
        err_msg = (
            f"输入正文太短（单次改写至少 {MIN_INPUT_CHARS} 字，当前仅 {len(stripped_input)} 字）。"
            "过短片段既缺少上下文影响去 AI 味连贯性，又会触发每 100 字保底计费（最低 2 积分）；"
            "请合并相邻段落至 1,000~3,500 字整块提交，局部几十个字微调请直接使用网页对照台或本地 L0 模式。"
        )
        if args.json:
            print(json.dumps({"ok": False, "code": "TEXT_TOO_SHORT", "detail": err_msg}, ensure_ascii=False, indent=2))
        else:
            print(f"[字数不足拦截：TEXT_TOO_SHORT] {err_msg}", file=sys.stderr)
        return 1

    short_warning: Optional[str] = None
    if len(stripped_input) < SHORT_CHUNK_WARN_CHARS:
        short_warning = (
            f"当前提交仅 {len(stripped_input)} 字（不足 {SHORT_CHUNK_WARN_CHARS} 字）。改笔按每 100 字向上取整计费，"
            "过短片段既增加单字成本又缺少上下文连贯性；建议合并相邻段落至 1,000~3,500 字整块提交，"
            "局部几十个字微调请直接使用网页对照台或本地 L0 模式。"
        )
        if not args.json:
            print(f"[省分与质量提示] {short_warning}", file=sys.stderr)

    backup_path: Optional[str] = None
    if args.backup and args.input:
        backup_path = backup_file(args.input)

    locked_terms = [x.strip() for x in (args.locked or "").replace("，", ",").replace("、", ",").split(",") if x.strip()]
    chunks = build_chunks(raw_text, args.scene)
    job_id = (args.job_id or "").strip()[:64]
    if not job_id:
        job_id = f"job_{hashlib.sha256(f'{args.scene}:{stripped_input}'.encode('utf-8')).hexdigest()[:16]}"

    # Pre-check local resumable cache AND 24h anti-reroll guard BEFORE preflight /estimate.
    chunk_plan: List[Dict[str, Any]] = []
    uncached_texts: List[str] = []
    for idx, (chunk_body, trail_sep) in enumerate(chunks, start=1):
        sig_raw = json.dumps(
            {
                "scene": args.scene,
                "intensity": args.intensity,
                "paragraph_mode": args.paragraph_mode,
                "locked": locked_terms,
                "body": chunk_body,
            },
            ensure_ascii=False,
            sort_keys=True,
        )
        sig = hashlib.sha256(sig_raw.encode("utf-8")).hexdigest()[:24]
        body_sig = hashlib.sha256(f"{args.scene}\x00{chunk_body.strip()}".encode("utf-8")).hexdigest()[:24]
        cache_fp = _chunk_cache_file(sig)
        cached_obj: Optional[Dict[str, Any]] = None
        if not args.no_cache and not args.allow_reroll and cache_fp.is_file():
            try:
                parsed_cache = json.loads(cache_fp.read_text(encoding="utf-8"))
                if parsed_cache.get("result_text"):
                    cached_obj = parsed_cache
            except Exception:
                cached_obj = None

        if cached_obj is None and not args.dry_run and not args.allow_reroll:
            prev = _load_recent_body_history(body_sig)
            if prev is not None:
                msg = (
                    f"检测到第 {idx}/{len(chunks)} 块文本近 24 小时内已由改笔云端精修过"
                    f"（上次 task_id={prev.get('task_id') or '-'}，档位={prev.get('intensity') or '-'}）。"
                    "统计类 AI 检测器存在正常波动，并不存在绝对 100% 纯人工，严禁自动循环重抽或切换档位多跑对比烧分！"
                    "如需局部微调请直接打开上次网页对照链接手改，或使用本地 L0「四锁三镜去味法」免费润色；"
                    "仅当用户本人明确要求再次云端重跑时，方可显式附加 --allow-reroll。"
                )
                if args.json:
                    print(
                        json.dumps(
                            {
                                "ok": False,
                                "code": "REROLL_BLOCKED",
                                "detail": msg,
                                "previous_task_id": prev.get("task_id"),
                                "previous_intensity": prev.get("intensity"),
                                "previous_review_url": prev.get("review_url"),
                            },
                            ensure_ascii=False,
                            indent=2,
                        )
                    )
                else:
                    print(f"[防重抽拦截：REROLL_BLOCKED] {msg}", file=sys.stderr)
                    if prev.get("review_url"):
                        print(f"  -> 打开上次双栏红绿对照台手改: {prev.get('review_url')}", file=sys.stderr)
                return 4

        chunk_plan.append(
            {
                "idx": idx,
                "body": chunk_body,
                "trail_sep": trail_sep,
                "sig": sig,
                "body_sig": body_sig,
                "cache_fp": cache_fp,
                "cached": cached_obj,
            }
        )
        if cached_obj is None:
            uncached_texts.append(chunk_body)

    # Step 1: Mandatory preflight estimate across all uncached chunks so >4,000 char chapters NEVER fail halfway!
    est: Dict[str, Any] = {
        "ok": True,
        "scene": args.scene,
        "chunk_count": len(chunks),
        "uncached_chunks": 0,
        "cached_chunks": len(chunks),
        "total_chars": len(raw_text.strip()),
        "points_estimated": 0,
        "affordable": True,
    }
    if uncached_texts:
        try:
            est = api_request(
                "POST",
                "/estimate",
                api_key,
                base_url,
                {"scene": args.scene, "chunks": uncached_texts, "job_id": job_id},
            )
            est["uncached_chunks"] = len(uncached_texts)
            est["cached_chunks"] = len(chunks) - len(uncached_texts)
        except GaibiAPIError as err:
            _print_api_error(err)
            return 1

        if not est.get("affordable", False):
            reason = est.get("reason") or "INSUFFICIENT_POINTS"
            print(
                f"[预估拦截：{reason}] 待处理共 {est.get('total_chars')} 字（{est.get('chunk_count')} 块未缓存），"
                f"预计消耗 {est.get('points_estimated')} 积分，当前可用额度 {est.get('effective_available')} 积分。",
                file=sys.stderr,
            )
            if reason == "KEY_LIMIT_EXCEEDED":
                print(f"  -> 请调高当前 API Key 消费上限: {est.get('manage_url')}", file=sys.stderr)
            elif reason == "API_TRIAL_POINTS_DISABLED":
                print(
                    f"  -> 当前策略下体验积分仅限官网网页端使用: {est.get('web_url')} | 充值永久积分包解锁 API: {est.get('topup_url')}",
                    file=sys.stderr,
                )
            else:
                print(f"  -> 请充值积分包（¥6.9 起永久有效）或升级会员: {est.get('topup_url')}", file=sys.stderr)
            return 3

    if args.dry_run:
        print(json.dumps(est, ensure_ascii=False, indent=2))
        return 0

    base_title = args.title or (Path(args.input).stem if args.input else "Skill提交稿件")
    results: List[str] = []
    review_urls: List[str] = []
    task_ids: List[str] = []
    total_charged = 0
    cached_hits = 0
    final_remaining = est.get("points_available")
    if final_remaining is None:
        try:
            acc_now = api_request("GET", "/account", api_key, base_url)
            final_remaining = acc_now.get("points", {}).get("usable_via_api", 0)
        except Exception:
            final_remaining = 0

    for item in chunk_plan:
        idx = int(item["idx"])
        chunk_body = str(item["body"])
        trail_sep = str(item["trail_sep"])
        sig = str(item["sig"])
        body_sig = str(item["body_sig"])
        cache_fp = item["cache_fp"]
        cached = item["cached"]
        chunk_title = base_title if len(chunks) == 1 else f"{base_title} (分段 {idx}/{len(chunks)})"

        if cached is not None:
            cached_hits += 1
            results.append(str(cached["result_text"]) + (trail_sep if idx < len(chunks) else ""))
            if cached.get("task_id"):
                task_ids.append(str(cached["task_id"]))
            if cached.get("review_url"):
                review_urls.append(str(cached["review_url"]))
            if not args.json:
                print(f"  [分段 {idx}/{len(chunks)}] 命中本地断点续传缓存 ({cached.get('task_id')})", file=sys.stderr)
            continue

        if not args.json:
            print(
                f"  [分段 {idx}/{len(chunks)}] 提交云端精修（{len(chunk_body)} 字，预计消耗积分中）…",
                file=sys.stderr,
            )

        try:
            sub = api_request(
                "POST",
                "/rewrite",
                api_key,
                base_url,
                {
                    "title": chunk_title,
                    "scene": args.scene,
                    "intensity": args.intensity,
                    "paragraph_mode": args.paragraph_mode,
                    "locked_terms": locked_terms,
                    "text": chunk_body,
                    "job_id": job_id,
                    "idempotency_key": f"skill_{sig}" if not args.allow_reroll else f"skill_{sig}_{int(time.time())}",
                },
            )
        except GaibiAPIError as err:
            _print_api_error(err)
            return 1

        tid = str(sub["task_id"])
        task_ids.append(tid)
        rev_url = str(sub.get("review_url") or "")
        if rev_url:
            review_urls.append(rev_url)

        # Progressive poll backoff (2.5s -> 4.0s) respecting 60 RPM read limit
        deadline = time.time() + max(60, args.timeout)
        poll_step = 0
        completed_task: Optional[Dict[str, Any]] = None
        while time.time() < deadline:
            wait_sec = 2.5 if poll_step < 4 else 4.0
            time.sleep(wait_sec)
            poll_step += 1
            try:
                st = api_request("GET", f"/tasks/{tid}", api_key, base_url)
            except GaibiAPIError as err:
                if err.status in (502, 503, 504, 0):
                    continue
                _print_api_error(err)
                return 1

            status = str(st.get("status") or "")
            if status == "completed":
                completed_task = st
                break
            if status in ("failed", "blocked", "cancelled"):
                print(
                    f"[任务未完成: {status}] {st.get('error_message') or st.get('status_message') or '积分已自动退回'}",
                    file=sys.stderr,
                )
                return 1

        if not completed_task:
            print(f"[等待超时] 任务 {tid} 仍在云端处理中，可稍后打开对照链接查看: {rev_url}", file=sys.stderr)
            return 1

        res_txt = str(completed_task.get("result_text") or "")
        charged = int(completed_task.get("points_charged") or completed_task.get("points_estimated") or 0)
        total_charged += charged
        final_remaining = completed_task.get("points_remaining", final_remaining)
        try:
            cache_fp.write_text(
                json.dumps(
                    {
                        "task_id": tid,
                        "review_url": completed_task.get("review_url") or rev_url,
                        "result_text": res_txt,
                        "points_charged": charged,
                    },
                    ensure_ascii=False,
                ),
                encoding="utf-8",
            )
        except Exception:
            pass
        _save_body_history(
            body_sig,
            {
                "task_id": tid,
                "scene": args.scene,
                "intensity": args.intensity,
                "review_url": completed_task.get("review_url") or rev_url,
                "chars": len(chunk_body),
                "ts": time.time(),
            },
        )

        results.append(res_txt + (trail_sep if idx < len(chunks) else ""))

    merged_text = "".join(results).strip() + "\n"
    if args.output:
        out_path = Path(args.output)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(merged_text, encoding="utf-8")

    summary_payload = {
        "ok": True,
        "job_id": job_id,
        "scene": args.scene,
        "intensity": args.intensity,
        "chunk_count": len(chunks),
        "cached_chunks": cached_hits,
        "task_ids": task_ids,
        "source_chars": len(raw_text.strip()),
        "result_chars": len(merged_text.strip()),
        "points_charged": total_charged,
        "points_remaining": final_remaining,
        "output_path": str(Path(args.output).resolve()) if args.output else None,
        "backup_path": backup_path,
        "review_urls": review_urls,
        "primary_review_url": review_urls[0] if review_urls else None,
    }
    if short_warning:
        summary_payload["short_chunk_warning"] = short_warning
    if not args.output:
        summary_payload["result_text"] = merged_text.rstrip("\n")

    if args.json:
        print(json.dumps(summary_payload, ensure_ascii=False, indent=2))
        return 0

    if args.output:
        print(f"✓ 改笔云端精修完成，已写入: {Path(args.output).resolve()}")
    else:
        print(merged_text.rstrip("\n"))
        print("\n" + "=" * 64, file=sys.stderr)

    if backup_path:
        print(f"  - 原稿备份: {backup_path}", file=sys.stderr)
    print(
        f"  - 字数保真: 原稿 {summary_payload['source_chars']} 字 -> 成稿 {summary_payload['result_chars']} 字 | "
        f"本次实扣: {total_charged} 积分 | 剩余可用: {final_remaining} 积分",
        file=sys.stderr,
    )
    for idx, rurl in enumerate(review_urls, start=1):
        prefix = "双栏红绿逐段审校与单段还原" if len(review_urls) == 1 else f"分段 {idx} 双栏红绿对照链接"
        print(f"  - {prefix}: {rurl}", file=sys.stderr)
    return 0


def _skill_root_dir() -> Path:
    return Path(__file__).resolve().parent.parent


def _read_installed_version(skill_root: Path) -> str:
    pkg = skill_root / "package.json"
    if pkg.is_file():
        try:
            ver = str(json.loads(pkg.read_text(encoding="utf-8")).get("version") or "").strip()
            if ver:
                return ver
        except Exception:
            pass
    return SKILL_VERSION


def _fetch_latest_skill_meta(base_url: str, timeout: int = 15) -> Dict[str, Any]:
    url = _derive_skill_latest_url(base_url)
    req = urllib.request.Request(
        url,
        headers={
            "Accept": "application/json",
            "User-Agent": f"gaibi-deai-skill/{SKILL_VERSION}",
            "X-Gaibi-Skill-Version": SKILL_VERSION,
        },
        method="GET",
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw = resp.read().decode("utf-8", errors="replace")
            return json.loads(raw) if raw.strip() else {}
    except Exception as exc:
        return {"ok": False, "error": str(exc)}


def _run_git(cmd: List[str], cwd: Optional[Path] = None, timeout: int = 60) -> Tuple[bool, str]:
    try:
        proc = subprocess.run(
            cmd,
            cwd=str(cwd) if cwd else None,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
        )
        out = (proc.stdout or "") + ("\n" + proc.stderr if proc.stderr else "")
        return proc.returncode == 0, out.strip()
    except Exception as exc:
        return False, str(exc)


def _overlay_skill_tree(src_root: Path, dst_root: Path) -> int:
    excludes = {".git", ".gaibi_backup", "__pycache__", "dist_channels"}
    copied = 0
    for item in src_root.rglob("*"):
        rel = item.relative_to(src_root)
        if any(part in excludes for part in rel.parts) or item.suffix == ".pyc":
            continue
        target = dst_root / rel
        if item.is_dir():
            target.mkdir(parents=True, exist_ok=True)
        else:
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(item, target)
            copied += 1
    return copied


def _download_zip_and_extract(zip_url: str, extract_dir: Path, timeout: int = 45) -> Optional[Path]:
    req = urllib.request.Request(
        zip_url,
        headers={"User-Agent": f"gaibi-deai-skill/{SKILL_VERSION}"},
        method="GET",
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        blob = resp.read()
    if len(blob) < 256 or not blob.startswith(b"PK"):
        return None
    zip_path = extract_dir / "skill.zip"
    zip_path.write_bytes(blob)
    with zipfile.ZipFile(zip_path, "r") as zf:
        zf.extractall(extract_dir / "unpacked")
    unpacked = extract_dir / "unpacked"
    if (unpacked / "SKILL.md").is_file() and (unpacked / "scripts" / "gaibi_api.py").is_file():
        return unpacked
    for child in unpacked.iterdir():
        if child.is_dir() and (child / "SKILL.md").is_file() and (child / "scripts" / "gaibi_api.py").is_file():
            return child
    return None


def cmd_upgrade(args: argparse.Namespace) -> int:
    _, cred_base, _ = load_credentials()
    base_url = (args.base_url or cred_base or DEFAULT_BASE_URL).rstrip("/")
    skill_root = _skill_root_dir()
    current_ver = _read_installed_version(skill_root)
    meta = _fetch_latest_skill_meta(base_url)
    latest_ver = str(meta.get("latest_version") or "").strip()
    repo_github = str(meta.get("repo_github") or SKILL_REPO_GITHUB).rstrip("/")
    repo_gitee = str(meta.get("repo_gitee") or SKILL_REPO_GITEE).rstrip("/")
    zip_github = str(meta.get("zip_github") or f"{repo_github}/archive/refs/heads/main.zip")
    zip_gitee = str(meta.get("zip_gitee") or f"{repo_gitee}/repository/archive/main.zip")

    upgrade_needed = bool(latest_ver and _is_version_older(current_ver, latest_ver))
    if args.check:
        out = {
            "ok": bool(meta.get("ok", False)),
            "current_version": current_ver,
            "latest_version": latest_ver or current_ver,
            "upgrade_recommended": upgrade_needed,
            "install_dir": str(skill_root),
            "install_type": "git" if (skill_root / ".git").exists() else "folder",
            "repo_github": repo_github,
            "repo_gitee": repo_gitee,
            "highlights": meta.get("highlights") or [],
        }
        if args.json:
            print(json.dumps(out, ensure_ascii=False, indent=2))
        else:
            if not meta.get("ok"):
                print(f"[版本检查失败] 当前本地版本 v{current_ver}，无法连接版本接口: {meta.get('error')}", file=sys.stderr)
                return 1
            if upgrade_needed:
                print(f"[发现新版本] 本地 v{current_ver} -> 最新 v{latest_ver}（安装目录: {skill_root}）")
                for hl in out["highlights"]:
                    print(f"  - {hl}")
                print("  -> 执行一键升级: python scripts/gaibi_api.py upgrade")
            else:
                print(f"✓ 当前改笔 Skill 已是最新版本 v{current_ver}（云端最新 v{latest_ver or current_ver}）。")
        return 0

    if latest_ver and not upgrade_needed and not args.force:
        out = {
            "ok": True,
            "upgraded": False,
            "current_version": current_ver,
            "latest_version": latest_ver,
            "install_dir": str(skill_root),
            "message": "already_up_to_date",
        }
        if args.json:
            print(json.dumps(out, ensure_ascii=False, indent=2))
        else:
            print(f"✓ 当前改笔 Skill 已是最新版本 v{current_ver}，无需升级（如需强制重新同步请加 --force）。")
        return 0

    if args.mirror == "github":
        git_urls = [f"{repo_github}.git"]
        zip_urls = [zip_github]
    elif args.mirror == "gitee":
        git_urls = [f"{repo_gitee}.git"]
        zip_urls = [zip_gitee, zip_github]
    else:
        git_urls = [f"{repo_github}.git", f"{repo_gitee}.git"]
        zip_urls = [zip_github, zip_gitee]

    method_used = ""
    errors_seen: List[str] = []
    has_git = shutil.which("git") is not None

    # Strategy 1: Native git fast-forward pull when installed via git clone
    if (skill_root / ".git").exists() and has_git:
        ok_dirty, dirty_out = _run_git(["git", "status", "--porcelain"], cwd=skill_root, timeout=15)
        if ok_dirty and dirty_out.strip() and not args.force:
            msg = "检测到本地 Skill 目录存在未提交改动，为避免覆盖你的修改，请清理后重试或改用 --force 强制覆盖。"
            if args.json:
                print(json.dumps({"ok": False, "code": "DIRTY_WORKTREE", "detail": msg}, ensure_ascii=False, indent=2))
            else:
                print(f"[升级中止] {msg}", file=sys.stderr)
            return 1

        candidates = (["origin"] if args.mirror == "auto" else []) + git_urls
        for remote in candidates:
            ok_pull, pull_out = _run_git(["git", "pull", "--ff-only", remote, "main"], cwd=skill_root, timeout=60)
            if ok_pull:
                method_used = f"git_pull:{remote}"
                break
            errors_seen.append(f"git pull {remote}: {pull_out[:200]}")

    # Strategy 2: Shallow git clone into temp dir + safe file overlay (works anonymously on both GitHub & Gitee)
    if not method_used and has_git:
        with tempfile.TemporaryDirectory(prefix="gaibi_skill_upg_") as td:
            clone_dir = Path(td) / "repo"
            for gurl in git_urls:
                if clone_dir.exists():
                    shutil.rmtree(clone_dir, ignore_errors=True)
                ok_cl, cl_out = _run_git(
                    ["git", "clone", "--depth", "1", "--branch", "main", gurl, str(clone_dir)],
                    timeout=60,
                )
                if ok_cl and (clone_dir / "SKILL.md").is_file() and (clone_dir / "scripts" / "gaibi_api.py").is_file():
                    _overlay_skill_tree(clone_dir, skill_root)
                    method_used = f"git_overlay:{gurl}"
                    break
                errors_seen.append(f"git clone {gurl}: {cl_out[:200]}")

    # Strategy 3: Pure-Python ZIP download overlay (zero git dependency)
    if not method_used:
        with tempfile.TemporaryDirectory(prefix="gaibi_skill_zip_") as td:
            for zurl in zip_urls:
                try:
                    extracted = _download_zip_and_extract(zurl, Path(td))
                    if extracted is not None:
                        _overlay_skill_tree(extracted, skill_root)
                        method_used = f"zip_overlay:{zurl}"
                        break
                    errors_seen.append(f"zip {zurl}: 非有效 ZIP 压缩包")
                except Exception as exc:
                    errors_seen.append(f"zip {zurl}: {exc}")

    if not method_used:
        err_payload = {
            "ok": False,
            "code": "UPGRADE_FAILED",
            "current_version": current_ver,
            "latest_version": latest_ver,
            "errors": errors_seen,
            "repo_github": repo_github,
            "repo_gitee": repo_gitee,
        }
        if args.json:
            print(json.dumps(err_payload, ensure_ascii=False, indent=2))
        else:
            print("[改笔 Skill 升级失败] 所有镜像源均未能完成拉取：", file=sys.stderr)
            for e in errors_seen:
                print(f"  - {e}", file=sys.stderr)
            print(f"  -> 可尝试指定国内镜像: python scripts/gaibi_api.py upgrade --mirror gitee", file=sys.stderr)
        return 1

    new_ver = _read_installed_version(skill_root)
    res_out = {
        "ok": True,
        "upgraded": new_ver != current_ver or bool(args.force),
        "previous_version": current_ver,
        "current_version": new_ver,
        "latest_version": latest_ver or new_ver,
        "method": method_used,
        "install_dir": str(skill_root),
        "credentials_preserved": True,
    }
    if args.json:
        print(json.dumps(res_out, ensure_ascii=False, indent=2))
    else:
        print(
            f"✓ 改笔 Skill 升级完成：v{current_ver} -> v{new_ver}（方式: {method_used} | 目录: {skill_root}）\n"
            "  - 本地 API Key (~/.gaibi/credentials.json) 与 .gaibi_backup/ 备份已完好保留。"
        )
    return 0


def build_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(description=f"Gaibi Open API v1 CLI v{SKILL_VERSION} for AI Agents (zero dependencies).")
    ap.add_argument("--base-url", help="Override API base URL (default: https://no.aishownow.cn/api/v1)")
    sub = ap.add_subparsers(dest="cmd", required=True)

    p_auth = sub.add_parser("auth", help="Save, inspect, or clear personal Gaibi API Key (~/.gaibi/credentials.json)")
    p_auth.add_argument("--save-key", help="Save sk-gb-... personal API Key and verify connectivity")
    p_auth.add_argument("--status", action="store_true", help="Check current API Key status")
    p_auth.add_argument("--clear", action="store_true", help="Remove saved API Key from ~/.gaibi/credentials.json")
    p_auth.add_argument("--json", action="store_true", help="Output JSON")
    p_auth.set_defaults(func=cmd_auth)

    p_upg = sub.add_parser("upgrade", help="Check or self-upgrade gaibi-deai-skill in place (GitHub / Gitee dual-mirror)")
    p_upg.add_argument("--check", action="store_true", help="Only check whether a newer Skill version is available")
    p_upg.add_argument("--mirror", choices=["auto", "github", "gitee"], default="auto", help="Preferred mirror source (default: auto)")
    p_upg.add_argument("--force", action="store_true", help="Force re-sync even if version already matches")
    p_upg.add_argument("--json", action="store_true", help="Output JSON")
    p_upg.set_defaults(func=cmd_upgrade)

    p_acc = sub.add_parser("account", help="Query available points, concurrency, and daily check quota")
    p_acc.add_argument("--json", action="store_true", help="Output JSON")
    p_acc.set_defaults(func=cmd_account)

    p_chk = sub.add_parser("check", help="Run Gaibi cloud deep semantic AI-flavor detection")
    p_chk.add_argument("-i", "--input", help="Input file path (reads stdin if omitted)")
    p_chk.add_argument("-s", "--scene", choices=["novel", "gzh"], default="novel")
    p_chk.add_argument("--json", action="store_true", help="Output JSON")
    p_chk.set_defaults(func=cmd_check)

    p_rw = sub.add_parser("rewrite", help="Submit 1:1 fidelity De-AI rewrite task (auto-chunks >4,000 chars safely)")
    p_rw.add_argument("-i", "--input", help="Input file path (reads stdin if omitted)")
    p_rw.add_argument("-o", "--output", help="Write rewritten manuscript to file (prints to stdout if omitted)")
    p_rw.add_argument("-t", "--title", help="Optional manuscript title")
    p_rw.add_argument("-s", "--scene", choices=["novel", "gzh", "video"], default="novel")
    p_rw.add_argument("--intensity", choices=["light", "standard", "deep"], default="deep")
    p_rw.add_argument("--paragraph-mode", choices=["smart", "preserve"], default="smart")
    p_rw.add_argument("--locked", help="Comma-separated locked proper nouns (e.g. '林默,青冥剑')")
    p_rw.add_argument("--backup", action="store_true", help="Backup input file to .gaibi_backup/ before rewriting")
    p_rw.add_argument("--dry-run", action="store_true", help="Only run preflight /estimate without submitting task")
    p_rw.add_argument("--job-id", help="Optional whole-manuscript job ID so multi-chunk calls bill by combined total length")
    p_rw.add_argument("--no-cache", action="store_true", help="Bypass local resumable chunk cache")
    p_rw.add_argument("--allow-reroll", action="store_true", help="Explicit user override to re-run cloud rewrite on already-rewritten text (NEVER set automatically by Agents)")
    p_rw.add_argument("--timeout", type=int, default=300, help="Max wait seconds per chunk (default: 300)")
    p_rw.add_argument("--json", action="store_true", help="Output structured JSON")
    p_rw.set_defaults(func=cmd_rewrite)

    return ap


def main() -> int:
    _ensure_utf8_stdio()
    parser = build_parser()
    args = parser.parse_args()
    return int(args.func(args))


if __name__ == "__main__":
    raise SystemExit(main())
