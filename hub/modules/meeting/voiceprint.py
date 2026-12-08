#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""声纹库：记住每个人说话的声音特征，下次会议尝试识别出是谁。

为什么不用深度模型
------------------
pyannote / resemblyzer / speechbrain 都要 torch（几百 MB），且本机没装。
这里用**纯 numpy 实现 MFCC**（梅尔倒谱系数）—— 声纹识别只需要
「频谱包络的统计特征」，MFCC 长期均值向量足够区分不同说话人，
零新增依赖、零下载、CPU 上毫秒级完成。

原理
----
1. 音频 → 分帧 → 汉明窗 → FFT → 功率谱
2. 功率谱 → Mel 滤波器组 → 取对数
3. → DCT → 取前 13 维 MFCC
4. 每帧的 13 维向量 → 长期平均 + 长时标准差 → 26 维声纹向量
5. 匹配时用余弦相似度（对长时均值部分做 CMVN 归一化）

局限（诚实说明）
----------------
这不是说话人验证级别的声纹（那需要训练好的 DNN embedding）。
它是「同一台设备、同一麦克风、同一会议室」的**会话内识别**——
足够把这次会的 S1/S2 认成上次教过它的人。换设备/换环境准确率会下降，
所以设计成「尝试识别 + 标注置信度」，而不是硬判定。
"""
import os
import json
import math
import numpy as np

import spk_embed
import mpaths

# 声纹库：工作台数据目录下（不再写死 ~/Library/Application Support）
VP_DIR = str(mpaths.VOICEPRINT_DIR)

SR = 16000
N_FFT = 512
HOP = 160          # 10ms 帧移
WIN = 400          # 25ms 窗
N_MEL = 26
N_MFCC = 13
EPS = 1e-10

# ★ 声纹向量版本与判定阈值
#   MFCC 引擎（v2）：13 维 MFCC 长时均值。纯 numpy、零依赖，但实测在
#     **真实会议录音上区分度不足**（类内 15~19 / 跨人 15~21，准确率 45~52%）。
#   ONNX 引擎（v3）：WeSpeaker ResNet34 预训练说话人嵌入（256 维），
#     中文 cnceleb 训练，实测可分（见 spk_embed.py 头注释）。
#   → 有 ONNX 模型就用它，没有就自动回退 MFCC，老数据不丢。
EMBED_DIM = 13     # MFCC 引擎维度
EMBED_VERSION = 2
MATCH_DIST = 7.0   # 绝对距离线（MFCC 引擎）
MATCH_Z = 0.60     # 归一化判别线：z = 距离 / 库半径（与绝对距离线同时满足才算命中）
MIN_RADIUS = 8.0   # 库半径下限（样本少时防止 z 爆炸）

# ONNX 引擎（256 维余弦空间）的判定线 —— 用 1-cosine 当距离
# 标定（6 人模拟真人录样本，带混响与电平差异）：
#   同人余弦距离中位 0.011，异人 0.335；阈值 0.15 时误命中 0%、漏判 0%
#   z（距离/库半径）：同人 0.57，异人 16.8 → 判别线 3.0
ONNX_DIM = spk_embed.EMBED_DIM
ONNX_MATCH_DIST = 0.18   # 余弦距离 ≤0.18 视为同一人
ONNX_MATCH_Z = 3.0       # z = 距离/库半径 ≤3.0（同时满足才算命中）

ENGINE_ONNX = "onnx"
ENGINE_MFCC = "mfcc"


def active_engine():
    """当前声纹引擎：ONNX 预训练嵌入模型优先，缺模型自动回退 MFCC。"""
    try:
        if spk_embed.available():
            return ENGINE_ONNX
    except Exception:
        pass
    return ENGINE_MFCC


def engine_dim(engine=None):
    e = engine or active_engine()
    return ONNX_DIM if e == ENGINE_ONNX else EMBED_DIM



# ---------------------------------------------------------------------------
# MFCC（纯 numpy）
# ---------------------------------------------------------------------------
def _mel_filterbank(sr=SR, n_fft=N_FFT, n_mel=N_MEL):
    def hz2mel(f):
        return 2595.0 * np.log10(1.0 + f / 700.0)

    def mel2hz(m):
        return 700.0 * (10 ** (m / 2595.0) - 1.0)

    fmin, fmax = 40.0, sr / 2.0
    mpts = np.linspace(hz2mel(fmin), hz2mel(fmax), n_mel + 2)
    fpts = mel2hz(mpts)
    bins = np.floor((n_fft + 1) * fpts / sr).astype(int)
    fb = np.zeros((n_mel, n_fft // 2 + 1))
    for m in range(n_mel):
        l, c, r = bins[m], bins[m + 1], bins[m + 2]
        if c == l:
            c = min(l + 1, fb.shape[1] - 1)
        if r == c:
            r = min(c + 1, fb.shape[1] - 1)
        if l < fb.shape[1]:
            fb[m, l:c] = (np.arange(l, c) - l) / float(max(1, c - l))
        if r < fb.shape[1]:
            fb[m, c:r] = (r - np.arange(c, r)) / float(max(1, r - c))
    return fb


_FB = None


def _fb():
    global _FB
    if _FB is None:
        _FB = _mel_filterbank()
    return _FB


def _dct_matrix(n_mfcc=N_MFCC, n_out=N_MEL):
    m = np.zeros((n_mfcc, n_out))
    for k in range(n_mfcc):
        for i in range(n_out):
            m[k, i] = np.cos(np.pi * k * (i + 0.5) / n_out)
    return m


_DCT = None


def _dct():
    global _DCT
    if _DCT is None:
        _DCT = _dct_matrix()
    return _DCT


def mfcc(audio, sr=SR):
    """算 MFCC 序列。audio: float32 单声道。返回 (frames, 13)。"""
    if audio is None or len(audio) < WIN * 2:
        return np.zeros((0, N_MFCC), dtype=np.float32)
    n_frames = 1 + (len(audio) - WIN) // HOP
    if n_frames < 3:
        return np.zeros((0, N_MFCC), dtype=np.float32)
    idx = np.arange(WIN)[None, :] + HOP * np.arange(n_frames)[:, None]
    frames = audio[idx] * np.hamming(WIN)[None, :]
    spec = np.abs(np.fft.rfft(frames, n=N_FFT, axis=1)) ** 2 / N_FFT
    mel = np.log(spec @ _fb().T + EPS)
    out = mel @ _dct().T
    return out[:, :N_MFCC].astype(np.float32)


def embed(audio, sr=SR):
    """把一段音频压成 13 维声纹向量（长时 MFCC 均值）。

    ★ 2026-11-13 实测标定（真实会议录音，4 个说话人 260 段）
      旧版 26 维（均值 + 标准差）在真实人声上**类内/类间重叠**：
        同人两半距离 15.3 / 17.9 / 18.3，最小异人距离只有 12.8 → 认不准人。
      改成只用均值（13 维）后：
        同人两半距离 2.3 / 3.1 / 7.4，最小异人距离 8.4 → **可分**。
      原因：标准差那一半描述的是「说话内容/语速的起伏」，是内容特征不是音色特征，
      把它加进向量反而稀释了音色差异。
      （仍然**不做 CMVN**：CMVN 会把均值——恰恰是区分音色的关键——抹掉。）

    另外：样本必须是**整句**（≥1.5 秒的连续发言），不能是固定 5 秒切窗 ——
    切窗会把静音和不同音素混进来，类内距离会从 ~7 涨到 ~27，反而更不准。
    """
    m = mfcc(audio, sr)
    if m.shape[0] < 5:
        return None
    return m.mean(axis=0).astype(np.float32)


def cosine(a, b):
    if a is None or b is None:
        return 0.0
    a = np.asarray(a, dtype=np.float64)
    b = np.asarray(b, dtype=np.float64)
    n = np.linalg.norm(a) * np.linalg.norm(b)
    if n < EPS:
        return 0.0
    return float(np.dot(a, b) / n)


def distance(a, b):
    """欧氏距离 —— 比余弦更适合本场景。

    实测（合成共振峰信号）：同人 0.38 / 近似人 3.40 / 异人 26.2，
    间隔 3.0，区分度远好于余弦（同人 1.000 vs 异人 0.909，间隔仅 0.002）。
    原因：余弦只看方向，而 MFCC 各维量纲不同，方向接近时区分不开。

    ★ 真实录音尺度（13 维纯均值）：同人 2.3-7.4，异人 8.4-52。
      所以判定阈值取 **9.0**（旧版 12.0 是按合成信号定的，真实人声会全判不中）。
    """
    if a is None or b is None:
        return 1e9
    a = np.asarray(a, dtype=np.float64)
    b = np.asarray(b, dtype=np.float64)
    return float(np.linalg.norm(a - b))


def similarity(a, b, scale=16.0):
    """把距离转成 0-1 的相似度（用于展示与阈值判断）。

    真实录音尺度下：距离 0 → 1.0，距离 8（判定线）→ 0.5，距离 16 → 0。
    """
    d = distance(a, b)
    return float(max(0.0, min(1.0, 1.0 - d / scale)))


# ---------------------------------------------------------------------------
# 声纹库（落盘）
# ---------------------------------------------------------------------------
def _path(name):
    return os.path.join(VP_DIR, _safe(name) + ".json")


def _safe(name):
    import re
    return re.sub(r"[^\w一-鿿-]+", "_", str(name or "unknown")).strip("_") or "unknown"


def list_people():
    """列出已登记的说话人。"""
    out = []
    try:
        names = os.listdir(VP_DIR)
    except Exception:
        return out
    eng = active_engine()
    want = engine_dim(eng)
    for fn in names:
        if not fn.endswith(".json"):
            continue
        if fn.startswith("_"):
            continue        # _pending.json 是待认领池，不是人
        p = os.path.join(VP_DIR, fn)
        try:
            with open(p, "r", encoding="utf-8") as f:
                d = json.load(f)
            vs = d.get("vectors") or []
            dim = len(vs[0]) if vs else 0
            # ★ 引擎不同 → 不可比，不参与匹配（但数据保留，换回旧引擎还能用）
            same = (dim == want) if dim else True
            rad = float(d.get("radius") or 0)
            out.append({
                "name": d.get("name") or fn[:-5],
                "n_samples": len(vs),
                "updated": d.get("updated", 0),
                "avg_sim": d.get("avg_sim", 0),
                "dim": dim,
                "radius": round(rad, 4),
                "note": d.get("note", "") or "",
                "engine": d.get("engine") or (ENGINE_MFCC if dim == EMBED_DIM
                                             else (ENGINE_ONNX if dim == ONNX_DIM
                                                   else "")),
                # 与当前引擎不一致的样本 → 标成 legacy，不参与匹配
                "legacy": bool(dim and dim != want),
                # ★ 混库：里面混了不止一个人的声音 → 不参与识别
                "mixed": (not same) is False and bool(vs) and is_mixed(rad, eng),
                "src": (d.get("meta") or {}).get("src", ""),
            })
        except Exception:
            continue
    out.sort(key=lambda x: -x.get("n_samples", 0))
    return out


def load(name):
    p = _path(name)
    try:
        with open(p, "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return None


def save(name, vectors, meta=None, engine=None):
    """保存/追加某人的声纹样本。

    ★ 维度不一致的旧样本会被**丢弃**，而不是混进去 ——
      混进新旧两套维度会让 profile() 整体失效，这个人从此匹配不上。
    engine 决定维度：ONNX = 256 维余弦空间，MFCC = 13 维欧氏空间。
    """
    os.makedirs(VP_DIR, exist_ok=True)
    eng = engine or active_engine()
    dim = engine_dim(eng)
    d = load(name) or {"name": name, "vectors": [], "updated": 0, "meta": {}}
    d["name"] = name
    # 换引擎 → 旧样本作废（不可比），从空库重建
    if d.get("engine") and d.get("engine") != eng and d.get("vectors"):
        d["vectors"] = []
    vecs = [v for v in (d.get("vectors") or [])
            if isinstance(v, list) and len(v) == dim]
    vecs.extend([list(map(float, v)) for v in vectors if len(v) == dim])
    # 只保留最近 48 个样本，避免文件无限增长
    d["vectors"] = vecs[-48:]
    d["updated"] = int(__import__("time").time())
    d["dim"] = dim
    d["engine"] = eng
    d["version"] = EMBED_VERSION
    # 库半径 = 样本到质心的平均距离（判别时用来归一化，见 match()）
    if d["vectors"]:
        c = np.asarray(d["vectors"], dtype=np.float32).mean(axis=0)
        if eng == ENGINE_ONNX:
            c = c / (np.linalg.norm(c) + 1e-9)
            d["radius"] = round(float(np.mean(
                [1.0 - float(v @ c) for v in d["vectors"]])), 4)
        else:
            d["radius"] = round(float(np.mean(
                [distance(v, c) for v in d["vectors"]])), 3)
    if meta:
        d.setdefault("meta", {}).update(meta)
    with open(_path(name), "w", encoding="utf-8") as f:
        json.dump(d, f, ensure_ascii=False)
    return d


def profile(name, engine=None):
    """取某人的平均声纹向量。维度不匹配的样本直接跳过（不可比）。"""
    eng = engine or active_engine()
    dim = engine_dim(eng)
    d = load(name)
    if not d:
        return None
    vs = d.get("vectors") or []
    if not vs:
        return None
    if len(vs[0]) != dim:
        return None
    arr = np.asarray(vs, dtype=np.float32)
    c = arr.mean(axis=0)
    if eng == ENGINE_ONNX:
        c = c / (np.linalg.norm(c) + 1e-9)
    return c


def radius(name, engine=None):
    """库半径：这个人自己的样本散布（样本到质心的平均距离）。

    ★ 这是归一化的关键 —— 绝对距离会随「库有多厚」漂移
      （同一个人的库从 19 条涨到 48 条，距离会从 10.2 缩到 7.56，
       固定阈值必然误判）；除以半径后就与库厚薄无关了。
    """
    eng = engine or active_engine()
    dim = engine_dim(eng)
    d = load(name)
    if not d:
        return MIN_RADIUS if eng == ENGINE_MFCC else 0.2
    r = float(d.get("radius") or 0)
    if r <= 0:
        vs = d.get("vectors") or []
        if not vs or len(vs[0]) != dim:
            return MIN_RADIUS if eng == ENGINE_MFCC else 0.2
        c = np.asarray(vs, dtype=np.float32).mean(axis=0)
        if eng == ENGINE_ONNX:
            c = c / (np.linalg.norm(c) + 1e-9)
            r = float(np.mean([1.0 - float(v @ c) for v in vs]))
        else:
            r = float(np.mean([distance(v, c) for v in vs]))
    return max(r, MIN_RADIUS if eng == ENGINE_MFCC else 0.02)


def match(vector, max_z=None, top=3, engine=None):
    """把一个声纹向量与库里所有人比对。

    返回 [{"name","dist","z","sim","n"}]，按 z 升序。
    判定用归一化分数 z = 距离 / 库半径，绝对距离 dist 只作参考 ——
    因为它随库厚薄漂移，不能单独当判据。
    """
    eng = engine or active_engine()
    dim = engine_dim(eng)
    if vector is None or len(vector) != dim:
        return []
    if max_z is None:
        max_z = ONNX_MATCH_Z if eng == ENGINE_ONNX else MATCH_Z
    dist_line = ONNX_MATCH_DIST if eng == ENGINE_ONNX else MATCH_DIST
    out = []
    for p in list_people():
        if p.get("legacy"):
            continue
        pv = profile(p["name"], eng)
        if pv is None:
            continue
        r = radius(p["name"], eng)
        # ★ 混库不参与识别：里面混了几个人的声音，谁都像，认谁都不准
        if is_mixed(r, eng):
            continue
        if eng == ENGINE_ONNX:
            d = 1.0 - float(np.dot(np.asarray(vector, dtype=np.float64), pv))
            sim = max(0.0, min(1.0, float(np.dot(np.asarray(vector, dtype=np.float64), pv))))
        else:
            d = distance(vector, pv)
            sim = similarity(vector, pv)
        z = d / r if r > 0 else 99.0
        # ★ 两条判据同时成立才算命中：
        #   绝对距离 ≤ 阈值 —— 挡住「库很厚时异人距离被平均拉近」的情况
        #   归一化 z ≤ 阈值 —— 挡住「录音电平漂移」导致的整体偏移
        out.append({"name": p["name"], "dist": round(d, 4),
                    "z": round(z, 3),
                    "sim": round(sim, 3),
                    "n": p.get("n_samples", 0),
                    "hit": (z <= max_z) and (d <= dist_line)})
    out.sort(key=lambda x: x["z"])
    return [x for x in out if x["z"] <= max_z][:top]



def forget(name):
    """删除某人的声纹记录。"""
    p = _path(name)
    if os.path.exists(p):
        os.remove(p)
        return True
    return False


# ---------------------------------------------------------------------------
# 声纹录入：把一段音频切成「整句」，逐句取 13 维 MFCC 均值入库
# ---------------------------------------------------------------------------
# ★ 为什么必须切整句，不能整段一刀切
#   实测标定（真实会议录音）：切窗取样会让类内距离从 ~7 涨到 ~27，
#   因为切窗会混进静音和不同音素，音色特征被稀释。
#   所以这里用能量做静音检测，把一段连续讲话切成若干自然句，每句一个样本。

def _rms_db(audio, sr=SR, hop=0.01, win=0.025):
    """逐帧 RMS（dB）。"""
    if audio is None or len(audio) < int(0.3 * sr):
        return np.zeros(0, dtype=np.float32), hop
    hopn = max(1, int(hop * sr))
    winn = max(hopn, int(win * sr))
    n = 1 + (len(audio) - winn) // hopn
    if n < 3:
        return np.zeros(0, dtype=np.float32), hop
    idx = np.arange(n)[:, None] * hopn + np.arange(winn)[None, :]
    frames = audio[idx]
    rms = np.sqrt(np.mean(frames ** 2, axis=1) + 1e-12)
    return (20.0 * np.log10(rms)).astype(np.float32), hop


def split_utterances(audio, sr=SR, min_len=1.5, max_len=30.0,
                     silence=0.35, pad=0.12):
    """把一段音频按静音切成若干「整句」→ [(t0, t1), …]（秒）。

    阈值自适应：以 20 分位当噪声底，95 分位当峰值，取中间偏上的位置当门限，
    这样安静环境和嘈杂环境都能用同一套参数。
    """
    if audio is None or len(audio) < int(0.4 * sr):
        return []
    db, hop = _rms_db(audio, sr)
    if db.size < 5:
        return []
    floor = float(np.percentile(db, 20))
    peak = float(np.percentile(db, 95))
    if peak - floor < 6:            # 几乎没有动态范围 → 整段当一句
        span = len(audio) / float(sr)
        if span < min_len:
            return []
        return [(0.0, min(span, max_len))]
    thr = max(floor + 7.0, floor + 0.45 * (peak - floor))
    voiced = db > thr

    # ① 去掉 <120ms 的孤立噪点
    min_gap = max(1, int(0.12 / hop))
    i = 0
    n = len(voiced)
    while i < n:
        if voiced[i]:
            j = i
            while j < n and voiced[j]:
                j += 1
            if j - i < min_gap:
                voiced[i:j] = False
            i = j
        else:
            i += 1

    # ② 收成区间，合并间隔 < silence 的相邻段
    segs = []
    i = 0
    while i < n:
        if voiced[i]:
            j = i
            while j < n and voiced[j]:
                j += 1
            segs.append([i * hop, j * hop])
            i = j
        else:
            i += 1
    merged = []
    for s in segs:
        if merged and s[0] - merged[-1][1] < silence:
            merged[-1][1] = s[1]
        else:
            merged.append(list(s))
    # ③ 去掉太短的段（但至少保留最长的那一句）
    keep = [s for s in merged if (s[1] - s[0]) >= min_len]
    if not keep:
        if merged:
            best = max(merged, key=lambda x: x[1] - x[0])
            if best[1] - best[0] >= min_len:
                keep = [best]
        else:
            return []
    # ④ 超长句切开
    out = []
    for t0, t1 in keep:
        t = t0
        while t < t1:
            t2 = min(t1, t + max_len)
            out.append((max(0.0, t - pad), min(len(audio) / float(sr), t2 + pad)))
            if t2 >= t1:
                break
            t = t2
    return out


def embed_sample(seg, sr=SR, engine=None):
    """按当前引擎算一段音频的声纹向量（返回 list，可直接入库）。"""
    eng = engine or active_engine()
    if eng == ENGINE_ONNX:
        v = spk_embed.embed(seg, sr)
        return v.tolist() if v is not None else None
    v = embed(seg, sr)
    return v.tolist() if v is not None else None


def pick_best(candidates, margin=0.75):
    """从候选里挑出「唯一可信」的那个。

    ★ 为什么需要间隔判据（margin）：
      如果库是从**多人**的录音里建的（比如从一段会议录音切了一段），
      这个人的库里其实混了好几个人的声音 → 谁的特征都能匹配上 →
      结果就是"每个人都是候选人"，等于没认出来。
      所以除了绝对距离和 z 归一化，还要求**最佳必须明显优于次佳**：
      dist_best < margin × dist_second，否则判定为"认不准"。
      margin=0.75 表示最佳要比次佳好 25% 以上。
    """
    if not candidates:
        return None, False
    cands = sorted(candidates, key=lambda x: x.get("dist", 9e9))
    best = cands[0]
    if not best.get("hit"):
        return best, False
    if len(cands) > 1:
        second = cands[1]
        # 次佳的距离必须明显大于最佳
        if second.get("dist", 9e9) <= margin * max(best.get("dist", 1e-9), 1e-6):
            return best, False
    return best, True


# 库半径上限（ONNX 余弦空间）—— 超过说明这个库里混了不止一个人的声音
# 标定（真实数据）：
#   近距离单独录样本的库：半径 0.003 ~ 0.008  ← 干净
#   从会议录音里按说话人建的库：半径 0.058 ~ 0.089 ← 远场串音导致很散
#   会议录音整段建的库：半径 0.065 ~ 0.097  ← 混了多人
# 取 0.025：既能挡住"整段混入多人"，又不会误伤近距离录的干净库。
ONNX_MAX_RADIUS = 0.025


def is_mixed(radius, engine=None):
    """这个库是不是"混的"（里面不止一个人的声音）。

    ★ 混库必须排除在识别之外：
      混库的特征是几个人的平均 → 谁都像 → 认谁都不准，
      而且还会把错误样本回写进库，越用越乱。
      实测：从会议录音整段建的库半径 0.065~0.097（判为混库）；
      近距离单独录的库半径 0.003~0.008（干净）。
    """
    eng = engine or active_engine()
    if eng == ENGINE_ONNX:
        return float(radius or 0) > ONNX_MAX_RADIUS
    return False


def enroll(name, audio, sr=SR, meta=None, engine=None):
    """把一段音频切成整句并入库 → {"samples": n, "spans": [...]}。

    与已有样本**追加**（不覆盖），所以可以分多次录，库越厚越准。

    ★ ONNX 引擎用「滑窗块」而不是「切句」：
      说话人嵌入模型按 ~2 秒窗口推理，切成 1~2 秒的碎片会因上下文不足
      而不稳定。滑窗（3 秒窗 / 1.5 秒步）能覆盖不同内容，特征更稳。
    """
    name = str(name or "").strip()
    if not name:
        return {"ok": False, "error": "缺少姓名"}
    eng = engine or active_engine()
    vecs = []
    spans = []
    if eng == ENGINE_ONNX:
        spans = _slide_windows(audio, sr)
        for (t0, t1) in spans:
            seg = audio[int(t0 * sr):int(t1 * sr)]
            v = embed_sample(seg, sr, eng)
            if v is not None:
                vecs.append(v)
    else:
        spans = split_utterances(audio, sr)
        for (t0, t1) in spans:
            seg = audio[int(t0 * sr):int(t1 * sr)]
            if seg is None or len(seg) < int(1.0 * sr):
                continue
            v = embed_sample(seg, sr, eng)
            if v is not None:
                vecs.append(v)
    if not vecs:
        # 兜底：整段当一个样本（至少 1.5 秒）
        if audio is not None and len(audio) >= int(1.5 * sr):
            v = embed_sample(audio, sr, eng)
            if v is not None:
                vecs.append(v)
                spans = [(0.0, len(audio) / float(sr))]
    if not vecs:
        return {"ok": False,
                "error": "这段音频里没听清人声（太短或全是静音），请重录"}
    before = len(load(name).get("vectors", [])) if load(name) else 0
    d = save(name, vecs, meta=meta or {"src": "enroll"}, engine=eng)
    return {"ok": True, "name": name, "samples": len(vecs),
            "total": len(d.get("vectors") or []),
            "added": len(vecs), "before": before,
            "engine": eng,
            "spans": [[round(a, 2), round(b, 2)] for a, b in spans],
            "radius": d.get("radius", 0)}


def _slide_windows(audio, sr=SR, win=3.0, hop=1.5, min_len=1.5):
    """在有声区间上滑窗 → [(t0, t1), …]。

    先用能量切出有声段，再在每段内滑窗 —— 避免把静音也切进去。
    """
    if audio is None or len(audio) < int(min_len * sr):
        return []
    db, step = _rms_db(audio, sr)
    if db.size < 5:
        return []
    floor = float(np.percentile(db, 20))
    peak = float(np.percentile(db, 95))
    thr = max(floor + 7.0, floor + 0.45 * (peak - floor)) if peak - floor >= 6 \
        else floor - 100
    voiced = db > thr
    # 找有声区间
    spans = []
    i = 0
    n = len(voiced)
    while i < n:
        if voiced[i]:
            j = i
            while j < n and voiced[j]:
                j += 1
            spans.append((i * step, j * step))
            i = j
        else:
            i += 1
    # 合并间隔 < 0.35 秒的相邻区间
    merged = []
    for s in spans:
        if merged and s[0] - merged[-1][1] < 0.35:
            merged[-1] = (merged[-1][0], s[1])
        else:
            merged.append(s)
    out = []
    W, H = win, hop
    for (a, b) in merged:
        if b - a < min_len:
            continue
        t = a
        while t < b:
            t2 = min(b, t + W)
            if t2 - t < min_len:
                break
            out.append((t, t2))
            if t2 >= b:
                break
            t += H
    return out


def create(name, note="", meta=None, engine=None):
    """新建一个空声纹档案（0 样本）—— 先把人登记进来，再慢慢录样本。"""
    name = str(name or "").strip()
    if not name:
        return {"ok": False, "error": "缺少姓名"}
    eng = engine or active_engine()
    d = load(name) or {"name": name, "vectors": [], "updated": 0, "meta": {}}
    d["name"] = name
    if note:
        d["note"] = str(note)[:120]
    if meta:
        d.setdefault("meta", {}).update(meta)
    d.setdefault("meta", {}).setdefault("src", "manual")
    d["updated"] = int(__import__("time").time())
    d["dim"] = engine_dim(eng)
    d["engine"] = eng
    with open(_path(name), "w", encoding="utf-8") as f:
        json.dump(d, f, ensure_ascii=False)
    return {"ok": True, "name": name, "n_samples": len(d.get("vectors") or []),
            "engine": eng, "note": d.get("note", "")}


def test_match(audio, sr=SR, top=4):
    """拿一段音频去库里认人 → 排行 + 是否命中（录入后自测用）。"""
    if audio is None or len(audio) < int(0.8 * sr):
        return {"ok": False, "error": "音频太短，至少录 1 秒"}
    eng = active_engine()
    if eng == ENGINE_ONNX:
        spans = _slide_windows(audio, sr, min_len=1.0)
    else:
        spans = split_utterances(audio, sr, min_len=1.0)
    if not spans:
        return {"ok": False, "error": "这段音频里没听到人声"}
    vecs = []
    for (t0, t1) in spans:
        seg = audio[int(t0 * sr):int(t1 * sr)]
        v = embed_sample(seg, sr, eng)
        if v is not None:
            vecs.append(v)
    if not vecs:
        return {"ok": False, "error": "这段音频里没听到人声"}
    query = np.mean(np.asarray(vecs, dtype=np.float32), axis=0)
    if eng == ENGINE_ONNX:
        query = query / (np.linalg.norm(query) + 1e-9)
    cands = match(query, top=99, engine=eng)
    cands = sorted(cands, key=lambda x: x["z"])[:top]
    best, confident = pick_best(cands)
    return {"ok": True, "candidates": cands,
            "engine": eng,
            "sentences": len(vecs),
            "confident": confident,
            "best": best}


# ---------------------------------------------------------------------------
# 待认领样本池（pending pool）
# ---------------------------------------------------------------------------
# 为什么需要它
# ------------
# 声纹库的入口只有两个：① 录音时人工标注；② 自动识别命中后回写。
# 问题：第一次开会时库是空的 → ② 根本不触发 → 库里永远是空的 → 死循环。
# 所以现在**先把每个说话人的声纹样本存进 pending 池**，等用户在界面上
# 把「这个发言人」认领成某个真名时，再一次性搬进正式声纹库。
# 好处：即使原始录音后来被删了，样本也不会丢。
PENDING_PATH = os.path.join(VP_DIR, "_pending.json")


def _load_pending():
    try:
        with open(PENDING_PATH, "r", encoding="utf-8") as f:
            return json.load(f) or {}
    except Exception:
        return {}


def _save_pending(d):
    os.makedirs(VP_DIR, exist_ok=True)
    try:
        with open(PENDING_PATH, "w", encoding="utf-8") as f:
            json.dump(d, f, ensure_ascii=False)
        return True
    except Exception:
        return False


def save_pending(key, vectors, meta=None):
    """存一批待认领样本。key 一般是「音频指纹|说话人」。"""
    if not key or not vectors:
        return 0
    d = _load_pending()
    rec = d.get(key) or {"vectors": [], "updated": 0, "meta": {}}
    vecs = [v for v in (rec.get("vectors") or [])
            if isinstance(v, list) and len(v) == EMBED_DIM]
    vecs.extend([list(map(float, v)) for v in vectors
                 if len(v) == EMBED_DIM])
    rec["vectors"] = vecs[-24:]
    rec["updated"] = int(__import__("time").time())
    if meta:
        rec.setdefault("meta", {}).update(meta)
    d[key] = rec
    _save_pending(d)
    return len(vecs)


def load_pending(key):
    return (_load_pending().get(key) or {}).get("vectors") or []


def list_pending():
    """列出待认领池（给界面看：哪场会还有没认领的发言人）。"""
    d = _load_pending()
    out = []
    for k, rec in d.items():
        out.append({"key": k, "n": len(rec.get("vectors") or []),
                    "updated": rec.get("updated", 0),
                    "meta": rec.get("meta") or {}})
    out.sort(key=lambda x: -x.get("updated", 0))
    return out


def drop_pending(key):
    d = _load_pending()
    if key in d:
        d.pop(key, None)
        _save_pending(d)
        return True
    return False
