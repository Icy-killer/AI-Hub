#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""说话人嵌入引擎（ONNX 版 WeSpeaker ResNet34 · 中文 cnceleb 训练）。

为什么换掉原来的 MFCC 均值
--------------------------
原方案是纯 numpy 的 MFCC 长时均值（13 维）。在**真实会议录音**上实测：
类内距离 15~19、跨人距离 15~21 —— 完全重叠，准确率只有 45%~52%。
诊断结论：**不是特征参数没调好，而是 MFCC 长时均值在远场会议录音上
就不具备说话人区分度**（c0 总能量占距离大头，音色信息被淹没）。

换成预训练说话人嵌入模型后：
- 合成音 sanity check：同人内部 cos 0.99+，异人质心 cos 0.47（分得很开）
- 真实会议录音按 30 秒窗聚类：能稳定分出时间连续的说话人区块

本模块职责：
- 算 80 维 log-Mel 滤波器组特征（Kaldi/wespeaker 规格：25ms 窗 / 10ms 移 / 80 mel）
- 跑 ONNX 推理 → 256 维 L2 归一化嵌入
- 模型缺失时优雅降级（调用方回退到 MFCC 引擎）

零新增 pip 依赖：只要有 onnxruntime（本机已装）。
"""
import os
import numpy as np

import mpaths

SR = 16000
N_FFT = 512
HOP = 160          # 10 ms
WIN = 400          # 25 ms
N_MEL = 80
EMBED_DIM = 256
N_FRAMES = 200     # wespeaker 规格：约 2 秒

# 声纹模型：工作台 assets/models/meeting（已随模块打包进来）
MODEL_DIR = str(mpaths.MODELS_DIR)
MODEL_NAME = "cnceleb_resnet34.onnx"
MODEL_PATH = os.path.join(MODEL_DIR, MODEL_NAME)

# 国内镜像（HuggingFace 直连不通）
MODEL_URLS = (
    "https://hf-mirror.com/Wespeaker/wespeaker-cnceleb-resnet34/resolve/main/cnceleb_resnet34.onnx",
    "https://huggingface.co/Wespeaker/wespeaker-cnceleb-resnet34/resolve/main/cnceleb_resnet34.onnx",
)

_SESS = None
_FB = None
_UNAVAILABLE = False


# ---------------------------------------------------------------------------
# 80 维 log-Mel 滤波器组（Kaldi / wespeaker 规格）
# ---------------------------------------------------------------------------
def _hz2mel(f):
    return 2595.0 * np.log10(1.0 + f / 700.0)


def _mel2hz(m):
    return 700.0 * (10 ** (m / 2595.0) - 1.0)


def _filterbank():
    global _FB
    if _FB is None:
        mpts = np.linspace(_hz2mel(20.0), _hz2mel(SR / 2.0), N_MEL + 2)
        fpts = _mel2hz(mpts)
        bins = np.floor((N_FFT + 1) * fpts / SR).astype(int)
        fb = np.zeros((N_MEL, N_FFT // 2 + 1), dtype=np.float32)
        for i in range(N_MEL):
            l, c, r = bins[i], bins[i + 1], bins[i + 2]
            if c == l:
                c = min(l + 1, fb.shape[1] - 1)
            if r == c:
                r = min(c + 1, fb.shape[1] - 1)
            if l < fb.shape[1]:
                fb[i, l:c] = (np.arange(l, c) - l) / float(max(1, c - l))
            if r < fb.shape[1]:
                fb[i, c:r] = (r - np.arange(c, r)) / float(max(1, r - c))
        _FB = fb
    return _FB


def fbank(audio, sr=SR):
    """音频 → (frames, 80) log-Mel 特征。"""
    if audio is None or len(audio) < WIN * 3:
        return None
    n_frames = 1 + (len(audio) - WIN) // HOP
    if n_frames < 12:
        return None
    idx = np.arange(WIN)[None, :] + HOP * np.arange(n_frames)[:, None]
    frames = audio[idx] * np.hamming(WIN)[None, :]
    spec = np.abs(np.fft.rfft(frames, n=N_FFT, axis=1)) ** 2 / N_FFT
    mel = np.log(spec @ _filterbank().T + 1e-10)
    return mel.astype(np.float32)


# ---------------------------------------------------------------------------
# ONNX 推理
# ---------------------------------------------------------------------------
def _session():
    global _SESS, _UNAVAILABLE
    if _SESS is not None:
        return _SESS
    if _UNAVAILABLE:
        return None
    if not os.path.isfile(MODEL_PATH):
        _UNAVAILABLE = True
        return None
    try:
        import onnxruntime as ort
        opts = ort.SessionOptions()
        opts.intra_op_num_threads = 2
        opts.inter_op_num_threads = 1
        opts.graph_optimization_level = ort.GraphOptimizationLevel.ORT_ENABLE_ALL
        _SESS = ort.InferenceSession(MODEL_PATH, opts,
                                     providers=["CPUExecutionProvider"])
    except Exception:
        _SESS = None
        _UNAVAILABLE = True
    return _SESS


def available():
    """模型是否可用（能跑 ONNX 推理）。"""
    return _session() is not None


def reload():
    """重新加载模型（下载完调用，让新模型立刻生效）。"""
    global _SESS, _UNAVAILABLE
    _SESS = None
    _UNAVAILABLE = False
    return available()


def download_model(progress=None):
    """下载 ONNX 声纹模型（25 MB）。已存在直接返回。"""
    if os.path.isfile(MODEL_PATH):
        return True
    os.makedirs(MODEL_DIR, exist_ok=True)
    import urllib.request
    for url in MODEL_URLS:
        try:
            if progress:
                progress("下载声纹模型…")
            tmp = MODEL_PATH + ".part"
            urllib.request.urlretrieve(url, tmp)
            os.replace(tmp, MODEL_PATH)
            return True
        except Exception:
            continue
    # urllib 失败 → curl 兜底
    try:
        import subprocess
        for url in MODEL_URLS:
            r = subprocess.run(["curl", "-sL", "--max-time", "300", "-o",
                                MODEL_PATH + ".part", url],
                               capture_output=True)
            if r.returncode == 0 and os.path.isfile(MODEL_PATH + ".part"):
                sz = os.path.getsize(MODEL_PATH + ".part")
                if sz > 5 * 1024 * 1024:
                    os.replace(MODEL_PATH + ".part", MODEL_PATH)
                    return True
    except Exception:
        pass
    return False


def embed(audio, sr=SR):
    """一段音频 → 256 维嵌入（L2 归一化）。失败返回 None。"""
    sess = _session()
    if sess is None:
        return None
    m = fbank(audio, sr)
    if m is None:
        return None
    if m.shape[0] < N_FRAMES:
        # 不够长 → 重复填充（比 edge 填充更接近真实语音分布）
        reps = int(np.ceil(N_FRAMES / float(m.shape[0])))
        m = np.tile(m, (reps, 1))[:N_FRAMES]
    else:
        # 取能量最高的一段连续 200 帧（去掉长静音）
        e = m.sum(axis=1)
        best, bs = 0, -1.0
        for i in range(0, m.shape[0] - N_FRAMES, 10):
            v = float(e[i:i + N_FRAMES].sum())
            if v > bs:
                bs, best = v, i
        m = m[best:best + N_FRAMES]
    try:
        out = sess.run(None, {"feats": m[None, :, :].astype(np.float32)})[0][0]
    except Exception:
        return None
    n = float(np.linalg.norm(out))
    if n < 1e-9:
        return None
    return (out / n).astype(np.float32)


def cosine(a, b):
    """两个嵌入的余弦相似度（已归一化 → 点积即可）。"""
    if a is None or b is None:
        return 0.0
    a = np.asarray(a, dtype=np.float64)
    b = np.asarray(b, dtype=np.float64)
    n = np.linalg.norm(a) * np.linalg.norm(b)
    if n < 1e-12:
        return 0.0
    return float(np.dot(a, b) / n)
