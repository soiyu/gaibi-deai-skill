#!/usr/bin/env python3
"""Gaibi De-AI Local Diagnostic Scanner (L0 Zero-Dependency Offline Mode).

Scans Chinese webnovels (novel), WeChat Official Accounts (gzh), and video voiceover
scripts (video) for:
1. High-frequency AI cliché shells & filler transitions (55+ rules across 3 scenes)
2. Sentence-length ECG flatness (CV & consecutive uniform-length runs)
3. Anti-degeneration & fake-micro-action clustering alerts
4. Optional pre-edit snapshot backup to .gaibi_backup/
"""

from __future__ import annotations

import argparse
from datetime import datetime
import io
import json
import math
from pathlib import Path
import re
import shutil
import sys
from typing import Dict, List, Optional, Tuple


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


RULES: List[Tuple[str, str, str, re.Pattern[str]]] = [
    (
        "all",
        "伪对比排比壳",
        "若无真实误解前提，删掉「不是…而是…」前半句虚晃，直接落事实或动作。",
        re.compile(r"(?:并不是|不是|并非)[^，。！？\n]{2,20}，(?:而是|反而是|恰恰是)"),
    ),
    (
        "all",
        "悬念/拔高型破折号",
        "高频用破折号强行总结或卖关子会暴露生成痕迹；仅保留真实解释或语音拖音。",
        re.compile(r"——(?:这正是|那便是|换句话说|也就是说|意味着|答案很|真相是)[^，。！？\n]{2,26}"),
    ),
    (
        "all",
        "起跑预告废话",
        "删掉只预告下文却无信息量的垫话，直接进正题。",
        re.compile(r"接下来让我们(?:一起)?(?:深入)?看看|下面我将从以下几个方面|值得一提的是，在开始之前"),
    ),
    (
        "novel",
        "直报情绪标签",
        "把抽象心理标签改写为具体生理反应、视线落点或动作停顿。",
        re.compile(
            r"(?:心中)?不禁感到一阵|感到一阵深深的|心中涌起一股(?:暖流|寒意|莫名的)|心中没有丝毫波澜|"
            r"脸上露出一丝复杂的神情|眼神里流露出一种|眼中闪过一丝(?:冷芒|精光|决绝|不易察觉)|内心深处最真实的"
        ),
    ),
    (
        "novel",
        "章末宏大升华壳",
        "砍掉播音腔命运总结，落在具体未解悬念、器物声响或人物半句台词上。",
        re.compile(
            r"仿佛在宣告(?:着)?某种|仿佛所有的[^，。！？\n]{1,10}都在这一刻|命运的齿轮(?:悄然)?|"
            r"烟消云散|空气(?:仿佛)?(?:在这一刻|瞬间)凝固|不可逆转的命运|一场[^，。！？\n]{0,8}风暴正在(?:悄然)?酝酿"
        ),
    ),
    (
        "novel",
        "慢动作副词与西化修饰",
        "删掉注水慢动作「缓缓/轻轻」与长定语翻译腔，用利落动词直推现场。",
        re.compile(
            r"在某种程度上(?:而言|来说)?|缓缓(?:地)?抬起|轻轻(?:地)?握紧|嘴角勾起一抹(?:弧度|冷笑|讥讽)?|"
            r"瞳孔猛(?:地)?一?缩|倒吸一口凉气|用一种[^，。！？\n]{2,16}的声音(?:说道|开口)|夜色如墨"
        ),
    ),
    (
        "novel",
        "汇报式端架子台词",
        "按角色身份脾气拆成短促口语或反问，去掉发言稿式逻辑连接词。",
        re.compile(r"我之所以[^，。！？\n]{2,22}(?:并不是|不是|是为了)|希望你能认清(?:自己的)?现实"),
    ),
    (
        "gzh",
        "公文过渡套壳",
        "删掉助手汇报式起承转合词，直接亮判断、案例或对比数字。",
        re.compile(
            r"值得注意的是|换句话说|换言之|归根结底|不难发现|从某种意义上(?:来说|说|而言)|"
            r"总而言之|综上所述|显而易见的是|不可否认的是|众所周知"
        ),
    ),
    (
        "gzh",
        "空洞PPT黑话",
        "把抽象大词还原成具体动作：谁、靠什么路径、省了多少成本或踩了什么坑。",
        re.compile(r"底层逻辑|真相往往很残酷|核心抓手|深度赋能|认知升级|降维打击|闭环思维|构建生态壁垒"),
    ),
    (
        "gzh",
        "教科书对称句型",
        "打断工整八股对仗，明确主次取舍。",
        re.compile(r"表面上看[^，。！？\n]{2,18}，?(?:实际上|其实)|既要[^，。！？\n]{2,14}，?又要[^，。！？\n]{2,14}"),
    ),
    (
        "gzh",
        "宏大开篇与鸡汤收尾",
        "删掉时代感叹与祝福式收尾，改用具体场景切入、实操清单收束。",
        re.compile(
            r"这不仅仅是一次[^，。！？\n]{2,18}，更是|在这个充满不确定性的时代|随着[^，。！？\n]{2,12}的飞速发展|愿每一个努力的人"
        ),
    ),
    (
        "video",
        "口播书面播音腔",
        "口播稿忌端成书面社论；改成带气口的短句大白话，保留互动称呼与热词。",
        re.compile(
            r"综上所述|总而言之|值得注意的是|不可否认的是|在当今[^，。！？\n]{2,10}背景之下|"
            r"不仅如此，更为重要的是|让我们共同期待|这无疑为我们提供了"
        ),
    ),
    (
        "video",
        "绕口长定语从句",
        "朗读超过28字无停顿容易憋气，建议在动词后自然断句。",
        re.compile(r"作为一种能够[^，。！？\n]{10,30}的|在很大程度上决定了我们能否在[^，。！？\n]{8,26}"),
    ),
]

FAKE_MICRO_ACTION_RE = re.compile(
    r"推了推(?:鼻梁上的)?眼镜|摸了摸鼻(?:梁|尖)|端起(?:桌上)?(?:微凉|凉透)?的茶(?:杯|盏)|"
    r"指节(?:因用力而)?发白|喉结(?:上下)?滚动了一下|摩挲着杯沿"
)
DEGEN_PLACEHOLDER_RE = re.compile(r"TODO|TBD|\[此处补充|【待补充】|\*\*\*+|<<<|>>>")
REPEAT_CLAUSE_RE = re.compile(r"([^，。！？\n]{6,24})[，。]\1[，。]")

SENT_RE = re.compile(r"[。！？!?；;…\n]+")
MD_PREFIX_RE = re.compile(r"^(?:#{1,6}\s+|>\s*|[-*+]\s+|\d+[.、]\s+)")
CODE_FENCE_RE = re.compile(r"```[\s\S]*?```")
NON_WS_RE = re.compile(r"\S")


def read_text_safe(path: Optional[str]) -> str:
    if path:
        return Path(path).read_text(encoding="utf-8-sig")
    if hasattr(sys.stdin, "buffer"):
        raw = sys.stdin.buffer.read()
        return raw.decode("utf-8-sig", errors="replace")
    return sys.stdin.read()


def backup_file(input_path: str) -> str:
    src = Path(input_path).resolve()
    backup_dir = src.parent / ".gaibi_backup"
    backup_dir.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    dst = backup_dir / f"{stamp}_{src.name}"
    shutil.copy2(src, dst)
    return str(dst)


def _strip_code_and_md(text: str, scene: str) -> str:
    stripped = CODE_FENCE_RE.sub("\n", text)
    if scene == "gzh":
        lines = []
        for ln in stripped.splitlines():
            s = ln.strip()
            if not s:
                continue
            s = MD_PREFIX_RE.sub("", s).replace("**", "")
            lines.append(s)
        return "\n".join(lines)
    return stripped


def _max_uniform_run(lengths: List[int], band: int = 4) -> int:
    if len(lengths) < 2:
        return len(lengths)
    best = 1
    cur = 1
    anchor = lengths[0]
    for ln in lengths[1:]:
        if abs(ln - anchor) <= band and 16 <= ln <= 32:
            cur += 1
            if cur > best:
                best = cur
        else:
            cur = 1
            anchor = ln
    return best


def scan(text: str, scene: str) -> Dict[str, object]:
    norm_scene = scene if scene in ("novel", "gzh", "video", "all") else "novel"
    active = [
        r
        for r in RULES
        if norm_scene == "all" or r[0] == "all" or r[0] == norm_scene
    ]
    clean = _strip_code_and_md(text, norm_scene)
    lengths = [
        len(NON_WS_RE.findall(p))
        for p in SENT_RE.split(clean)
        if len(NON_WS_RE.findall(p)) >= 3
    ]
    avg = (sum(lengths) / len(lengths)) if lengths else 0.0
    std = (
        math.sqrt(sum((x - avg) ** 2 for x in lengths) / len(lengths))
        if lengths
        else 0.0
    )
    cv = (std / avg) if avg > 0 else 0.0
    uniform_run = _max_uniform_run(lengths)

    hits: List[Dict[str, object]] = []
    total_hits = 0
    for _, cat, tip, pat in active:
        found = [m.group(0) for m in pat.finditer(clean)]
        if found:
            total_hits += len(found)
            hits.append(
                {
                    "category": cat,
                    "count": len(found),
                    "samples": list(dict.fromkeys(found))[:5],
                    "tip": tip,
                }
            )

    warnings: List[str] = []
    rhythm_warning = (len(lengths) >= 5 and cv < 0.30) or uniform_run >= 5
    if rhythm_warning:
        warnings.append(
            f"句长心电图偏平直（CV={round(cv, 3)}，连续等长句={uniform_run}），建议让5~10字短句与25~38字细节句自然交错。"
        )

    micro_hits = [m.group(0) for m in FAKE_MICRO_ACTION_RE.finditer(clean)]
    if len(micro_hits) >= 3:
        warnings.append(
            f"检测到高频「伪人味微动作」扎堆（{len(micro_hits)} 处：{', '.join(list(dict.fromkeys(micro_hits))[:3])}），切勿靠机械塞微动作凑真人感。"
        )

    degen_hits = [m.group(0) for m in DEGEN_PLACEHOLDER_RE.finditer(text)]
    if degen_hits:
        warnings.append(
            f"检测到疑似草稿占位符或畸形符号残留：{', '.join(list(dict.fromkeys(degen_hits))[:4])}"
        )

    rep_hits = [m.group(1) for m in REPEAT_CLAUSE_RE.finditer(clean)]
    if rep_hits:
        warnings.append(f"检测到相邻分句原样复读：{', '.join(rep_hits[:2])}")

    non_ws_chars = len(NON_WS_RE.findall(text))
    paragraphs = [p for p in re.split(r"\n\s*\n", text.strip()) if p.strip()]
    severity = "low"
    if total_hits >= 5 or (total_hits >= 2 and rhythm_warning):
        severity = "high"
    elif total_hits >= 2 or rhythm_warning or len(warnings) > 0:
        severity = "medium"

    return {
        "scene": norm_scene,
        "chars": non_ws_chars,
        "paragraphs": len(paragraphs),
        "sentences": len(lengths),
        "avg_sentence_len": round(avg, 1),
        "sentence_len_cv": round(cv, 3),
        "max_uniform_sentence_run": uniform_run,
        "rhythm_warning": rhythm_warning,
        "cliche_count": total_hits,
        "fake_micro_action_count": len(micro_hits),
        "severity": severity,
        "hits": hits,
        "warnings": warnings,
    }


def main() -> int:
    _ensure_utf8_stdio()
    ap = argparse.ArgumentParser(
        description="Gaibi De-AI offline scanner (AI clichés, sentence-length CV, degeneration & backup)."
    )
    ap.add_argument("-i", "--input", help="Input file path (reads UTF-8 stdin if omitted)")
    ap.add_argument(
        "-s",
        "--scene",
        choices=["novel", "gzh", "video", "all"],
        default="novel",
        help="Content scene: novel (网文/短剧), gzh (公众号/专栏), video (视频口播), or all",
    )
    ap.add_argument(
        "--backup",
        action="store_true",
        help="Create a timestamped backup in .gaibi_backup/ before editing",
    )
    ap.add_argument("--json", action="store_true", help="Output structured JSON")
    args = ap.parse_args()

    try:
        text = read_text_safe(args.input)
    except Exception as exc:
        print(f"读取输入失败: {exc}", file=sys.stderr)
        return 1

    if not text.strip():
        print("输入正文为空", file=sys.stderr)
        return 1

    backup_path: Optional[str] = None
    if args.backup and args.input:
        try:
            backup_path = backup_file(args.input)
        except Exception as exc:
            print(f"创建原稿备份失败: {exc}", file=sys.stderr)
            return 1

    res = scan(text, args.scene)
    if backup_path:
        res["backup_path"] = backup_path

    if args.json:
        print(json.dumps(res, ensure_ascii=False, indent=2))
        return 0

    print(
        f"[改笔本地诊断] 体裁={res['scene']} | 有效字数={res['chars']} | 段落={res['paragraphs']} "
        f"| 机器套话={res['cliche_count']} | 句长CV={res['sentence_len_cv']} | 评级={res['severity']}"
    )
    if backup_path:
        print(f"  [备份已就绪] {backup_path}")
    for w in res["warnings"]:
        print(f"  ! {w}")
    for h in res["hits"]:
        print(
            f"  - {h['category']} ({h['count']}处): {', '.join(h['samples'])} -> {h['tip']}"
        )
    if not res["hits"] and not res["warnings"]:
        print("  ✓ 未检出明显表层机器套话，句长起伏正常（若仍担心深层统计指纹，可调用 gaibi_api.py check 跑云端深层检测）。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
