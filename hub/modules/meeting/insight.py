#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""核心观点发言人：谁在这场会里真正推动了结论。

定位
----
这份数据**不进纪要文件**（HTML / Markdown 里不会出现），
只存在 `_meta/<纪要名>.people.json`，由界面在纪要下方单独展示。
理由：纪要是对外发的，发言人画像是内部资产，两者的生命周期不一样。

产出
----
1. 每个说话人说了什么（按人聚合的发言摘要）
2. 谁提出了核心观点、权重多少、证据是什么
3. 每个说话人的声纹指纹（从原始录音切出来）
4. 与声纹库里的人比对 → 给出推荐（谁可能是谁）
"""
import json
import os
import re

# ---------------------------------------------------------------------------
# 提示词
# ---------------------------------------------------------------------------
KEY_SPEAKER_SPEC = """下面是一场会议的「按人聚合发言摘要」和「已整理的纪要结构」。

请你判断：**这场会里真正推动核心观点的人是谁**。

判断标准（按重要性排序）：
1. 提出了决定性结论或拍板的人（哪怕只说了一两句）
2. 提供了关键数据、案例、口径，指出关键风险或分歧的人
3. 提出了明确要求、安排了执行与时间点的人
4. 单纯提问、附和、闲聊的人**不算**核心观点发言人

要求：
· speaker 必须来自上面摘要里出现过的说话人标识（S1/S2…或已标注的真名），不要新造。
· viewpoints 写这个人真正说的核心观点，一句话一条，1-3 条，要具体（有数字、人名、结论最好）。
· weight 是这个人在全场的"分量"，0-1 之间，加起来大约等于 1（允许 0.85-1.15 的误差）。
· evidence 用一句话说明凭什么判断他是核心观点人（引他说的关键内容）。
· 如果某人只是提问或附和，就不要列进结果。
· 结果按 weight 从高到低排，最多 6 个人。

只输出一个合法 JSON：
{"speakers":[{"speaker":"S1","viewpoints":["…","…"],"weight":0.4,"evidence":"…"}]}
"""


# ---------------------------------------------------------------------------
# 发言人摘要（给模型看）
# ---------------------------------------------------------------------------
def build_speaker_digest(segments, max_per=1800, max_speakers=24):
    """把说话人分段聚合成「谁说了什么」。"""
    groups = {}
    order = []
    for s in (segments or []):
        spk = str(s.get("speaker") or "").strip() or "未知"
        txt = str(s.get("text") or "").strip()
        if not txt:
            continue
        if spk not in groups:
            groups[spk] = []
            order.append(spk)
        groups[spk].append(txt)
    out = []
    for spk in order[:max_speakers]:
        body = " ".join(groups[spk])
        if len(body) > max_per:
            body = body[:max_per] + "…"
        out.append((spk, body))
    return out


def digest_text(digest):
    return "\n\n".join("【%s】%s" % (spk, body) for spk, body in digest)


# ---------------------------------------------------------------------------
# 解析
# ---------------------------------------------------------------------------
def parse_key_speakers(raw):
    """解析模型输出 → 说话人列表（按 weight 降序）。"""
    raw = (raw or "").strip()
    if not raw:
        return []
    if "<think>" in raw:
        raw = re.sub(r"<think>.*?</think>", " ", raw, flags=re.DOTALL).strip()
    m = re.search(r"\{.*\}", raw, re.DOTALL)
    cand = m.group(0) if m else raw
    obj = None
    for attempt in (cand, re.sub(r",\s*([}\]])", r"\1", cand)):
        try:
            o = json.loads(attempt)
            if isinstance(o, dict):
                obj = o
                break
        except Exception:
            continue
    if not obj:
        return []
    lst = obj.get("speakers")
    if not isinstance(lst, list):
        return []
    out = []
    for it in lst:
        if not isinstance(it, dict):
            continue
        spk = str(it.get("speaker") or "").strip()
        if not spk:
            continue
        vps = []
        for v in (it.get("viewpoints") or []):
            v = str(v).strip()
            if v:
                vps.append(v[:200])
        try:
            w = float(it.get("weight") or 0)
        except Exception:
            w = 0.0
        out.append({
            "speaker": spk,
            "viewpoints": vps[:5],
            "weight": round(max(0.0, min(1.0, w)), 3),
            "evidence": str(it.get("evidence") or "").strip()[:200],
        })
    out.sort(key=lambda x: -x.get("weight", 0))
    return out


# ---------------------------------------------------------------------------
# 落盘（_meta/<base>.people.json —— 独立于纪要文件）
# ---------------------------------------------------------------------------
def _meta_dir():
    import config
    d = os.path.join(config.ensure_output_dir(), "_meta")
    os.makedirs(d, exist_ok=True)
    return d


def people_path(base):
    return os.path.join(_meta_dir(), "%s.people.json" % base)


def load_people(base):
    import config
    p = os.path.join(_meta_dir(), "%s.people.json" % base)
    try:
        with open(p, "r", encoding="utf-8") as f:
            return json.load(f) or {}
    except Exception:
        return {}


def save_people(base, data):
    import config
    p = os.path.join(_meta_dir(), "%s.people.json" % base)
    try:
        with open(p, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=1)
        return p
    except Exception:
        return ""


# ---------------------------------------------------------------------------
# 声纹：从录音里切出某个说话人的指纹
# ---------------------------------------------------------------------------
def speaker_segments(segments, speaker):
    """某说话人的全部时间片。"""
    out = []
    for s in (segments or []):
        if str(s.get("speaker") or "").strip() == str(speaker or "").strip():
            if s.get("start") is not None:
                out.append(s)
    return out


def speaker_embedding(audio_arr, segments, speaker):
    """某说话人的声纹向量（整句取样后求平均，与声纹库同口径）。"""
    import numpy as np
    import speaker_track as st
    if audio_arr is None:
        return None
    vecs = st.vectors_for_speaker(audio_arr, segments, speaker)
    if not vecs:
        return None
    return np.mean(np.asarray(vecs, dtype=np.float32), axis=0)
