#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""说话人标注与声纹学习。

两条链路
--------
① **人工标注**（本次会议）：录音时用户点一下「当前说话人」，前端记录
   一串时间片（谁、从第几秒到第几秒）。转写后按时间片把转写文本切给对应的人，
   同时把这些时间片的音频算成声纹存进声纹库。

② **自动识别**（下次会议）：云端 ASR 会给出 S1/S2/S3… 的说话人分段，
   对每段算声纹，与库里已登记的人比对（欧氏距离），命中就把 S1 改成真名。
   本地 ASR 没有说话人分离 → 退化为「按静音分段 + 声纹聚类」。

声纹是"尝试识别"：给置信度，不硬判定。相似度不够时保留 S1 编号。
"""
import os
import numpy as np

import voiceprint as vp
import spk_embed

SR = 16000


def _slice(audio, t0, t1):
    a = int(max(0.0, t0) * SR)
    b = int(min(len(audio) / float(SR), t1) * SR)
    if b - a < int(0.6 * SR):     # 少于 0.6 秒不做声纹
        return None
    return audio[a:b]


def vectors_from_slice(audio, t0, t1, step=3.0, min_len=0.8):
    """一段时间 → 若干 26 维声纹样本（长片段按 3 秒切窗）。"""
    seg = _slice(audio, t0, t1)
    if seg is None:
        return []
    stepn = int(step * SR)
    vecs = []
    if len(seg) > stepn:
        for i in range(0, len(seg) - stepn // 2, stepn):
            v = vp.embed(seg[i:i + stepn])
            if v is not None:
                vecs.append(v.tolist())
    else:
        v = vp.embed(seg)
        if v is not None:
            vecs.append(v.tolist())
    return vecs


def learn_from_marks(audio, marks, min_len=1.5):
    """从人工标注的时间片里提取声纹并入库。

    marks: [{"name":"张总","start":0.0,"end":12.5}, …]
    返回 {人名: 提取到的样本数}
    """
    got = {}
    eng = vp.active_engine()
    for m in (marks or []):
        name = str(m.get("name") or "").strip()
        if not name:
            continue
        seg = _slice(audio, m.get("start", 0), m.get("end", 0))
        if seg is None:
            continue
        vecs = []
        if eng == vp.ENGINE_ONNX:
            # ONNX：整段算一个嵌入（模型自己按 2 秒窗口处理）
            v = spk_embed.embed(seg)
            if v is not None:
                vecs.append(v.tolist())
        else:
            # 优先整段（音色最稳）；太短才退回 3 秒小段
            if len(seg) >= int(min_len * SR):
                v = vp.embed(seg)
                if v is not None:
                    vecs.append(v.tolist())
            step = int(3.0 * SR)
            if len(seg) > step * 2:
                for i in range(0, len(seg) - step // 2, step):
                    v = vp.embed(seg[i:i + step])
                    if v is not None:
                        vecs.append(v.tolist())
        if vecs:
            vp.save(name, vecs, meta={"src": "manual"}, engine=eng)
            got[name] = got.get(name, 0) + len(vecs)
    return got


def apply_marks_to_segments(segments, marks):
    """把转写分段按时间片打上人名。"""
    if not marks:
        return segments
    out = []
    for s in (segments or []):
        st = s.get("start")
        en = s.get("end")
        spk = s.get("speaker")
        name = None
        if st is not None:
            mid = (st + (en if en is not None else st)) / 2.0
            for m in marks:
                if m.get("start", 0) <= mid <= m.get("end", 0):
                    name = m.get("name")
                    break
        s2 = dict(s)
        if name:
            s2["speaker"] = name
            s2["speaker_raw"] = spk
        out.append(s2)
    return out


def identify_segments(audio, segments, max_z=None):
    """对已有说话人分段做声纹匹配，把 S1/S2… 换成真名。

    ★ 按**发言人聚合**后再比对（用这个人的全部发言求质心）——
      逐段比对会因为「不同人说同一句话时特征偶然接近」而认错。
    判据用归一化分数 z（距离 / 库半径），与库厚薄无关。
    返回 (新分段, 命中统计)
    """
    if not segments:
        return segments, {}
    eng = vp.active_engine()
    if max_z is None:
        max_z = vp.ONNX_MATCH_Z if eng == vp.ENGINE_ONNX else vp.MATCH_Z
    by_spk = {}
    for s in segments:
        spk = s.get("speaker")
        if spk:
            by_spk.setdefault(spk, []).append(s)
    mapping = {}
    for spk, segs in by_spk.items():
        vecs = vectors_for_speaker(audio, segs, spk)
        if not vecs:
            continue
        vec = np.mean(np.asarray(vecs, dtype=np.float32), axis=0)
        if eng == vp.ENGINE_ONNX:
            vec = vec / (np.linalg.norm(vec) + 1e-9)
        cands = vp.match(vec, max_z=max_z, top=5, engine=eng)
        if not cands:
            continue
        best, confident = vp.pick_best(cands)
        if best is None:
            continue
        # ★ 命中即回写：把这次的样本存回声纹库 → 样本越多越准
        #   只在「确实认准了」时回写 —— 认不准还回写会把错样本喂进库，越用越乱
        if confident:
            try:
                vp.save(best["name"], vecs, meta={"src": "auto", "z": best["z"]},
                        engine=eng)
            except Exception:
                pass
        mapping[spk] = best
    out = []
    hits = {}
    for s in segments:
        s2 = dict(s)
        spk = s.get("speaker")
        m = mapping.get(spk)
        if m and m.get("hit"):
            s2["speaker"] = m["name"]
            s2["speaker_raw"] = spk
            s2["speaker_sim"] = m["sim"]
            s2["speaker_z"] = m["z"]
            hits[m["name"]] = hits.get(m["name"], 0) + 1
            s2["speaker_learned"] = True
        out.append(s2)
    return out, hits


def vectors_for_speaker(audio, segments, speaker, max_vecs=48, max_seg=60.0,
                         min_utt=1.5):
    """取某个说话人的声纹样本。

    ★ 样本单位是**整句发言**（≥1.5 秒），不是固定时长切窗 ——
      实测：整句取样时类内距离 2.3-7.4；改成 5 秒切窗后类内涨到 14-27，
      因为切窗会混进静音和不同音素，音色特征被稀释。
      超长发言（>60 秒）才拆成多段，避免一段里混太多话题。

    ★ 样本要**覆盖整场会**，不能只取前 N 条 ——
      只取前 24 条等于只拿会议开头那几段，录音电平/环境在那段是特有的，
      和后面的段一比距离就飘了（实测均值向量偏差 136）。

    ★ ONNX 引擎下额外做「相邻段合并」——
      ONNX 说话人嵌入模型按 ~2 秒窗口推理，短碎片（1~2 秒）会因上下文不足
      而不稳定；把同一说话人连续的几段拼起来（跳过间隙）再算，特征稳定得多。
    """
    eng = vp.active_engine()
    mine = [s for s in (segments or [])
            if str(s.get("speaker") or "").strip() == str(speaker or "").strip()]
    mine.sort(key=lambda s: float(s.get("start") or 0))
    vecs = []
    if audio is None:
        return vecs
    if eng == vp.ENGINE_ONNX:
        return _vectors_onnx(audio, mine, max_vecs)
    for s in mine:
        if len(vecs) >= max_vecs:
            break
        t0 = float(s.get("start") or 0)
        t1 = float(s.get("end") or (t0 + 4))
        if t1 - t0 < min_utt:
            continue
        t = t0
        while t < t1 and len(vecs) < max_vecs:
            t2 = min(t1, t + max_seg)
            seg = _slice(audio, t, t2)
            if seg is not None:
                v = vp.embed(seg)
                if v is not None:
                    vecs.append(v.tolist())
            if t2 >= t1:
                break
            t = t2
    return vecs


def _vectors_onnx(audio, segs, max_vecs=48, merge_max=8, merge_gap=2.0,
                   min_block=2.0, target_block=5.0):
    """ONNX 引擎的取样：把同一说话人**相邻**的段拼成块再算嵌入。

    ★ 为什么不能直接用 ASR 的原始分段：
      云端 ASR 的分段边界很粗（1~3 秒），而且常常把一句话切在词中间。
      直接拿这些碎片算嵌入，模型上下文不足 → 特征不稳定、区分度差。
      实测：直接用原始分段，真实会议录音上留出法准确率只有 59%。

    ★ 拼接时**只取这个人自己的音频，跳过间隙**（间隙里往往是别人在说，
      混进来会污染特征）。间隙 ≤ merge_gap 秒才允许合并。

    ★ 目标块长 target_block（约 8 秒）—— 既给模型足够上下文，
      又不至于让一段里混入太多不同内容。
    """
    out = []
    if not segs:
        return out
    groups = []
    cur = []
    cur_len = 0.0
    for s in segs:
        a = float(s.get("start") or 0)
        b = float(s.get("end") or (a + 3))
        if b - a < 0.8:
            continue
        if cur and (a - cur[-1][1]) > merge_gap:
            groups.append(cur)
            cur = []
            cur_len = 0.0
        cur.append((a, b))
        cur_len += (b - a)
        if cur_len >= target_block or len(cur) >= merge_max:
            groups.append(cur)
            cur = []
            cur_len = 0.0
    if cur:
        groups.append(cur)
    for g in groups:
        pieces = []
        for (a, b) in g:
            seg = _slice(audio, a, b)
            if seg is not None:
                pieces.append(seg)
        if not pieces:
            continue
        audio_block = np.concatenate(pieces)
        if len(audio_block) < int(min_block * SR):
            continue
        v = spk_embed.embed(audio_block)
        if v is not None:
            out.append(v.tolist())
            if len(out) >= max_vecs:
                break
    return out


def rebuild_text(segments):
    """按说话人重组正文（同一人的连续句子合并）。"""
    if not segments:
        return ""
    lines = []
    cur_spk = None
    buf = []
    for s in segments:
        txt = (s.get("text") or "").strip()
        if not txt:
            continue
        spk = s.get("speaker")
        if spk != cur_spk:
            if buf:
                lines.append((cur_spk, "".join(buf)))
            cur_spk = spk
            buf = []
        buf.append(txt)
    if buf:
        lines.append((cur_spk, "".join(buf)))
    out = []
    for spk, txt in lines:
        if spk:
            out.append("【%s】%s" % (spk, txt))
        else:
            out.append(txt)
    return "\n".join(out)
