"""小说书写台 · 防泄漏守卫。

★ 为什么必须有这个（2026-12-04）：
  风格蒸馏是「读一本书 → 学它的写法 → 用这个写法写新东西」。
  ★ 风险：新作品**抄**了原文的句子/情节 —— 那不是「模仿文风」，是抄袭。
  ★ 提示词里写「禁止引用原文」**不够**（模型会偶尔越界），
    必须有一道**机械的、可复现的**检查。

★ 三档判定：
  - ``HARD_LEAK``     —— n=8 连续汉字串命中 ≥1 → **成句照抄**，必须拒绝
  - ``STYLE_OVERFIT`` —— n=5 重合率 > 0.15% → **模仿过界**，要回炉
  - ``CLEAN``         —— 通过

★ 为什么用「汉字 n-gram」而不是词/句：
  - 中文没有空格，按空白切词会把一整句算成 1 个 token（实测 pystylometry 的坑）
  - 汉字 n-gram 不依赖分词库，且「成句照抄」必然产生长连续串
"""
from __future__ import annotations

import re
from collections import Counter
from typing import Any

_CJK = re.compile(r"[\u4e00-\u9fff]")

#: 判定阈值
N_HARD = 8          # 连续 8 个汉字命中 = 成句照抄
N_SOFT = 5          # 5-gram 重合率
SOFT_RATE = 0.0015  # 0.15%

#: 常见的**非抄袭**长串（法律条文、成语、专名）—— 白名单，避免误报
_ALLOW = (
    "中华人民共和国", "人民代表大会", "意识形态", "中国特色社会主义",
    "可持续发展", "越来越好", "不知不觉", "不知不觉地",
)


def cn_only(text: str) -> str:
    """只保留汉字（英文/数字/标点都去掉 —— 抄英文的另算）。"""
    return "".join(_CJK.findall(text or ""))


def ngrams(text: str, n: int) -> list[str]:
    c = cn_only(text)
    if len(c) < n:
        return []
    return [c[i:i + n] for i in range(len(c) - n + 1)]


def longest_common_run(a: str, b: str, *, cap: int = 200) -> tuple[str, int]:
    """求 a、b 的最长公共连续子串（★ 粗粒度但能抓「整句搬」）。

    返回 (子串, 长度)。用 DP，只在长度小于 400 的文本上跑（防 O(n²) 爆炸）。
    """
    ca, cb = cn_only(a), cn_only(b)
    if not ca or not cb:
        return "", 0
    if len(ca) > 6000 or len(cb) > 6000:
        ca, cb = ca[:6000], cb[:6000]
    prev = [0] * (len(cb) + 1)
    best_len, best_end = 0, 0
    for i in range(1, len(ca) + 1):
        cur = [0] * (len(cb) + 1)
        ch = ca[i - 1]
        for j in range(1, len(cb) + 1):
            if ch == cb[j - 1]:
                cur[j] = prev[j - 1] + 1
                if cur[j] > best_len:
                    best_len, best_end = cur[j], i
        prev = cur
    if best_len == 0:
        return "", 0
    return ca[best_end - best_len:best_end], min(best_len, cap)


def guard(source_text: str, new_text: str, *,
          n_hard: int = N_HARD, n_soft: int = N_SOFT,
          soft_rate: float = SOFT_RATE,
          soft_min_grams: int = 2000, soft_min_hits: int = 8,
          top: int = 20) -> dict[str, Any]:
    """检查新稿有没有泄漏源书内容。

    返回 ``{"verdict": ..., "hard_hit_count": ..., "overlap_rate": ..., ...}``。
    """
    src_counter = Counter(ngrams(source_text, n_hard))
    new_grams = ngrams(new_text, n_hard)

    hits: list[dict[str, Any]] = []
    seen: set[str] = set()
    for g in new_grams:
        if g in src_counter and g not in seen:
            seen.add(g)
            hits.append({"gram": g, "in_source_times": src_counter[g]})
            if len(hits) >= top:
                break

    src_soft = set(ngrams(source_text, n_soft))
    new_soft = ngrams(new_text, n_soft)
    rate = (sum(1 for g in new_soft if g in src_soft) / len(new_soft)) if new_soft else 0.0

    run, run_len = longest_common_run(source_text, new_text)

    verdict = "CLEAN"
    if hits:
        verdict = "HARD_LEAK"
    elif rate > soft_rate and len(new_soft) >= soft_min_grams:
        # ★★ 小样本保护：短章节里「1 处重合 / 400 个 5-gram」= 0.25%，
        #   比率看着高，其实只是一句「灯坏了两盏」撞了。
        #   → 要求**绝对数量**也超过下限，才判「模仿过界」。
        #   （实测：406 字的章只有 1 处重合 → 判 CLEAN 才对）
        soft_hit_count = sum(1 for g in new_soft if g in src_soft)
        if soft_hit_count >= soft_min_hits:
            verdict = "STYLE_OVERFIT"

    soft_hit_count = sum(1 for g in new_soft if g in src_soft)
    return {
        "verdict": verdict,
        "hard_hit_count": len(hits),
        "hard_hits": hits,
        "soft_hit_count": soft_hit_count,
        "overlap_5gram_rate": round(rate, 6),
        "longest_common_run": run[:60],
        "longest_common_run_len": run_len,
        "source_chars": len(cn_only(source_text)),
        "new_chars": len(cn_only(new_text)),
    }


def check_chapter(chapter_text: str, source_text: str) -> dict[str, Any]:
    """写作后自检：这一章有没有抄源书。"""
    r = guard(source_text, chapter_text)
    if r["verdict"] == "HARD_LEAK":
        r["advice"] = ("这一章有内容直接照抄了参考作品，"
                       "必须重写（只保留写法，不保留句子和情节）")
    elif r["verdict"] == "STYLE_OVERFIT":
        r["advice"] = ("这一章和参考作品的重合度偏高，"
                       "建议调整措辞和细节，避免读起来像同一段文字")
    else:
        r["advice"] = "没有发现照抄"
    return r
