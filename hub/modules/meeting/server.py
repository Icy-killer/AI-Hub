#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
会议录音转纪要 · 本地独立应用（固定端口 8790）
==============================================
浏览器录音 → 本地服务 → ASR(云端 MiniMax / 本地 faster-whisper)
→ LLM(云端 MiniMax / 本地 LM Studio) → 结构化 JSON → render.py 出多图表纪要
→ 三键导出：ima 知识库 / Markdown / HTML 长图

依赖：标准库 + imageio-ffmpeg（本地 ASR 另需 faster-whisper）
"""
import os, sys, io, re, json, time, uuid, shutil, base64, subprocess, tempfile, threading, hashlib, random, platform
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse, parse_qs
import urllib.request, urllib.error, urllib.parse

import config
import render
import blocks as blocks_mod
import dictionary
import templates
import voiceprint
import speaker_track
import spk_embed
import styles
import ima_client
import chat as chat_mod
import insight
import doctor
import mpaths
import projects
import beautify
import hub_ai
import store
import recap_import

# ---------------------------------------------------------------------------
# 基础常量
# ---------------------------------------------------------------------------
HOST = os.environ.get("RECORDER_HOST", "127.0.0.1")
PORT = int(os.environ.get("RECORDER_PORT", "8911"))
BASE_DIR = mpaths.MODULE_DIR
WORK_DIR = mpaths.WORK_DIR
os.makedirs(WORK_DIR, exist_ok=True)

SERVICE_STARTED = time.time()      # 服务启动时刻（给 /api/status 算 uptime）

# 全局处理锁：同一时刻只跑一个转写/生成任务
PROC_LOCK = threading.Lock()
CHAT_LOCK = threading.Lock()      # AI 对话单独一把锁：不阻塞录音/生成流程
# 实时进度（供前端轮询，避免长请求在前端"看起来卡死"）
PROGRESS = {"running": False, "stage": "", "text": "", "pct": 0,
            "started": 0, "base": "", "error": ""}
PROGRESS_LOCK = threading.Lock()


def set_progress(stage, text, pct=None):
    with PROGRESS_LOCK:
        PROGRESS["stage"] = stage
        PROGRESS["text"] = text
        if pct is not None:
            PROGRESS["pct"] = pct
        PROGRESS["running"] = stage not in ("done", "error")


def get_progress():
    with PROGRESS_LOCK:
        return dict(PROGRESS)

MINIMAX_BASE = "https://api.minimax.cn/v1"       # 国内域名（该 key 仅 .cn 有效）
ASR_ENDPOINT = MINIMAX_BASE + "/speech_to_text"
ASR_MODEL = "asr-1.0"
CHAT_ENDPOINT = MINIMAX_BASE + "/chat/completions"

MAX_CHUNK_SEC = 480          # MiniMax ASR 单次上限 500s，留 margin
MAX_FILE_MB = 300
HTTP_TIMEOUT = 600          # 长会议转写很长 + 块化输出更长，云端要多给点时间
                            # （240s 会超时 → 误判成额度用尽 → 降级本地慢模型）
LOCAL_LLM_TIMEOUT = 1500   # 本地大模型慢，单独放宽到 25 分钟

# ---------------------------------------------------------------------------
# ffmpeg 定位
# ---------------------------------------------------------------------------
def find_ffmpeg():
    try:
        import imageio_ffmpeg
        p = imageio_ffmpeg.get_ffmpeg_exe()
        if p and os.path.exists(p):
            return p
    except Exception:
        pass
    # 当前解释器没装 imageio_ffmpeg 时，去 WorkBuddy 管理的 python 里找二进制
    import glob as _glob
    for pat in (
        os.path.expanduser("~/.workbuddy/binaries/python/versions/*/lib/"
                           "python*/site-packages/imageio_ffmpeg/binaries/ffmpeg-macos-*"),
        os.path.expanduser("~/.workbuddy/binaries/python/versions/*/lib/"
                           "python*/site-packages/imageio_ffmpeg/binaries/ffmpeg-linux*"),
    ):
        hits = sorted(_glob.glob(pat))
        for h in reversed(hits):  # 取版本号最大的
            if os.path.exists(h) and os.access(h, os.X_OK):
                return h
    for cand in ("ffmpeg", "/opt/homebrew/bin/ffmpeg", "/usr/local/bin/ffmpeg"):
        if shutil.which(cand) or os.path.exists(cand):
            return cand
    return None


FFMPEG = find_ffmpeg()

# 长图截图用的 chrome-headless-shell
CHROME_CANDIDATES = [
    os.path.expanduser(
        "~/Library/Caches/ms-playwright/chromium_headless_shell-1248/"
        "chrome-headless-shell-mac-arm64/chrome-headless-shell"),
    os.path.expanduser(
        "~/Library/Caches/ms-playwright/chromium_headless_shell-1200/"
        "chrome-headless-shell-mac-arm64/chrome-headless-shell"),
    "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
    "/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge",
]


def find_chrome():
    for p in CHROME_CANDIDATES:
        if os.path.exists(p):
            return p
    import glob
    hits = sorted(glob.glob(os.path.expanduser(
        "~/Library/Caches/ms-playwright/chromium_headless_shell-*/"
        "chrome-headless-shell-mac-*/chrome-headless-shell")), reverse=True)
    return hits[0] if hits else None


# ---------------------------------------------------------------------------
# 轻量 HTTP 客户端
# ---------------------------------------------------------------------------
def http_request(url, data=None, headers=None, timeout=HTTP_TIMEOUT):
    """发起请求，返回 (status:int, body:str)。"""
    hdrs = dict(headers or {})
    req = urllib.request.Request(url, data=data, method="POST" if data is not None else "GET")
    for k, v in hdrs.items():
        req.add_header(k, v)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return resp.status, resp.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as e:
        try:
            body = e.read().decode("utf-8", "replace")
        except Exception:
            body = ""
        return e.code, body or ("HTTP %d" % e.code)
    except Exception as e:
        # ★ urllib 握手失败（代理拦截 / TLS 环境差异）时，用 curl 再试一次。
        #   实测某些网络环境下 urllib 报 SSL UNEXPECTED_EOF，而 curl 一切正常 ——
        #   有这个兜底，云端模型不会因为"客户端实现"而整体不可用。
        out = _curl_request(url, data, hdrs, timeout)
        if out and out[0]:
            return out
        return 0, "NETWORK_ERROR: %s" % str(e)[:200]


def _curl_request(url, data=None, headers=None, timeout=60):
    """curl 兜底请求 → (status, body)。curl 不可用时返回 (0, "")。"""
    try:
        cmd = ["curl", "-sS", "--no-buffer", "-m", str(int(timeout)),
               "-w", "\n%{http_code}"]
        for k, v in (headers or {}).items():
            cmd += ["-H", "%s: %s" % (k, v)]
        if data is not None:
            cmd += ["--data-binary", "@-"]
        cmd.append(url)
        p = subprocess.run(cmd, input=(data if data is not None else None),
                           stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                           timeout=int(timeout) + 20)
        out = p.stdout.decode("utf-8", "replace")
        body, _, code = out.rpartition("\n")
        try:
            status = int(code.strip())
        except Exception:
            status = 0
        if status:
            return status, body
        return 0, out
    except Exception:
        return 0, ""


def http_get_json(url, headers=None, timeout=20):
    return http_request(url, data=None, headers=headers, timeout=timeout)


def build_multipart(fields, files):
    """fields:{name:str}; files:{name:(filename,bytes,mime)}"""
    boundary = "----wbrecorder" + uuid.uuid4().hex
    buf = io.BytesIO()
    for name, value in fields.items():
        buf.write(("--%s\r\n" % boundary).encode())
        buf.write(('Content-Disposition: form-data; name="%s"\r\n\r\n' % name).encode())
        buf.write(str(value).encode("utf-8"))
        buf.write(b"\r\n")
    for name, (filename, content, mime) in files.items():
        buf.write(("--%s\r\n" % boundary).encode())
        buf.write(('Content-Disposition: form-data; name="%s"; filename="%s"\r\n'
                   % (name, filename)).encode())
        buf.write(("Content-Type: %s\r\n\r\n" % mime).encode())
        buf.write(content)
        buf.write(b"\r\n")
    buf.write(("--%s--\r\n" % boundary).encode())
    return buf.getvalue(), "multipart/form-data; boundary=" + boundary


# ---------------------------------------------------------------------------
# 音频处理
# ---------------------------------------------------------------------------
def run_ffmpeg(args, timeout=900):
    proc = subprocess.run([FFMPEG] + args, stdout=subprocess.PIPE,
                          stderr=subprocess.STDOUT, timeout=timeout)
    if proc.returncode != 0:
        raise RuntimeError("ffmpeg 失败(%d): %s"
                           % (proc.returncode, proc.stdout.decode("utf-8", "replace")[-1200:]))
    return proc


def probe_duration(path):
    try:
        out = subprocess.run([FFMPEG, "-hide_banner", "-i", path],
                             stdout=subprocess.PIPE, stderr=subprocess.STDOUT
                             ).stdout.decode("utf-8", "replace")
        m = re.search(r"Duration:\s*(\d+):(\d+):(\d+(?:\.\d+)?)", out)
        if m:
            h, mi, s = m.groups()
            return int(h) * 3600 + int(mi) * 60 + float(s)
    except Exception:
        pass
    return None


def transcode_to_mono(path, tag):
    """转码 mono 16k mp3（体积小、ASR 友好）。"""
    out = os.path.join(WORK_DIR, "%s_mono.mp3" % tag)
    run_ffmpeg(["-y", "-i", path, "-vn", "-ac", "1", "-ar", "16000", "-b:a", "48k", out])
    return out


def split_audio(src_path, tag):
    dur = probe_duration(src_path) or 0.0
    if dur <= MAX_CHUNK_SEC + 5:
        return [(0, src_path)]
    parts = []
    n = int(dur // MAX_CHUNK_SEC) + 1
    for i in range(n):
        outp = os.path.join(WORK_DIR, "%s_p%03d.mp3" % (tag, i))
        run_ffmpeg(["-y", "-ss", str(i * MAX_CHUNK_SEC), "-t", str(MAX_CHUNK_SEC),
                    "-i", src_path, "-ac", "1", "-ar", "16000", "-b:a", "48k", outp])
        if os.path.getsize(outp) > 500:
            parts.append((i, outp))
    return parts


# ---------------------------------------------------------------------------
# ASR · 云端 MiniMax
# ---------------------------------------------------------------------------
def asr_minimax_chunk(path, api_key):
    with open(path, "rb") as f:
        content = f.read()
    body, ctype = build_multipart(
        fields={"model": ASR_MODEL, "response_format": "verbose_json", "language": "auto"},
        files={"file": (os.path.basename(path), content, "audio/mpeg")},
    )
    status, raw = http_request(ASR_ENDPOINT, data=body,
                               headers={"Authorization": "Bearer " + api_key,
                                        "Content-Type": ctype})
    data = json.loads(raw) if raw.strip().startswith("{") else {}
    if _is_quota_error(status, raw):
        raise QuotaError(_quota_message(status, raw))
    if status != 200:
        raise RuntimeError("MiniMax ASR HTTP %d: %s" % (status, (raw or "")[:400]))
    br = data.get("base_resp") or {}
    if br.get("status_code") not in (0, None):
        raise RuntimeError("MiniMax ASR: %s" % json.dumps(br, ensure_ascii=False))
    return data


def asr_minimax(chunks, api_key, on_progress=None):
    all_segments, text_parts = [], []
    n_speakers, total_sec = 0, 0.0
    keys = _available_keys()
    if api_key:
        if api_key in keys:
            keys.remove(api_key)
        keys.insert(0, api_key)
    elif not keys:
        keys = [api_key]
    ki = 0
    for idx, path in chunks:
        if on_progress:
            on_progress("asr", "云端转写 %d/%d" % (idx + 1, len(chunks)))
        while True:
            try:
                data = asr_minimax_chunk(path, keys[ki])
                break
            except QuotaError:
                _mark_key_dead(keys[ki], "额度用尽")
                if ki >= len(keys) - 1:
                    raise
                ki += 1
                if on_progress:
                    on_progress("asr", "Key %d 额度用尽，轮换到备用 Key %d/%d…"
                                % (ki, ki + 1, len(keys)))
            except Exception as e:
                if ki >= len(keys) - 1 or not _is_transient(e):
                    raise
                ki += 1
                if on_progress:
                    on_progress("asr", "Key %d 请求异常，轮换到备用 Key %d/%d…"
                                % (ki, ki + 1, len(keys)))
        result = data.get("result") or {}
        segs = data.get("segments") or result.get("segments") or []
        offset = idx * MAX_CHUNK_SEC
        for s in segs:
            all_segments.append({
                "start": round((s.get("start") or 0) + offset, 1),
                "end": round((s.get("end") or 0) + offset, 1),
                "speaker": s.get("speaker"),
                "text": (s.get("text") or "").strip(),
            })
        text_parts.append(data.get("text") or result.get("text") or "")
        spk_n = data.get("n_speakers", result.get("n_speakers", 0)) or 0
        n_speakers = max(n_speakers, int(spk_n))
        dur = data.get("duration") or result.get("duration") or 0
        total_sec += float(dur) if dur else (probe_duration(path) or MAX_CHUNK_SEC)

    text = "\n".join(t for t in text_parts if t).strip()
    if not text:
        text = "".join(s["text"] for s in all_segments)
    if not n_speakers:
        n_speakers = len({s["speaker"] for s in all_segments if s.get("speaker") is not None})
    return {"text": text, "n_speakers": n_speakers, "segments": all_segments,
            "duration": round(total_sec, 1), "engine": "MiniMax ASR"}


# ---------------------------------------------------------------------------
# ASR · 本地 faster-whisper（模型单例 + 懒加载）
# ---------------------------------------------------------------------------
_MODEL_CACHE = {}
_MODEL_LOCK = threading.Lock()
# 本地语音模型根目录：工作台 assets/models/meeting（已随模块打包进来）
MODEL_ROOT = str(mpaths.MODELS_DIR)
os.makedirs(MODEL_ROOT, exist_ok=True)

# 本地模型候选目录名（curl 手工下载的放在 MODEL_ROOT 下）
LOCAL_MODEL_DIRS = {
    "tiny": "faster-whisper-tiny",
    "base": "faster-whisper-base",
    "small": "faster-whisper-small",
    "medium": "faster-whisper-medium",
    "large-v3": "faster-whisper-large-v3",
}
# 同一份模型的别名（指向同一目录，UI 只显示主名）
LOCAL_MODEL_ALIAS = {"large": "large-v3"}


def local_model_path(name):
    """优先用 MODEL_ROOT 下已下载好的目录，否则交给 faster-whisper 在线拉取。"""
    name = LOCAL_MODEL_ALIAS.get(name, name)
    d = LOCAL_MODEL_DIRS.get(name)
    if d:
        p = os.path.join(MODEL_ROOT, d)
        if os.path.exists(os.path.join(p, "model.bin")):
            return p
    return name


def _normalize_model_dir(model_name):
    """把 faster-whisper 下载的 models--Systran--faster-whisper-X 目录
    整理成 faster-whisper-X，让「已安装模型」列表能认出来。

    用符号链接指向 blob 真实文件 —— 不复制 3GB 的大文件。
    """
    d = LOCAL_MODEL_DIRS.get(model_name)
    if not d:
        return False
    tgt = os.path.join(MODEL_ROOT, d)
    if os.path.exists(os.path.join(tgt, "model.bin")):
        return True
    src = os.path.join(MODEL_ROOT, "models--Systran--" + d)
    if not os.path.exists(src):
        return False
    try:
        snap = os.path.join(src, "snapshots")
        if not os.path.isdir(snap):
            return False
        for sub in sorted(os.listdir(snap)):
            sp = os.path.join(snap, sub)
            if not os.path.isdir(sp):
                continue
            if not os.path.exists(os.path.join(sp, "model.bin")):
                continue          # 快照不完整（下载中断），跳过
            os.makedirs(tgt, exist_ok=True)
            for fn in os.listdir(sp):
                src_f = os.path.join(sp, fn)
                dst_f = os.path.join(tgt, fn)
                if os.path.exists(dst_f):
                    continue
                try:
                    os.symlink(os.path.realpath(src_f), dst_f)
                except Exception:
                    try:
                        shutil.copyfile(os.path.realpath(src_f), dst_f)
                    except Exception:
                        pass
            return os.path.exists(os.path.join(tgt, "model.bin"))
    except Exception:
        pass
    return False


# ---------------------------------------------------------------------------
# 本地语音模型安装（后台任务 + 进度）
# ---------------------------------------------------------------------------
ASR_INSTALL = {"running": False, "step": "", "pct": 0, "error": "", "model": ""}


def _install_asr_model(name):
    """装 faster-whisper 库 → 下载模型 → 整理目录。

    ★ 这里原来有四个坑，一次性修掉：
      ① 库没装就直接报 "No module named 'faster_whisper'" → 现在先自动 pip 装库
      ② 下载完只建了个空目录，没整理 → 装完还是检测不到 → 现在调 _normalize_model_dir
      ③ 模型目录硬编码 macOS 路径 → 现在用 MODEL_ROOT（跨平台）
      ④ Apple Silicon 也用 CPU 跑 → 现在优先用 MPS（快约 40%）
    """
    global ASR_INSTALL
    try:
        # ① 库
        try:
            import faster_whisper  # noqa: F401
            ASR_INSTALL.update({"step": "faster-whisper 已就绪", "pct": 12})
        except Exception:
            ASR_INSTALL.update({"step": "正在安装 faster-whisper 库（首次较慢）…",
                                "pct": 8})
            p = subprocess.run(
                [sys.executable, "-m", "pip", "install", "--quiet",
                 "--disable-pip-version-check",
                 "-i", "https://pypi.tuna.tsinghua.edu.cn/simple",
                 "faster-whisper"],
                stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=1800)
            import faster_whisper  # noqa: F401
            ASR_INSTALL.update({"step": "库安装完成", "pct": 20})
        # ② 下载
        os.environ.setdefault("HF_ENDPOINT", "https://hf-mirror.com")
        os.makedirs(MODEL_ROOT, exist_ok=True)
        ASR_INSTALL.update({"step": "正在下载模型 %s（几个 G，视网速几分钟）…" % name,
                            "pct": 35})
        from faster_whisper import WhisperModel
        use_mps = (sys.platform == "darwin"
                   and platform.machine() == "arm64")
        m = WhisperModel(name, device=("mps" if use_mps else "cpu"),
                          compute_type=("float16" if use_mps else "int8"),
                          download_root=MODEL_ROOT)
        # ③ 整理目录（faster-whisper 下载成 models--Systran--xxx，要归一化）
        ASR_INSTALL.update({"step": "整理模型目录…", "pct": 88})
        _normalize_model_dir(name)
        ASR_INSTALL.update({"step": "完成", "pct": 100, "running": False})
    except Exception as e:
        ASR_INSTALL.update({"running": False, "step": "失败",
                            "error": str(e)[:300]})


def _safe_installed_models():
    """已安装的本地语音模型（任何异常都返回空列表，不让接口整个挂掉）。"""
    try:
        return installed_local_models()
    except Exception:
        return []


def installed_local_models():
    """列出已安装的本地模型。会自动把 Systran 目录整理成可直接用的结构。"""
    out = []
    for name, d in LOCAL_MODEL_DIRS.items():
        p = os.path.join(MODEL_ROOT, d)
        if not os.path.exists(os.path.join(p, "model.bin")):
            # 还没整理过 → 先整理（下载完但没加载过的情况）
            _normalize_model_dir(name)
        mb = os.path.join(p, "model.bin")
        if os.path.exists(mb):
            try:
                sz = round(os.path.getsize(mb) / 1048576)
            except Exception:
                sz = 0
            out.append({"name": name, "path": p, "size_mb": sz})
    return out


# ASR 提示词：由 dictionary 模块按当前配置动态生成（预置词 + 用户自录词）
def _whisper_prompt():
    if not config.get("dictionary_enabled"):
        return ("以下是一段中文商务会议记录，涉及空调产品上市、渠道经营与销售目标。")
    return dictionary.asr_prompt(config.get("custom_dictionary", ""),
                                extra=config.get("dictionary_extra") or {})


WHISPER_PROMPT = (
    "以下是一段中文商务会议记录，涉及空调产品上市、渠道经营与销售目标。"
    "常见词汇：套系、首销、预售、现货、备货、授权渠道、终端、物料、样机、陈列、"
    "直播、种草、蓄水、引爆、排期、节点、经营体、事业部、发布会、科创园、"
    "柜机、挂机、多联机、风管机、全空气、旧改、楼配、呆滞、安装卡。"
)


def _get_whisper(model_name, compute_type="auto"):
    model_name = LOCAL_MODEL_ALIAS.get(model_name, model_name)
    key = "%s|%s" % (model_name, compute_type)
    with _MODEL_LOCK:
        if key in _MODEL_CACHE:
            return _MODEL_CACHE[key]
        from faster_whisper import WhisperModel
        t0 = time.time()
        path = local_model_path(model_name)
        # 优先 Apple Silicon 的 MPS（约快 40%），不可用则回退 CPU int8
        m = None
        if compute_type in ("auto", "mps"):
            try:
                m = WhisperModel(path, device="mps", compute_type="float16",
                                 download_root=MODEL_ROOT, num_workers=1)
            except Exception:
                m = None
        if m is None:
            ct = "int8" if compute_type in ("auto", "mps") else compute_type
            m = WhisperModel(path, device="cpu", compute_type=ct,
                             download_root=MODEL_ROOT, num_workers=1)
        _MODEL_CACHE[key] = m
        _normalize_model_dir(model_name)
        sys.stderr.write("[recorder] whisper %s loaded in %.1fs\n" % (model_name, time.time() - t0))
        return m


def _decode_audio_16k(path):
    """用 ffmpeg 解码成 16kHz 单声道 float32 numpy 数组。

    绕开 faster-whisper 内置的 PyAV 解码（1.2.1 与 PyAV 19 的
    metadata_errors 参数不兼容，会直接抛 TypeError）。
    """
    import numpy as np
    if not FFMPEG:
        raise RuntimeError("未找到 ffmpeg，无法解码音频。")
    proc = subprocess.run(
        [FFMPEG, "-nostdin", "-threads", "0", "-i", path,
         "-f", "s16le", "-ac", "1", "-acodec", "pcm_s16le", "-ar", "16000", "-"],
        stdout=subprocess.PIPE, stderr=subprocess.PIPE, check=False)
    raw = proc.stdout or b""
    if len(raw) < 3200:
        raise RuntimeError("音频解码失败：%s" % (proc.stderr or b"")[-300:].decode("utf-8", "replace"))
    arr = np.frombuffer(raw, np.int16).astype(np.float32) / 32768.0
    return arr


def _trim_repetition(text, max_repeat=3):
    """截掉「同一句连续重复」的幻觉段落。

    Whisper 在静音/纯音轨上容易产生 "测试测试测试…" 这类循环，
    压缩比检测抓不到（内容短），需要显式去重。
    """
    if not text:
        return text
    out = []
    for seg in text.split("\n"):
        s = seg.strip()
        if not s:
            continue
        # 句内重复：同一小片段连续出现 max_repeat 次以上 → 只留一次
        m = re.match(r"^(.{2,12}?)\1{2,}$", s)
        if m:
            s = m.group(1)
        else:
            # 片段级重复：整段在文末连续出现多次
            for _ in range(4):
                if len(s) > 40 and s[-20:] == s[-40:-20]:
                    s = s[:-20]
                else:
                    break
        out.append(s)
    # 跨段重复：最后几段完全相同 → 去掉重复段
    seen_tail = []
    for seg in out:
        if seen_tail and seen_tail[-1] == seg:
            continue
        seen_tail.append(seg)
        if len(seen_tail) > 6:
            seen_tail.pop(0)
    # 全局：某短句在全文出现超过 max_repeat 次 → 只保留前 N 次
    from collections import Counter
    cnt = Counter(x for x in out if 3 <= len(x) <= 30)
    over = {k for k, v in cnt.items() if v > max_repeat}
    if over:
        res, used = [], Counter()
        for seg in out:
            if seg in over:
                used[seg] += 1
                if used[seg] > max_repeat:
                    continue
            res.append(seg)
        out = res
    return "\n".join(out).strip()


# Whisper 幻觉特征词：网络口播/空转时段的经典输出
_HALLUCIN_MARKERS = (
    "请不吝点赞", "订阅", "转发", "打赏", "明镜", "点点栏目", "感谢观看",
    "以上是本次", "字幕由", "Amara.org", "字幕志愿者", "谢谢大家",
    "请大家", "欢迎回来", "下次再见", "未完待续",
)


def _looks_hallucinated(text, min_len=6):
    """判断识别结果是否是 Whisper 幻觉（空音频/静音段的复读）。"""
    t = (text or "").strip()
    if not t:
        return True
    for m in _HALLUCIN_MARKERS:
        if m in t:
            return True
    # 单句重复（去重后几乎没剩下内容）
    if len(t) >= 12 and len(set(t)) <= 3:
        return True
    return False


def asr_local(path, model_name="small", compute_type="auto",
              language="zh", on_progress=None):
    try:
        from faster_whisper import WhisperModel  # noqa
    except Exception as e:
        raise RuntimeError(
            "本地 ASR 不可用：当前这个 Python 环境没装 faster-whisper（%s）。\n"
            "两条路：① 在「设置 → 本地语音识别」点「下载安装」，"
            "会自动把库装上；② 装完仍不行，就在设置里把语音识别引擎切回「云端 MiniMax」。"
            % e)
    model = _get_whisper(model_name, compute_type)
    if on_progress:
        on_progress("asr", "本地 Whisper 转写中…")
    audio = _decode_audio_16k(path)

    # ★ beam_size 原来写死 8 —— 这是本地转写慢的主因（比默认的 5 还慢一截）。
    #   改成可配置：默认 5（准确率与速度的平衡点），
    #   追求速度可以设 1（贪心解码，实测再快 2~3 倍，准确率略降）。
    try:
        beam = int(config.get("asr_local_beam") or 5)
    except Exception:
        beam = 5
    beam = max(1, min(8, beam))
    base_kw = dict(
        language=(language or "zh"), beam_size=beam,
        initial_prompt=_whisper_prompt(),
        condition_on_previous_text=False,
        temperature=[0.0, 0.2, 0.4, 0.6],
        compression_ratio_threshold=2.4,
        log_prob_threshold=-1.0,
        no_speech_threshold=0.6,
        # ↓ 抑制幻觉重复：没有这两项，medium 在短音频上会陷入「测试测试测试…」循环
        repetition_penalty=1.15,
        no_repeat_ngram_size=0,
    )

    def _run(kw):
        segments, info = model.transcribe(audio, **kw)
        seg_list, parts = [], []
        for s in segments:
            txt = (s.text or "").strip()
            if not txt:
                continue
            seg_list.append({"start": round(s.start, 1), "end": round(s.end, 1),
                             "speaker": None, "text": txt})
            parts.append(txt)
            if on_progress and len(seg_list) % 12 == 0:
                on_progress("asr", "本地转写中… 已 %d 段 / %.1fs" % (len(seg_list), s.end))
        text = _trim_repetition("".join(parts).strip())
        return text, seg_list, info

    # 首选：VAD 过滤（快，长会议省时间）
    text, seg_list, info = _run(dict(base_kw, vad_filter=True,
                                     vad_parameters={"min_silence_duration_ms": 500}))
    # 检出幻觉 → 自动重试（关 VAD + 放宽静音判定），长音频更稳
    if _looks_hallucinated(text):
        if on_progress:
            on_progress("asr", "检测到异常输出，正在重新识别…")
        try:
            text2, seg_list2, info2 = _run(dict(
                base_kw, vad_filter=False, no_speech_threshold=0.4))
            if text2.strip() and not _looks_hallucinated(text2):
                text, seg_list, info = text2, seg_list2, info2
            elif len(text2.strip()) > len(text.strip()):
                text, seg_list, info = text2, seg_list2, info2
        except Exception:
            pass
    # 仍然异常且完全没有内容 → 报错，别把幻觉当结果交出去
    if not text.strip():
        raise RuntimeError("本地转写未获得有效内容（可能是静音或幻觉输出）。"
                           "请确认录音有清晰人声，或改用云端 ASR。")
    if len(seg_list) > 400:
        seg_list = seg_list[:400]
    return {"text": text, "n_speakers": 0, "segments": seg_list,
            "duration": round(getattr(info, "duration", 0) or 0, 1),
            "engine": "本地 Whisper(%s)" % model_name}


# ---------------------------------------------------------------------------
# LLM 总结
# ---------------------------------------------------------------------------
SUMMARY_SYSTEM = (
    "你是资深会议秘书，擅长把冗长、口语化的会议记录整理成结构清晰、可直接交付的中文会议纪要。"
    "你只输出一个合法 JSON 对象，不输出任何解释或 Markdown 代码块标记。"
)

FORMAT_SPEC = """你的任务：把会议转写整理成一份**信息完整、结构自己决定**的中文会议纪要。

【铁律 · 忠实】
1. 只写会上真实出现的内容。人名、数字、日期、产品名、组织名一律照抄转写里的说法，绝不编造、绝不推算、绝不用"可能/大概"补空白。
2. 会上没有的会议就返回空数组，不要为了凑格式硬编。

【铁律 · 完整（这一条比"好看"重要得多）】
宁可多记也不要漏记。下面这些**最容易丢**，遇到就单独记下来：
· 背景与前提（为什么开这个会、之前发生了什么）
· 异议与分歧（谁反对、顾虑是什么、谁没表态）——不要一律写成"达成一致"
· 数据口径（这个数是怎么算的、统计范围、和谁比）
· 案例与细节（会上举的具体例子、渠道/门店/型号的细节）
· 临时约定与口径修正（中途改过的说法）
· 责任人与时间点（谁做、什么时候前做完）
· 经验教训与原因分析（复盘类会议尤其重要）
· 未决问题（下次要定、要问谁）

【结构：先分议题分区，再分块】
纪要是**一段连续的记录**，按会议实际展开的议题分区陈列，不是固定表格。
· parts：3-7 个议题分区，按会议讨论顺序排（先讲的在前）
  · 分区标题必须**自带结论**，写成「议题 + 判断」的形式，例如
    "进度盘点：未达 50% 目标"、"下沉专题：整合与控价"、"手机行业对标：方法与洞察"
  · 禁止写"讨论了XX""XX部分""其他议题"这种空标题
  · 分区内部再用 blocks 摆内容，块可以多也可以少，形态自选
· 待办、跟进、遗留问题放**最后一个分区**
· blocks（顶层）：放不属于任何分区的全局内容（如全场关键指标、全场结论），没有就留空数组
· tags：3-5 个开篇标签，格式 {"label":"范围","value":"…"}；常用的是 范围/期间/目标/考核/口径，
  只写会上明确说过的，没有就少写
· review：结尾综述，2-4 句，把整场会的判断收口（这场会到底定了什么、还剩什么）

【输出格式】只输出一个合法 JSON 对象：
{
  "title": "会议标题（12 字内，概括主题）",
  "meta_date": "会议日期 YYYY-MM-DD（内容里能推断才填）",
  "meeting_type": "会议类型（决策会/评审会/周会/复盘会/经营分析会…）",
  "topic": "一句话：这次会要解决什么问题",
  "summary": "3-5 句开篇总述，结论先行，把最重要的判断说清楚",
  "tags": [{"label":"范围","value":"…"},{"label":"期间","value":"…"}],
  "parts": [
    {"name": "分区标题（议题+结论式）", "note": "这一部分的一句话导语，可留空",
     "blocks": [ ...块... ]}
  ],
  "blocks": [ ...顶层块，没有就 [] ... ],
  "review": "结尾综述 2-4 句"
}

【块（blocks）的类型】共 19 种，用到哪种填哪种的字段：
1. metrics  关键指标卡
   {"type":"metrics","title":"…","items":[{"label":"首销目标","value":"5.4","unit":"万套","note":"口径说明"}]}
2. points  要点/结论清单
   {"type":"points","title":"…","items":["要点一",{"text":"要点二","tag":"负责人或部门"}]}
3. groups  分组明细（自定义小节，如 背景/共识/分歧/口径/案例）
   {"type":"groups","title":"…","items":[{"name":"小节名","items":["细节一","细节二"]}]}
4. text  段落说明
   {"type":"text","title":"…","body":"段落文字，可用换行分段"}
5. qa  问答交锋
   {"type":"qa","title":"…","items":[{"q":"谁问的什么问题","a":"怎么答的","asker":"提问人","answerer":"回答人"}]}
6. quotes  关键原话
   {"type":"quotes","title":"…","items":[{"text":"原话","speaker":"发言人","role":"身份/部门"}]}
7. compare  两方对照
   {"type":"compare","title":"…","left":{"name":"A","points":["…"]},"right":{"name":"B","points":["…"]}}
8. decision  拍板结论
   {"type":"decision","title":"…","items":[{"content":"结论","owner":"拍板人","condition":"前提/条件"}]}
9. todo  行动项
   {"type":"todo","title":"…","items":[{"task":"事项","owner":"责任人","deadline":"时间点","priority":"高/中/低"}]}
10. risk  风险与卡点
    {"type":"risk","title":"…","items":[{"text":"风险描述","level":"高/中/低","owner":"谁盯"}]}
11. timeline  时间线
    {"type":"timeline","title":"…","items":[{"date":"11/8","label":"事件","note":"补充"}]}
12. gantt  排期
    {"type":"gantt","title":"…","items":[{"task":"事项","owner":"责任人","deadline":"时间点","priority":"高/中/低"}]}
13. people  参会人与立场
    {"type":"people","title":"…","items":[{"name":"姓名","role":"部门/职位","stance":"支持/反对/待定/未表态"}]}
14. table  明细表
    {"type":"table","title":"…","headers":["列1","列2"],"rows":[["a","b"],["c","d"]]}
15. steps  步骤流程
    {"type":"steps","title":"…","items":["第一步","第二步"]}
16. agenda  议题与结论
    {"type":"agenda","title":"…","items":[{"topic":"议题","result":"该议题的结论","owner":"负责人"}]}
17. callout  强调提示
    {"type":"callout","title":"…","text":"一句必须被看到的话","tone":"warn 或 danger"}
18. stance  判断句（带类别前缀：提示/立场/决定/方案/风险）
    {"type":"stance","kind":"提示","text":"这句话的判断内容"}
19. chart  图表（用哪种由数据形态决定，同一分区内 type 互不重复）
    {"type":"chart","chart_type":"line|column|donut|sketch|map|sankey|dual|radar|flow|timeline|compare|logic|matrix|stats|chain|gauge","title":"…", ...}
    · line 数字随时间变化：{"series":[{"name":"实际","points":[{"label":"9月","value":12000}]}]}
    · column 几类各多少：{"items":[{"label":"京东","value":8200}]}
    · donut 占比：{"items":[{"label":"壁挂炉","value":6200}],"center":"库存"}
    · stats 横向对比：{"items":[{"label":"项","value":88,"max":100}]}
    · gauge 完成/剩余计数：{"items":[{"label":"已完成","value":4,"max":8}]}
    · sketch 痛点→原因→方案：{"caption":"…","nodes":[{"label":"客厅小","x":12,"y":30}],"edges":[["客厅小","新形态"]]}
    · map 区域分布：{"unit":"套","regions":[{"name":"华东","value":8200}]}
    · sankey 流向：{"nodes":[{"name":"工厂"}],"links":[{"source":"工厂","target":"京东","value":8200}]}
    · dual 数量+比率：{"left_label":"套数","right_label":"达成率%","bars":[{"label":"9月","value":12000}],"lines":[{"label":"9月","value":62}]}
    · radar 多维打分：{"axes":["安装","库存"],"series":[{"name":"本季","values":[80,60]}]}
    · flow 有先后步骤：{"steps":["…"]}   · chain 有依赖：{"steps":["…"]}
    ★★ 示意图专用格式（★ 「企业纪要」风格会把手写 SVG 画出来，★ 层次感更强）：
    · flow（决策链，★ 推荐）：{"steps":[{"text":"节点文字","state":"normal|question|ok|bad","note":"右侧旁注"}]}
      · question = 问句/待判断；ok = 已定案；bad = 否决/风险；normal = 普通节点
    · logic（目标拆解）：{"root":"总目标","branches":[{"node":"分支","children":["子项"]}]}
    · compare（两方对垒）：{"left":{"name":"方案A","points":["要点"]},"right":{"name":"方案B","points":["要点"]}}
    · matrix（口径矩阵）：{"cells":[{"row":"维度","col":"方案","value":"结论","state":"ok|bad|warn"}]}
    · stats（数值条形）：{"items":[{"label":"项","value":88,"text":"88%","state":"ok"}]}
    · compare 两种方案：{"left":{"name":"A","points":["…"]},"right":{"name":"B","points":["…"]}}
    · logic 目标拆解：{"root":"总目标","branches":[{"node":"分支","children":["子项"]}]}
    · matrix 排轻重缓急：{"quadrants":[{"q":"象限名","items":["事项"]}]}
    · timeline 排期节点：{"items":[{"date":"11/8","label":"事件"}]}

【硬性要求】
1. 分区数 3-7，块数 5-16：宁可少而精，也不要为凑数放空块。
2. 每个块都要有信息量：写具体结论/数字/责任人，禁止写"讨论了XX议题""大家一致认为"这种空话。
3. 数字必须来自转写原文；没有对应数据就换块类型，不要硬凑图表。
4. 图表全程最多 6 个，chart_type 不要重复；只有在转写里真有数字结构时才用图。
4.5 ★ 走「决策链 / 目标拆解 / 两方对垒 / 口径矩阵」这类**过程与对比**结构时，
    用上面「示意图专用格式」写（★ 会画成带箭头和状态色的图示，★ 比纯文字清楚得多）。
    · 判定/条件链 → flow（★ state 必填：question / ok / bad）
    · 目标拆解 → logic
    · 两套方案/两方立场 → compare
    · 多维度 × 多方案 → matrix（★ state 用 ok / bad 标出结论）
    · 只有真数字才用 stats / line / column / donut。
5. 会上如果有未解决的分歧，必须用 groups / people / risk 之一明确写出来。
6. 人名用转写里出现过的称呼（说话人标注优先），不要自己猜身份。
7. 关键判断用 stance 块写，并给准确的类别前缀（提示/立场/决定/方案/风险）。
"""

GAP_SPEC = """下面是会议转写全文，以及**已经整理出的纪要结构**（分区 + 块）。

请对照转写，找出**会上确实讲过、但还没记录**的重要信息，补进去。
最容易漏的是：背景与前提、异议与分歧、数据口径、具体案例、临时约定、
责任人与时间点、经验教训与原因分析、未决问题。

要求：
· 只输出 JSON：{"parts":[{"name":"…","blocks":[ ... ]}], "blocks":[ ... ]}，块类型与格式同上。
· 已有分区能装下的就放进那个分区；装不下的可以新开一个分区（标题同样要自带结论）。
· 只补"确实讲过但没记"的，绝不重复已有内容，绝不编造。
· 每条都要有具体信息（人名/数字/结论），不要写空话。
· 确实没有遗漏就返回 {"parts": [], "blocks": []}。"""


def _block_bits(b, limit=6):
    """一个块的标题 + 前几条内容摘要。"""
    items = b.get("items") or []
    bits = []
    for it in items[:limit]:
        if isinstance(it, str):
            s = it.strip()
        elif isinstance(it, dict):
            s = str(it.get("text") or it.get("task") or it.get("content")
                     or it.get("label") or it.get("q") or it.get("name")
                     or it.get("value") or "").strip()
        else:
            s = ""
        if s:
            bits.append(s[:40])
    title = str(b.get("title") or "").strip()
    return "%s%s" % (title, ("：" + "；".join(bits)) if bits else "")


def _gap_spec(data):
    """已有结构（分区 + 块）的摘要，作为第二遍补漏的对照清单。"""
    out = []
    for i, p in enumerate(data.get("parts") or [], 1):
        out.append("PART %02d %s" % (i, p.get("name") or ""))
        for b in p.get("blocks") or []:
            out.append("  · [%s] %s" % (b.get("type"), _block_bits(b)))
    for b in data.get("blocks") or []:
        out.append("· [顶层 %s] %s" % (b.get("type"), _block_bits(b)))
    return "\n".join(out)



def _chat_completion(endpoint, api_key, model, messages, temperature=0.35,
                     max_tokens=8000, disable_thinking=True, timeout=None):
    """调一次大模型。

    ★ 迁入工作台后：**统一走 hub.ai（工作台 /api/ai/chat）**，
      密钥由工作台注入，模块里没有明文 key。

    保留 endpoint/api_key 参数是为了兼容旧调用点 —— 云端直连路径已停用，
    endpoint/api_key 一律被忽略。降级链：工作台 → 本机 LM Studio。
    """
    try:
        content = hub_ai.hub_chat(messages, temperature=temperature,
                                  max_tokens=max_tokens, model=(model or None))
    except hub_ai.HubAIError as e:
        raise RuntimeError(str(e)) from e
    return {"choices": [{"message": {"content": content},
                         "finish_reason": "stop"}]}


def _quota_message(status, raw):
    try:
        msg = (json.loads(raw).get("error") or {}).get("message") or ""
    except Exception:
        msg = ""
    return ("云端额度已用尽（HTTP %d）：%s\n"
            "系统会自动轮换备用 Key；若全部耗尽则降级本地模型。"
            "若本地也不可用：请给 MiniMax 充值，或启动本地 vLLM/LM Studio。"
            % (status, (msg or "rate_limit")[:160]))


def try_parse_structured(raw):
    raw = (raw or "").strip()
    if not raw:
        return None
    if "<think>" in raw:
        raw = re.sub(r"<think>.*?</think>", " ", raw, flags=re.DOTALL).strip()
        if not raw:
            return None
    m = re.search(r"\{.*\}", raw, re.DOTALL)
    cand = m.group(0) if m else raw
    for attempt in (cand, re.sub(r",\s*([}\]])", r"\1", cand)):
        try:
            obj = json.loads(attempt)
            if isinstance(obj, dict):
                return render.normalize(obj)
        except Exception:
            continue
    return None


def _resolve_llm():
    """根据配置返回 (endpoint, key, model)。

    ★ 迁入工作台后：LLM 一律走工作台统一模型层（hub.ai → /api/ai/chat），
      **模块不读密钥**。这里的 endpoint/key 只是兼容旧调用点的占位。

    ★ 模型名的处理：
      - 配置里留空 = 交给工作台按 route/priority 自己挑（推荐）
      - 配置里写了名字，但工作台里已经没有这个模型（比如写死过 MiniMax-M2.7，
        而工作台早换成 MiniMax-M3）→ **忽略它**，交回工作台路由，
        免得把一个过期型号名塞进请求、被路由到备用引擎甚至直接失败。
    """
    provider = config.get("llm_provider")
    if provider == "local":
        url = config.get("local_llm_url")
        model = config.get("llm_local_model")
        if not model:
            ids = list_local_models()
            model = ids[0] if ids else ""
        if not model:
            raise RuntimeError("本地 LLM 未选择模型：请到工作台「设置 → AI 引擎」里选一个，"
                               "或先启动 LM Studio。")
        return url, "", model
    # 默认 hub：模型交给工作台挑（route / priority 链）
    model = (config.get("llm_cloud_model") or "").strip()
    if model and not hub_ai.model_known(model):
        sys.stderr.write(
            "[recorder] 配置里的云端模型 %r 已不在工作台模型列表里，"
            "本次改由工作台自动路由\n" % model)
        model = ""
    return CHAT_ENDPOINT, "", model


def _is_hub_route():
    """除了显式选「本地模型」，其余一律走工作台统一模型层。"""
    return (config.get("llm_provider") or "hub") != "local"


def summarize(transcript_text, meta, on_progress=None):
    endpoint, key, model = _resolve_llm()
    if _is_hub_route():
        # ★ 工作台统一模型层：路由、密钥轮换、降级都由工作台内部负责
        return _summarize_once(endpoint, key, model, transcript_text, meta,
                               on_progress)
    return _summarize_once(config.get("local_llm_url"), "", model,
                           transcript_text, meta, on_progress,
                           timeout=LOCAL_LLM_TIMEOUT)


class QuotaError(RuntimeError):
    """云端额度/配额用尽，不允许静默降级。"""
    pass


# --- 死 Key 冷却：额度用尽的 Key 短期内不再重试，避免每次都白跑一趟 ---
KEY_COOLDOWN_SEC = 900          # 冷却 15 分钟
_KEY_DEAD = {}                   # key -> 到期时间戳


def _mark_key_dead(key, reason=""):
    if key:
        _KEY_DEAD[key] = time.time() + KEY_COOLDOWN_SEC


def _available_keys():
    """返回未处于冷却期的 Key（冷却期过了自动复活）。"""
    now = time.time()
    alive = []
    for k in config.minimax_keys():
        exp = _KEY_DEAD.get(k)
        if exp and exp > now:
            continue
        if exp:
            _KEY_DEAD.pop(k, None)
        alive.append(k)
    return alive


def _is_transient(exc):
    """判断异常是否值得换 Key 重试（网络类瞬时故障）。"""
    s = str(exc).lower()
    return ("timeout" in s or "timed out" in s or "urlopen" in s
            or "connection" in s or "reset" in s or "unreachable" in s
            or "http 5" in s or "http 502" in s or "http 503" in s
            or "http 504" in s)


def _is_quota_error(status, raw):
    if status in (429, 402, 403):
        return True
    txt = (raw or "")
    return ("rate_limit" in txt or "Token Plan" in txt or "用量上限" in txt
            or "quota" in txt.lower() or "insufficient" in txt.lower())


def _local_llm_alive():
    base = config.get("local_llm_url").rsplit("/chat/completions", 1)[0].rstrip("/")
    status, body = http_get_json(base + "/models", timeout=4)
    return status == 200 and '"id"' in (body or "")


def _probe_cloud_llm():
    """云端 LLM 可用性 —— ★ 走工作台统一模型层，模块不再自己拿 Key 打 MiniMax。

    以前这里直接给 api.minimax.cn 发一次 1 token 的请求、还要在模块侧轮换 Key；
    现在模型和密钥都由工作台负责，这里只问工作台「你那边有哪些引擎是活的」。
    """
    try:
        rt = hub_ai.get_runtime(force=True, timeout=5.0)
    except Exception as e:
        return {"available": False, "source": "hub",
                "reason": "读工作台运行时配置失败：%s" % str(e)[:120]}
    if not rt:
        return {"available": False, "source": "hub",
                "reason": "工作台未响应（GET /api/ai/runtime）"}
    engines = rt.get("engines") or []
    avail = [e for e in engines if e.get("available")]
    model = hub_ai.model_from_runtime(rt)
    if avail:
        return {"available": True, "source": "hub", "source_label": "工作台模型",
                "model": model, "route": rt.get("route"),
                "engines": [{"id": e.get("id"), "model": e.get("model")} for e in avail]}
    return {"available": False, "source": "hub", "source_label": "工作台模型",
            "model": model, "route": rt.get("route"),
            "reason": "工作台里没有可用的 AI 引擎（去「设置 → AI 引擎」配置或启动一个）"}


def probe_health():
    """一次性探明各通道真实可用性，前端据此显示"实际会用哪个引擎"。"""
    cloud = _probe_cloud_llm()
    local_llm = _local_llm_alive()
    whispers = [m.get("name") for m in installed_local_models()]
    keys = config.minimax_keys()
    return {
        "cloud_llm": cloud,
        "local_llm": local_llm,
        "local_llm_model": config.get("llm_local_model") or "",
        "whisper_installed": whispers,
        "n_cloud_keys": len(keys),
        "key_pool": [_mask_key(k) for k in keys],
        "will_use_llm": _effective_llm_label(cloud, local_llm),
        "will_use_asr": _effective_asr_label(cloud, whispers),
    }


# 健康接口里那两段「顺带统计」（本地模型扫描 / 会议数）也做 10 秒缓存：
# 它们要走文件系统与 SQLite，偶发慢一下同样会把工作台的 2 秒探活拖超时。
_STATUS_CACHE = {"at": 0.0, "asr": [], "sessions": 0}
_STATUS_CACHE_TTL = 10.0


def module_status():
    """**工作台统一状态接口**（GET /api/status）。

    工作台用它判断模块是否 running，也让前端一眼看到
    「工作台模型通不通 / 本地语音模型装了哪些 / 库里有多少场会」。

    ★★ 必须**绝对快、绝不阻塞**：工作台的启停逻辑会同步探测这个接口，
      只给 2 秒。2026-11-27 的「启动失败」根因就是这里同步打回工作台
      ``/api/ai/runtime``，和工作台的启停探测互相等成死结。
      现在 AI 状态读的是后台线程刷新的内存快照（0 网络 I/O），
      本地模型列表与会议数也带 10 秒缓存 → 稳定 1~2 毫秒返回。
    """
    out = {
        "ok": True,
        "status": "running",
        "app": "meeting",
        "name": "会议录音",
        "version": "v2.1",
        "port": PORT,
        "host": HOST,
        "pid": os.getpid(),
        "started_at": SERVICE_STARTED,
        "uptime_sec": round(time.time() - SERVICE_STARTED, 1),
        "paths": {
            "module": str(mpaths.MODULE_DIR),
            "work": str(mpaths.WORK_DIR),
            "output": config.get("output_dir") or "",
            "models": str(mpaths.MODELS_DIR),
            "db": str(mpaths.DB_FILE),
        },
    }
    # 工作台统一模型层（★ 纯内存快照，后台线程刷新；这里绝不再请求工作台）
    try:
        out["ai"] = hub_ai.hub_health()
    except Exception as e:
        out["ai"] = {"ok": False, "source": "none", "message": str(e)[:200]}
    # 本地语音模型 + 会议数：10 秒缓存（文件扫描与 SQLite 不放在探活路径上裸跑）
    global _STATUS_CACHE
    now = time.time()
    if now - _STATUS_CACHE["at"] > _STATUS_CACHE_TTL:
        asr_models = []
        try:
            asr_models = installed_local_models()
        except Exception:
            asr_models = []
        sessions = 0
        try:
            sessions = len(store.list_sessions())
        except Exception:
            sessions = 0
        _STATUS_CACHE = {"at": now, "asr": asr_models, "sessions": sessions}
    out["asr_models"] = _STATUS_CACHE["asr"]
    out["sessions"] = _STATUS_CACHE["sessions"]
    return out


def _mask_key(k):
    return config.mask_key(k)


def _cloud_model_label():
    """当前云端模型名 —— ★ 从工作台动态取，绝不硬编码。

    取值顺序：工作台运行时快照里的模型 → 配置里手填的模型 → 中性兜底文案。
    （以前这里写死 "MiniMax-M2.7"，工作台早就换成 MiniMax-M3 了，
      于是自检接口报了个过期模型名，还会把这个过期名当 model 发给工作台。）
    """
    return (hub_ai.current_model()
            or (config.get("llm_cloud_model") or "").strip()
            or "工作台默认模型")


def _effective_llm_label(cloud, local_llm):
    want = config.get("llm_provider")
    if want == "local":
        model = config.get("llm_local_model") or "本地模型"
        if local_llm:
            return {"label": "本地 · %s" % model, "ok": True, "degraded": False,
                    "model": model, "provider": "local"}
        return {"label": "本地模型（未启动，会失败）", "ok": False, "degraded": False,
                "model": model, "provider": "local"}
    model = _cloud_model_label()
    if cloud.get("available"):
        return {"label": "%s · %s" % (cloud.get("source_label") or "工作台模型", model),
                "ok": True, "degraded": False, "model": model, "provider": "hub"}
    # 工作台统一模型层不可用时，会降级本机 LM Studio（慢但免费），纪要里会显式标注。
    if local_llm:
        return {"label": "工作台模型不可用 → 自动降级本地 %s（慢，会标注）"
                          % (config.get("llm_local_model") or "本地模型"),
                "ok": True, "degraded": True, "model": model, "provider": "hub",
                "reason": cloud.get("reason", "工作台模型不可用"),
                "local_ready": True,
                "local_model": config.get("llm_local_model") or ""}
    return {"label": "工作台模型不可用，且本地模型未启动 → 会失败",
            "ok": False, "degraded": False, "will_fail": True, "model": model,
            "provider": "hub",
            "reason": cloud.get("reason", "工作台模型不可用"),
            "local_ready": False,
            "local_model": config.get("llm_local_model") or ""}


def _effective_asr_label(cloud, whispers):
    if config.get("asr_provider") == "local":
        return {"label": "本地 Whisper(%s)" % (config.get("asr_local_model") or "medium"),
                "ok": bool(whispers), "degraded": False}
    if cloud.get("available"):
        return {"label": "云端 MiniMax ASR（带说话人分离）", "ok": True, "degraded": False}
    if whispers:
        return {"label": "本地 Whisper(%s)（云端不可用，会自动降级，无说话人分离）"
                          % (config.get("asr_local_model") or "medium"),
                "ok": True, "degraded": True, "reason": cloud.get("reason", "")}
    return {"label": "无可用转写引擎", "ok": False, "degraded": False,
            "reason": cloud.get("reason", "")}


def _block_fingerprint(b):
    """块指纹：用于第二遍补漏时去重。"""
    t = b.get("type")
    title = str(b.get("title") or "").strip()
    items = b.get("items") or []
    txt = ""
    if items:
        first = items[0]
        if isinstance(first, str):
            txt = first.strip()
        elif isinstance(first, dict):
            txt = str(first.get("text") or first.get("task") or first.get("content")
                      or first.get("label") or first.get("q") or first.get("name")
                      or "").strip()
    return "%s|%s|%s" % (t, title, txt[:30])


def _merge_blocks(base_blocks, extra_blocks):
    """合并第二遍补出来的块（去重 + 去掉空块）。"""
    out = [b for b in (base_blocks or []) if b]
    seen = set(_block_fingerprint(b) for b in out)
    for b in extra_blocks or []:
        if not b:
            continue
        fp = _block_fingerprint(b)
        if fp in seen:
            continue
        seen.add(fp)
        out.append(b)
    return out


def _merge_parts(base_parts, extra_parts):
    """把补漏出来的分区并入已有分区：标题接近就并进去，否则新开一个分区。"""
    out = [dict(p, blocks=list(p.get("blocks") or [])) for p in (base_parts or [])]
    for ep in extra_parts or []:
        bl = ep.get("blocks") or []
        if not bl:
            continue
        name = str(ep.get("name") or "").strip()
        target = None
        for p in out:
            pn = str(p.get("name") or "").strip()
            if not name or not pn:
                continue
            if pn == name or name in pn or pn in name:
                target = p
                break
        if target is None and name:
            keys = set(re.split(r"[\s：:，,、/]+", name))
            for p in out:
                pn = str(p.get("name") or "").strip()
                k2 = set(re.split(r"[\s：:，,、/]+", pn))
                if keys and k2 and len(keys & k2) >= max(1, min(len(keys), len(k2)) - 1):
                    target = p
                    break
        if target is None:
            out.append({"name": name, "note": "", "blocks": list(bl)})
        else:
            target["blocks"] = _merge_blocks(target.get("blocks"), bl)
    return out


def _deep_extract(endpoint, key, model, transcript_text, data, on_progress=None,
                  timeout=None):
    """第二遍：对照转写复核，补上第一遍漏掉的信息。

    第一遍最容易丢的是背景、异议、数据口径、案例、责任人与时间点、经验教训、
    未决问题 —— 这一遍专门去捞它们。失败不影响主流程。
    """
    existing = data.get("blocks") or []
    if not existing:
        return []
    if on_progress:
        on_progress("llm", "正在复核遗漏内容…")
    user_msg = ("=== 转写开始 ===\n" + transcript_text[:22000]
                + "\n=== 转写结束 ===\n\n"
                + "=== 已整理出的结构清单 ===\n" + _gap_spec(data)
                + "\n\n" + GAP_SPEC)
    msgs = [{"role": "system", "content": SUMMARY_SYSTEM},
            {"role": "user", "content": user_msg}]
    try:
        d = _chat_completion(endpoint, key, model, msgs, temperature=0.25,
                             max_tokens=6000, timeout=timeout)
    except Exception:
        return []
    content = ((d.get("choices") or [{}])[0].get("message") or {}).get("content", "") or ""
    obj = None
    try:
        obj = json.loads(content.strip())
    except Exception:
        m = re.search(r"\{.*\}", content, re.S)
        if m:
            try:
                obj = json.loads(re.sub(r",\s*([}\]])", r"\1", m.group(0)))
            except Exception:
                obj = None
    if not isinstance(obj, dict):
        return {"parts": [], "blocks": []}
    return {"parts": blocks_mod.normalize_parts(obj.get("parts")),
            "blocks": blocks_mod.normalize_blocks(obj.get("blocks"))}


def _summarize_once(endpoint, key, model, transcript_text, meta, on_progress=None,
                    timeout=None):
    # 会议类型模板：手动指定优先，否则从内容自动判断
    mt_raw = (meta or "")
    mt = config.get("meeting_type") or "auto"
    if mt == "auto":
        mt = templates.detect(transcript_text, mt_raw)
    tpl = templates.get(mt)
    if on_progress:
        # 模型名留空 = 交给工作台路由，这时显示工作台当前模型（而不是空字符串）
        _label_model = model or (_cloud_model_label() if _is_hub_route() else "")
        on_progress("llm", "生成纪要中（%s · %s）…" % (_label_model, tpl["label"]))
    # 词典 + 模板说明 → 注入 system prompt
    sys_msg = SUMMARY_SYSTEM
    if config.get("dictionary_enabled"):
        sys_msg += "\n\n" + dictionary.llm_hint(config.get("custom_dictionary", ""),
                                                 tpl["label"],
                                                 extra=config.get("dictionary_extra") or {})
    sys_msg += "\n\n" + templates.llm_section(mt, transcript_text)
    user_msg = ("以下是会议转写文本（含口语和错别字），请整理成纪要：\n"
                + (meta or "")
                + "\n\n=== 转写开始 ===\n" + transcript_text[:26000]
                + "\n=== 转写结束 ===\n\n" + FORMAT_SPEC)
    msgs = [{"role": "system", "content": sys_msg},
            {"role": "user", "content": user_msg}]
    data = _chat_completion(endpoint, key, model, msgs, timeout=timeout)
    choice = (data.get("choices") or [{}])[0]
    content = (choice.get("message") or {}).get("content", "") or ""
    obj = try_parse_structured(content)
    if not obj:
        if on_progress:
            on_progress("llm", "首次输出不完整，重试中…")
        retry = user_msg + ("\n\n【重要】上一次输出不完整（finish_reason=%s）。"
                            "这次只输出一个完整合法 JSON 对象，不要任何前后缀。"
                            % (choice.get("finish_reason") or "?"))
        data2 = _chat_completion(endpoint, key, model,
                                 [msgs[0], {"role": "user", "content": retry}],
                                 temperature=0.2, max_tokens=12000, timeout=timeout)
        content2 = ((data2.get("choices") or [{}])[0].get("message") or {}).get("content", "") or ""
        obj = try_parse_structured(content2)
    if not obj:
        raise RuntimeError("模型未返回合法 JSON，请重试或在设置里换模型。")

    # ── 第二遍：对照转写补漏（背景 / 异议 / 口径 / 案例 / 责任 / 未决）──
    if config.get("deep_extract", True) and (obj.get("blocks") or obj.get("parts")):
        extra = _deep_extract(endpoint, key, model, transcript_text, obj,
                              on_progress=on_progress, timeout=timeout)
        if extra and (extra.get("parts") or extra.get("blocks")):
            if extra.get("parts"):
                obj["parts"] = _merge_parts(obj.get("parts"), extra["parts"])
            if extra.get("blocks"):
                obj["blocks"] = _merge_blocks(obj.get("blocks"), extra["blocks"])
            obj = render.normalize(obj)
    return obj


# ---------------------------------------------------------------------------
# 模型列表
# ---------------------------------------------------------------------------
def list_local_models():
    base = config.get("local_llm_url").rsplit("/chat/completions", 1)[0].rstrip("/")
    try:
        status, body = http_get_json(base + "/models", timeout=6)
        if status == 200:
            data = json.loads(body)
            return sorted(m.get("id") for m in (data.get("data") or []) if m.get("id"))
    except Exception:
        pass
    return []


def list_cloud_models():
    """云端可选模型列表 —— ★ 真源是工作台的统一模型层，不再自己问 MiniMax。

    以前这里直接打 api.minimax.cn/models（要 Key、可能慢/失败），
    失败时还硬编码返回 "MiniMax-M2.7" —— 工作台早就用 M3 了，
    于是一个过期型号名会被写进配置、又被塞进 /api/ai/chat 的请求里。
    现在只读工作台的模型快照（纯内存），拿不到就返回空表让前端手填。
    """
    out = hub_ai.hub_model_list()
    if out:
        return out
    try:
        rt = hub_ai.get_runtime(timeout=4.0)
        ids = hub_ai.models_from_runtime(rt)
        if ids:
            return ids
    except Exception:
        pass
    cur = hub_ai.current_model()
    return [cur] if cur else []


# ---------------------------------------------------------------------------
# 导出：Markdown / HTML 长图 / ima 知识库
# ---------------------------------------------------------------------------
def custom_terms_merge(cur_raw, new_words):
    """把新词并进自定义词表（去重保序）。"""
    out = list(dictionary.custom_terms(cur_raw))
    for w in new_words or []:
        w = str(w).strip()
        if w and w not in out:
            out.append(w)
    return ",".join(out)


def _safe_name(s):
    s = re.sub(r'[\\/:*?"<>|]+', "-", str(s or "")).strip()
    return re.sub(r"\s+", " ", s)[:80] or "会议纪要"


def doc_basename(data, meta_date=""):
    """命名 = 日期 + 会议信息。"""
    date = (data.get("meta_date") or meta_date or time.strftime("%Y-%m-%d"))
    date = re.sub(r"[^\d\-]", "", date)[:10] or time.strftime("%Y-%m-%d")
    return "%s %s" % (date, _safe_name(data.get("title") or "会议纪要"))


def _meta_dir():
    """内部元数据目录（换风格用的结构化数据），与用户可见产物分开。"""
    d = os.path.join(config.ensure_output_dir(), "_meta")
    os.makedirs(d, exist_ok=True)
    return d


def save_outputs(data, html, md, base):
    """把 HTML/MD 落到输出目录，返回路径。同时存结构化 JSON（供换风格重渲染）。

    ★ 同时同步写入工作台统一数据库（data/hub.db 的 meeting_* 表），
      模块的真源仍是 _meta/*.data.json，工作台那份是可查询的镜像。
    """
    outdir = config.ensure_output_dir()
    hp = os.path.join(outdir, base + ".html")
    mp = os.path.join(outdir, base + ".md")
    with open(hp, "w", encoding="utf-8") as f:
        f.write(html)
    with open(mp, "w", encoding="utf-8") as f:
        f.write(md)
    # 结构化数据 + 转写文本 → 换风格时不必重跑 LLM（放 _meta/，不污染用户目录）
    payload = {}
    try:
        payload = {k: v for k, v in data.items() if not k.startswith("_transcript")}
        payload["_meta_extra"] = data.get("_meta_extra", "")
        payload["_style"] = data.get("_style", "")
        payload["_variant"] = data.get("_variant", 0)
        tp = os.path.join(outdir, base + ".txt")
        if os.path.exists(tp):
            with open(tp, "r", encoding="utf-8") as f:
                payload["_transcript_text"] = f.read()
        with open(os.path.join(_meta_dir(), base + ".data.json"), "w", encoding="utf-8") as f:
            json.dump(payload, f, ensure_ascii=False, indent=1)
    except Exception:
        pass
    # ── 同步到工作台统一数据库 ──
    try:
        store.save_session(base, payload or data, html_path=hp, md_path=mp,
                           txt_path=os.path.join(outdir, base + ".txt"))
    except Exception as e:
        sys.stderr.write("[recorder] 写工作台库失败：%s\n" % str(e)[:200])
    return hp, mp


def _load_payload(base):
    """读回已存的结构化数据（换版式/重生成都不用重跑 ASR）。"""
    outdir = config.ensure_output_dir()
    jp = os.path.join(_meta_dir(), base + ".data.json")
    if not os.path.exists(jp):
        # 兼容旧的存放位置
        old = os.path.join(outdir, base + ".data.json")
        if not os.path.exists(old):
            return None
        jp = old
    try:
        with open(jp, "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return None


def _update_payload(base, **fields):
    """改结构化数据里的若干字段并回写（不重渲染）。"""
    payload = _load_payload(base)
    if not payload:
        return False
    payload.update(fields)
    try:
        with open(os.path.join(_meta_dir(), base + ".data.json"), "w",
                  encoding="utf-8") as f:
            json.dump(payload, f, ensure_ascii=False, indent=1)
        return True
    except Exception:
        return False


def _pick_variant(v=None):
    """排布微扰种子：None/'auto' → 随机；数字 → 固定。"""
    if v is None or v == "" or v == "auto":
        return random.randint(0, 5)
    try:
        return int(v)
    except Exception:
        return random.randint(0, 5)


def rerender_with_style(base, style, variant=None):
    """用已存的结构化数据换风格重渲染（不重跑 LLM/ASR）。"""
    outdir = config.ensure_output_dir()
    payload = _load_payload(base)
    if not payload:
        return None
    style = styles.get_style(style)
    txt = payload.get("_transcript_text", "")
    meta_extra = payload.get("_meta_extra", "")
    v = _pick_variant(variant)
    payload["_style"] = style
    payload["_variant"] = v
    html = render.render_minutes(payload, txt, meta_extra, doc_name=base,
                                 style=style, variant=v)
    hp = os.path.join(outdir, base + ".html")
    with open(hp, "w", encoding="utf-8") as f:
        f.write(html)
    try:
        with open(os.path.join(_meta_dir(), base + ".data.json"), "w",
                  encoding="utf-8") as f:
            json.dump(payload, f, ensure_ascii=False, indent=1)
    except Exception:
        pass
    return {"ok": True, "html": html, "base": base, "style": style,
            "style_label": styles.style_label(style), "html_path": hp,
            "edited": bool(payload.get("_edited")),
            "variant": v}


# ---------------------------------------------------------------------------
# HTML 编辑保存：落盘 + 自动同步 ima
# ---------------------------------------------------------------------------
def _strip_tags(x):
    """去掉标签，保留文本实体。"""
    x = re.sub(r"<[^>]+>", "", x)
    return (x.replace("&nbsp;", " ").replace("&amp;", "&").replace("&lt;", "<")
            .replace("&gt;", ">").replace("&quot;", '"').replace("&#39;", "'")
            .replace("&mdash;", "—").replace("&hellip;", "…"))


def _strip_divs(s, cls, repl):
    """把 class 含 cls 的 div 块整体替换掉（严格配对 div，不靠正则猜）。

    repl(块HTML) → 替换文本。用于把图表整块摘成一行标题。
    """
    out = []
    i = 0
    pat = re.compile(r'<div class="[^"]*\b%s\b[^"]*"[^>]*>' % re.escape(cls), re.I)
    while True:
        m = pat.search(s, i)
        if not m:
            out.append(s[i:])
            break
        out.append(s[i:m.start()])
        # 从开标签起做 div 深度计数，找到配对的 </div>
        depth = 0
        j = m.start()
        tok = re.compile(r"<div\b[^>]*>|</div>", re.I)
        while True:
            t = tok.search(s, j)
            if not t:
                j = len(s)
                break
            depth += 1 if not t.group(0).startswith("</") else -1
            j = t.end()
            if depth == 0:
                break
        out.append(repl(s[m.start():j]))
        i = j
    return "".join(out)


# 提取时整体丢弃的非内容元素（工具栏、装饰、脚本）
_HTML_DROP = ("script", "style", "svg", "noscript", "template")


def html_to_markdown(html):
    """把编辑后的 HTML 抽成 Markdown —— 用于把用户微调过的内容同步到 ima。

    按语义结构处理：先剥掉工具栏等非内容元素，再按标题/段落/列表逐块转，
    最后合并多余空行。比"正则全局替换"干净得多。
    """
    s = html or ""
    # ⓪ 去掉 head 里的 title/meta（会与正文标题重复）
    s = re.sub(r"<title\b.*?</title>", " ", s, flags=re.S | re.I)
    s = re.sub(r"<meta\b[^>]*>", " ", s, flags=re.I)
    # ① 去掉非内容元素
    for tag in _HTML_DROP:
        s = re.sub(r"<%s\b.*?</%s>" % (tag, tag), " ", s, flags=re.S | re.I)
    s = re.sub(r"<!--.*?-->", " ", s, flags=re.S)
    # ② 去掉悬浮工具栏（.tb）、页脚
    s = _strip_divs(s, "tb", lambda blk: " ")
    s = re.sub(r'<footer[^>]*>.*?</footer>', " ", s, flags=re.S | re.I)
    # 去掉装饰性小标签（kicker / metabar 里的英文眉题与元信息）
    s = re.sub(r'<div class="kicker"[^>]*>.*?</div>', " ", s, flags=re.S | re.I)
    s = re.sub(r'<div class="metabar"[^>]*>.*?</div>', " ", s, flags=re.S | re.I)
    # ②b 图表只保留标题：把 .chart 块整体换成它的标题文本
    #     （内部图形拆出来是碎片噪音，ima 给 AI 读不需要）
    def chart_repl(blk):
        t = re.search(r'<div class="ct"[^>]*>(.*?)</div>', blk, re.S | re.I)
        if not t:
            return " "
        title = _strip_tags(t.group(1)).strip()
        return "\n**%s**\n" % title if title else " "
    # .chart 内含 .ct 与 .cb 两层，先整体摘出（<div> 严格配对）
    s = _strip_divs(s, "chart", chart_repl)
    # 兜底：清掉残留的 .cb 内容
    s = re.sub(r'<div class="cb"[^>]*>.*?</div>', " ", s, flags=re.S | re.I)
    # ②c 甘特图整块 → 每行「任务（责任人）· 优先级 · 截止」
    def gantt_repl(blk):
        rows = []
        for row in re.findall(r'<div class="grow"[^>]*>(.*?)</div>\s*(?=<div class="grow"|</div>)',
                              blk, re.S):
            task = re.search(r'<div class="gt"[^>]*>(.*?)</div>', row, re.S)
            owner = re.search(r'<span class="gown"[^>]*>(.*?)</span>', row, re.S)
            due = re.search(r'<div class="gdue"[^>]*>(.*?)</div>', row, re.S)
            t = _strip_tags(task.group(1)).strip() if task else ""
            t = re.sub(r"\s*\d+$", "", t).strip()
            o = _strip_tags(owner.group(1)).strip() if owner else ""
            d = _strip_tags(due.group(1)).strip() if due else ""
            if not t:
                continue
            bits = [t]
            if o:
                bits.append("（%s）" % o)
            if d:
                bits.append("· %s" % d)
            rows.append("- " + " ".join(bits))
        return "\n" + "\n".join(rows) + "\n" if rows else " "
    s = _strip_divs(s, "gantt", gantt_repl)
    # ③ 章节标题：<h2 class="sec"><span class="no">3</span>重点信息<span class="cnt">5 条</span></h2>
    def h2_fix(m):
        inner = m.group(1)
        inner = re.sub(r'<span class="no"[^>]*>.*?</span>', "", inner, flags=re.S)
        inner = re.sub(r'<span class="cnt"[^>]*>(.*?)</span>', r"（\1）", inner, flags=re.S)
        t = _strip_tags(inner).strip()
        return "\n## %s\n\n" % t if t else "\n"
    s = re.sub(r"<h2[^>]*>(.*?)</h2>", h2_fix, s, flags=re.S | re.I)
    # ④ 其他标题
    for lvl, tag in ((1, "h1"), (3, "h3"), (4, "h4")):
        def mk(tg):
            def f(m):
                inner = m.group(1)
                # 去掉计数徽标 <em>3</em>
                inner = re.sub(r'<em[^>]*>.*?</em>', "", inner, flags=re.S)
                t = _strip_tags(inner).strip()
                return "\n%s %s\n\n" % ("#" * lvl, t) if t else "\n"
            return f
        s = re.sub(r"<%s[^>]*>(.*?)</%s>" % (tag, tag), mk(tag), s, flags=re.S | re.I)
    # ⑤ 图表卡标题（.chart .ct）
    s = re.sub(r'<div class="ct"[^>]*>(.*?)</div>',
               lambda m: "\n**%s**\n" % _strip_tags(m.group(1)).strip(), s, flags=re.S)
    # ⑥ 列表
    s = re.sub(r"<li[^>]*>(.*?)</li>",
               lambda m: "- %s\n" % _strip_tags(m.group(1)).strip(), s, flags=re.S | re.I)
    # ⑦ 表格单元格
    s = re.sub(r"</t[dh]>", " | ", s, flags=re.I)
    s = re.sub(r"</tr>", "\n", s, flags=re.I)
    # ⑧ 段落/块级结束
    s = re.sub(r"</(p|div|section|tr|details|summary)>", "\n", s, flags=re.I)
    s = re.sub(r"<br\s*/?>", "\n", s, flags=re.I)
    # ⑨ 剩余标签
    s = re.sub(r"<[^>]+>", " ", s, flags=re.S)
    # ⑩ 实体
    s = (s.replace("&nbsp;", " ").replace("&amp;", "&").replace("&lt;", "<")
          .replace("&gt;", ">").replace("&quot;", '"').replace("&#39;", "'")
          .replace("&mdash;", "—").replace("&hellip;", "…"))
    # ⑪ 清理
    s = re.sub(r"[ \t]*\|[ \t]*(\|[ \t]*)+", " | ", s)
    s = re.sub(r"[ \t]+\n", "\n", s)
    s = re.sub(r"\n[ \t]*\|[ \t]*\n", "\n", s)
    s = re.sub(r"\n{3,}", "\n\n", s)
    s = "\n".join(l.rstrip() for l in s.split("\n"))
    s = re.sub(r"\n{3,}", "\n\n", s).strip()
    # 首行若是标题，正文另起一段
    return s


def save_edited_html(base, html):
    """保存用户微调后的 HTML，并自动同步到 ima（失败不影响保存）。"""
    outdir = config.ensure_output_dir()
    hp = os.path.join(outdir, base + ".html")
    with open(hp, "w", encoding="utf-8") as f:
        f.write(html)

    # 从编辑后的 HTML 反推 Markdown，保证同步到 ima 的是用户改过的内容
    md = html_to_markdown(html)
    mp = os.path.join(outdir, base + ".md")
    if md.strip():
        with open(mp, "w", encoding="utf-8") as f:
            f.write(md)

    # 标记「这份被手动改过」—— 之后重排/重提炼会覆盖，先记下来给前端提示
    payload = _load_payload(base)
    if payload is not None:
        payload["_edited"] = True
        payload["_edited_at"] = int(time.time())
        try:
            with open(os.path.join(_meta_dir(), base + ".data.json"), "w",
                      encoding="utf-8") as f:
                json.dump(payload, f, ensure_ascii=False, indent=1)
        except Exception:
            pass

    pushed = False
    sync_err = ""
    if config.get("ima_auto_push") and ima_client.available() and md.strip():
        _set_ima_sync(base, "syncing", "")
        title = base
        m = re.search(r"<h1[^>]*>(.*?)</h1>", html, re.S | re.I)
        if m:
            t = re.sub(r"<[^>]+>", "", m.group(1)).strip()
            if t:
                title = t
        try:
            res = ima_client.upload_md(title, md, config.get("ima_kb_id"),
                                       local_path=mp if os.path.exists(mp) else None)
            _set_ima_sync(base, "done", "")
            pushed = True
            set_progress("ima", "已同步到 ima · %s" % (res.get("kb_name") or ""), 100)
        except Exception as e:
            sync_err = str(e)[:300]
            _set_ima_sync(base, "failed", sync_err)
    elif md.strip() and not ima_client.available():
        sync_err = "未配置 ima 凭证"

    return {"ok": True, "base": base, "saved": True,
            "html_path": hp, "md_path": mp,
            "ima_pushed": pushed, "ima_error": sync_err,
            "bytes": len(html)}


def _measure_page_height(chrome, fhtml):
    """用 --dump-dom 读出页面真实高度（px）。注入临时标记元素，不污染交付的 HTML。"""
    try:
        with open(fhtml, "r", encoding="utf-8") as f:
            html = f.read()
        probe = ('<script>addEventListener("load",function(){'
                 'var e=document.createElement("div");e.id="__page_h";'
                 'e.textContent="H="+document.documentElement.scrollHeight;'
                 'document.body.appendChild(e);});</script>')
        d = tempfile.mkdtemp(prefix="probe_")
        pp = os.path.join(d, "p.html")
        with open(pp, "w", encoding="utf-8") as f:
            f.write(_inject_style(html, probe))
        proc = subprocess.run(
            [chrome, "--headless", "--disable-gpu", "--virtual-time-budget=3000",
             "--dump-dom", "file://" + pp],
            stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, timeout=90)
        dom = proc.stdout.decode("utf-8", "replace")
        shutil.rmtree(d, ignore_errors=True)
        m = re.search(r'id="__page_h"[^>]*>H=(\d+)<', dom)
        if m:
            return int(m.group(1))
    except Exception:
        pass
    return 0


def _inject_style(html, style):
    """把一段 <style> 注入 HTML：优先 </head>，否则 </body>，再否则 <body> 之后。"""
    for anchor in ("</head>", "</body>"):
        if anchor in html:
            return html.replace(anchor, style + anchor, 1)
    m = re.search(r"<body[^>]*>", html, re.I)
    if m:
        return html[:m.end()] + style + html[m.end():]
    return style + html


def _shot_segment(chrome, fhtml, out_png, width, y0, seg_h, scale=2):
    """截取页面 [y0, y0+seg_h) 区段。

    用 body{transform:translateY(-y0)} 把目标区段平移到视口顶部。
    同时隐藏 position:fixed 的悬浮工具栏（否则每段都会重复出现）。
    注意：不要给 html/body 加 overflow:hidden —— 会破坏 transform 的定位基准。
    """
    with open(fhtml, "r", encoding="utf-8") as f:
        html = f.read()
    inject = ("<style>body{transform:translateY(%dpx) !important;"
              "transform-origin:0 0 !important}"
              ".tb{display:none !important}"
              "</style>" % (-y0))
    seg_html = _inject_style(html, inject)
    d = tempfile.mkdtemp(prefix="seg_")
    sp = os.path.join(d, "s.html")
    with open(sp, "w", encoding="utf-8") as f:
        f.write(seg_html)
    args = [chrome, "--headless", "--disable-gpu", "--hide-scrollbars",
            "--force-device-scale-factor=%d" % scale,
            "--window-size=%d,%d" % (width, seg_h),
            "--screenshot=" + out_png, "file://" + sp]
    try:
        subprocess.run(args, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                       timeout=120)
    except Exception:
        pass
    try:
        shutil.rmtree(d, ignore_errors=True)
    except Exception:
        pass
    return os.path.exists(out_png) and os.path.getsize(out_png) > 1000


def html_to_png(html, out_png, width=1180, scale=2, max_height=16000):
    """生成完整长图：测量真实高度 → 分段重叠截取 → PIL 拼接 → 裁底部空白。

    之前用固定 --window-size=...,2400 只能截到视口高度，长图被截断；
    这里改为按实际内容高度分段截，段间保留 120px 重叠避免接缝。
    """
    chrome = find_chrome()
    if not chrome:
        raise RuntimeError("未找到可用的无头浏览器，无法生成长图。"
                           "请安装 Chrome 或保留 Playwright 的 chrome-headless-shell。")
    fdir = tempfile.mkdtemp(prefix="shot_")
    fhtml = os.path.join(fdir, "m.html")
    with open(fhtml, "w", encoding="utf-8") as f:
        f.write(html)

    try:
        from PIL import Image
        Image.MAX_IMAGE_PIXELS = None      # 长图像素数巨大，关闭 PIL 的解压炸弹保护
    except Exception:
        Image = None

    # ① 测真实高度
    full_h = _measure_page_height(chrome, fhtml)
    if full_h <= 0:
        full_h = 2400

    # ② 单张能装下 → 直接一次截完（最清晰最快）
    if full_h + 80 <= max_height:
        args = [chrome, "--headless", "--disable-gpu", "--hide-scrollbars",
                "--force-device-scale-factor=%d" % scale,
                "--window-size=%d,%d" % (width, full_h + 60),
                "--screenshot=" + out_png, "file://" + fhtml]
        proc = subprocess.run(args, stdout=subprocess.PIPE,
                              stderr=subprocess.STDOUT, timeout=240)
        if not os.path.exists(out_png) or os.path.getsize(out_png) < 3000:
            raise RuntimeError("长图渲染失败：%s"
                               % proc.stdout.decode("utf-8", "replace")[-600:])
    else:
        # ③ 太高 → 分段重叠截取再拼接
        seg_h = 2400
        overlap = 120
        parts = []
        y = 0
        idx = 0
        while y < full_h:
            h = min(seg_h, full_h - y)
            p = os.path.join(fdir, "seg%03d.png" % idx)
            if not _shot_segment(chrome, fhtml, p, width, y, seg_h, scale):
                break
            parts.append((p, y, h))
            idx += 1
            y += seg_h - overlap
        if not parts:
            raise RuntimeError("长图分段渲染失败。")
        if Image is None:
            # 没有 PIL 就退化为截第一段
            shutil.copyfile(parts[0][0], out_png)
        else:
            imgs = []
            for p, y0, h in parts:
                im = Image.open(p).convert("RGB")
                # 每段实际像素高 = h * scale；只保留属于本段的部分
                keep = int(h * scale)
                im = im.crop((0, 0, im.size[0], min(keep, im.size[1])))
                imgs.append(im)
            W = max(i.size[0] for i in imgs)
            H = sum(i.size[1] for i in imgs) - int(overlap * scale) * (len(imgs) - 1)
            canvas = Image.new("RGB", (W, max(H, 1)), (244, 245, 247))
            yy = 0
            for i, im in enumerate(imgs):
                canvas.paste(im, (0, yy))
                yy += im.size[1] - (int(overlap * scale) if i < len(imgs) - 1 else 0)
            canvas.save(out_png, optimize=True)

    # ④ 裁掉底部多余空白
    if Image is not None:
        try:
            im = Image.open(out_png).convert("RGB")
            w, h = im.size
            bg = im.getpixel((5, h - 5))
            step = max(1, w // 120)
            last = h - 1
            for y in range(h - 1, 0, -6):
                row = [im.getpixel((x, y)) for x in range(0, w, step)]
                if any(abs(p[0] - bg[0]) + abs(p[1] - bg[1]) + abs(p[2] - bg[2]) > 24
                       for p in row):
                    last = min(h - 1, y + 40)
                    break
            if last < h - 1:
                im.crop((0, 0, w, last)).save(out_png, optimize=True)
        except Exception:
            pass
    try:
        shutil.rmtree(fdir, ignore_errors=True)
    except Exception:
        pass
    return out_png


# ---------------------------------------------------------------------------
# 核心流水线
# ---------------------------------------------------------------------------
def _fmt_ts(sec):
    try:
        sec = int(float(sec))
        h, rem = divmod(sec, 3600)
        m, s = divmod(rem, 60)
        return ("%d:%02d:%02d" % (h, m, s)) if h else ("%02d:%02d" % (m, s))
    except Exception:
        return ""


def _archive_audio(audio_bytes, ext, reuse_path=""):
    """把用户录音永久存到输出目录的 audio/ 子目录，绝不随任务失败被清掉。
    reuse_path：前端「结束录音」时已经存过一次的路径 —— 生成时复用，不重复落盘。
    """
    adir = audio_dir()
    # ① 已有归档且内容一致 → 直接复用（避免同一段录音存两份）
    rp = _safe_audio_path(reuse_path)
    if rp:
        try:
            with open(rp, "rb") as f:
                if hashlib.sha1(f.read()).hexdigest() == \
                        hashlib.sha1(audio_bytes).hexdigest():
                    return rp
        except Exception:
            pass
    name = "%s_%s%s" % (time.strftime("%Y-%m-%d_%H%M%S"), uuid.uuid4().hex[:6], ext)
    path = os.path.join(adir, name)
    with open(path, "wb") as f:
        f.write(audio_bytes)
    return path


def _asr_cache_path(audio_bytes):
    d = os.path.join(WORK_DIR, "asr_cache")
    os.makedirs(d, exist_ok=True)
    return os.path.join(d, hashlib.sha1(audio_bytes).hexdigest()[:20] + ".json")


def audio_dir():
    d = os.path.join(config.ensure_output_dir(), "audio")
    os.makedirs(d, exist_ok=True)
    return d


def archive_dir():
    """已归档（收起来但没删）的录音目录。"""
    d = os.path.join(audio_dir(), "_archived")
    os.makedirs(d, exist_ok=True)
    return d


def trash_dir():
    """回收站：删除的录音先放这里，可随时恢复。"""
    d = os.path.join(audio_dir(), "_trash")
    os.makedirs(d, exist_ok=True)
    return d


AUDIO_EXTS = (".webm", ".m4a", ".wav", ".mp3", ".aiff", ".ogg", ".flac", ".aac")


def list_recordings(include_archived=True, include_trash=False):
    """列出录音。带已生成纪要标记、归档状态。"""
    out = []
    outdir = config.ensure_output_dir()

    def scan(d, archived=False):
        try:
            names = sorted(os.listdir(d), reverse=True)
        except Exception:
            return
        for n in names:
            if n.startswith("_"):
                continue
            fp = os.path.join(d, n)
            if not os.path.isfile(fp):
                continue
            if os.path.splitext(n)[1].lower() not in AUDIO_EXTS:
                continue
            st = os.stat(fp)
            stem = os.path.splitext(n)[0]
            # 正式命名 = 「YYYY-MM-DD 会议名」，临时命名 = 「YYYY-MM-DD_HHMMSS_hex」
            named = not re.match(r"^\d{4}-\d{2}-\d{2}_\d{6}_[0-9a-f]{6}$", stem)
            # 是否已有对应纪要
            has_min = os.path.exists(os.path.join(outdir, stem + ".html"))
            out.append({
                "name": n, "path": fp, "size": st.st_size,
                "mtime": int(st.st_mtime),
                "label": stem if named else "未命名录音 " + time.strftime(
                    "%H:%M", time.localtime(st.st_mtime)),
                "named": named,
                "has_minutes": has_min,
                "archived": archived,
                "ext": os.path.splitext(n)[1].lower(),
            })

    scan(audio_dir(), archived=False)
    if include_archived:
        scan(archive_dir(), archived=True)
    if include_trash:
        scan(trash_dir(), archived=False)
        for x in out:
            if x["path"].startswith(trash_dir()):
                x["in_trash"] = True
    return out


def _unique_path(d, name):
    """在目录 d 下取一个不冲突的文件名。"""
    if not os.path.exists(os.path.join(d, name)):
        return os.path.join(d, name)
    stem, ext = os.path.splitext(name)
    for i in range(2, 500):
        p = os.path.join(d, "%s (%d)%s" % (stem, i, ext))
        if not os.path.exists(p):
            return p
    return os.path.join(d, "%s-%d%s" % (stem, int(time.time()), ext))


def manage_recording(action, path, new_name=""):
    """录音管理：rename / archive / unarchive / delete / restore / purge。

    delete 一律先进回收站（_trash/），随时可 restore；purge 才真删。
    """
    ap = _safe_audio_path(path)
    if not ap:
        return {"ok": False, "error": "文件不在可管理范围内"}
    if not os.path.isfile(ap):
        return {"ok": False, "error": "文件不存在"}
    stem = os.path.splitext(os.path.basename(ap))[0]
    ext = os.path.splitext(ap)[1]

    if action == "rename":
        nn = _safe_name(new_name)
        if not nn:
            return {"ok": False, "error": "名称无效"}
        # 保留「日期 + 名字」格式：用户只给名字，日期自动补上
        if not re.match(r"^\d{4}-\d{2}-\d{2}", nn):
            m0 = re.match(r"^(\d{4}-\d{2}-\d{2})", stem)
            if m0:
                nn = "%s %s" % (m0.group(1), nn)
        if not nn.endswith(ext):
            nn += ext
        target = _unique_path(os.path.dirname(ap), nn)
        os.rename(ap, target)
        # 纪要文件同步改名，保持成对
        new_stem = os.path.splitext(os.path.basename(target))[0]
        outdir = config.ensure_output_dir()
        for suf in (".html", ".md", ".txt"):
            old = os.path.join(outdir, stem + suf)
            if os.path.exists(old):
                os.rename(old, os.path.join(outdir, new_stem + suf))
        # 内部元数据同步
        for suf in (".data.json",):
            old = os.path.join(_meta_dir(), stem + suf)
            if os.path.exists(old):
                os.rename(old, os.path.join(_meta_dir(), new_stem + suf))
        return {"ok": True, "action": "rename",
                "name": os.path.basename(target),
                "minutes_name": new_stem,
                "path": target}

    if action == "archive":
        target = _unique_path(archive_dir(), os.path.basename(ap))
        os.rename(ap, target)
        return {"ok": True, "action": "archive", "path": target}

    if action == "unarchive":
        target = _unique_path(audio_dir(), os.path.basename(ap))
        os.rename(ap, target)
        return {"ok": True, "action": "unarchive", "path": target}

    if action == "delete":
        # 进回收站，不真删
        target = _unique_path(trash_dir(), os.path.basename(ap))
        os.rename(ap, target)
        return {"ok": True, "action": "delete", "path": target,
                "restorable": True}

    if action == "restore":
        target = _unique_path(audio_dir(), os.path.basename(ap))
        os.rename(ap, target)
        return {"ok": True, "action": "restore", "path": target}

    if action == "purge":
        os.remove(ap)
        return {"ok": True, "action": "purge"}

    return {"ok": False, "error": "未知操作：%s" % action}


def manage_minutes(action, base):
    """纪要文件管理：删除 / 恢复。"""
    outdir = config.ensure_output_dir()
    base = _safe_name(base)
    if not base:
        return {"ok": False, "error": "名称无效"}
    if action == "delete":
        d = os.path.join(outdir, "_trash")
        os.makedirs(d, exist_ok=True)
        moved = []
        for suf in (".html", ".md", ".txt", ".data.json"):
            p = os.path.join(outdir, base + suf)
            if os.path.exists(p):
                t = _unique_path(d, os.path.basename(p))
                os.rename(p, t)
                moved.append(os.path.basename(t))
        # 结构化数据在 _meta/ 里，也要一起搬走，否则删了就换不了版式
        mp = os.path.join(_meta_dir(), base + ".data.json")
        if os.path.exists(mp):
            t = _unique_path(d, base + ".data.json")
            os.rename(mp, t)
            moved.append(os.path.basename(t))
        return {"ok": True, "action": "delete", "moved": moved,
                "restorable": True}
    if action == "restore":
        d = os.path.join(outdir, "_trash")
        moved = []
        for suf in (".html", ".md", ".txt"):
            sp = os.path.join(d, base + suf)
            if os.path.exists(sp):
                t = _unique_path(outdir, os.path.basename(sp))
                os.rename(sp, t)
                moved.append(os.path.basename(t))
        # 结构化数据放回 _meta/
        dp = os.path.join(d, base + ".data.json")
        if os.path.exists(dp):
            t = _unique_path(_meta_dir(), base + ".data.json")
            os.rename(dp, t)
            moved.append(os.path.basename(t))
        return {"ok": True, "action": "restore", "moved": moved}
    return {"ok": False, "error": "未知操作：%s" % action}


# ---------------------------------------------------------------------------
# 纪要库：列出已生成的纪要、随时打开、换版式、重新生成内容
# ---------------------------------------------------------------------------
def _flags_path():
    return os.path.join(_meta_dir(), "library.json")


def load_flags():
    """读纪要库标记（星标 / 置顶 / 标签）。"""
    try:
        with open(_flags_path(), "r", encoding="utf-8") as f:
            d = json.load(f)
        return d if isinstance(d, dict) else {}
    except Exception:
        return {}


def save_flags(flags):
    try:
        with open(_flags_path(), "w", encoding="utf-8") as f:
            json.dump(flags, f, ensure_ascii=False, indent=1)
    except Exception:
        pass


def set_minute_flags(base, star=None, pin=None, tags=None, note=None):
    """设置某份纪要的星标 / 置顶 / 标签。"""
    base = _safe_name(base)
    flags = load_flags()
    it = flags.setdefault(base, {})
    if star is not None:
        it["star"] = bool(star)
    if pin is not None:
        it["pin"] = bool(pin)
    if note is not None:
        it["note"] = str(note)[:200]
    if tags is not None:
        clean = []
        for t in tags or []:
            t = str(t).strip()
            if t and t not in clean:
                clean.append(t)
        it["tags"] = clean[:8]
    it["at"] = int(time.time())
    save_flags(flags)
    return {"ok": True, "base": base, "flags": it}


def list_minutes(include_trash=False):
    """扫描输出目录，列出所有已生成的纪要（含标题、版式、块数、更新时间）。"""
    outdir = config.ensure_output_dir()
    flags = load_flags()
    metas = {}
    mdir = _meta_dir()
    try:
        for fn in os.listdir(mdir):
            if fn.endswith(".data.json"):
                try:
                    with open(os.path.join(mdir, fn), encoding="utf-8") as f:
                        metas[fn[:-len(".data.json")]] = json.load(f)
                except Exception:
                    pass
    except Exception:
        pass

    def collect(folder, trashed=False):
        out = []
        try:
            names = os.listdir(folder)
        except Exception:
            return out
        for fn in names:
            if not fn.endswith(".html"):
                continue
            base = fn[:-5]
            if base.startswith("_"):
                continue
            path = os.path.join(folder, fn)
            try:
                st = os.stat(path)
            except Exception:
                continue
            p = metas.get(base) or {}
            if not p and trashed:
                tp = os.path.join(folder, base + ".data.json")
                if os.path.exists(tp):
                    try:
                        with open(tp, encoding="utf-8") as f:
                            p = json.load(f)
                    except Exception:
                        p = {}
            sty = p.get("_style") or config.get("html_style")
            fl = flags.get(base) or {}
            out.append({
                "base": base,
                "title": p.get("title") or base,
                "star": bool(fl.get("star")),
                "pin": bool(fl.get("pin")),
                "tags": fl.get("tags") or [],
                "note": fl.get("note") or "",
                "meeting_type": p.get("meeting_type") or "",
                "meta_date": p.get("meta_date") or "",
                "style": sty,
                "style_label": styles.style_label(sty),
                "variant": p.get("_variant") or 0,
                "mtime": int(st.st_mtime),
                "size": st.st_size,
                "n_blocks": (len(p.get("blocks") or [])
                             + sum(len(x.get("blocks") or [])
                                   for x in (p.get("parts") or []))),
                "n_parts": len(p.get("parts") or []),
                "has_md": os.path.exists(os.path.join(folder, base + ".md")),
                "has_txt": os.path.exists(os.path.join(folder, base + ".txt")),
                "has_data": base in metas,
                "edited": bool(p.get("_edited")),
                "trashed": trashed,
            })
        out.sort(key=lambda x: x["mtime"], reverse=True)
        return out

    items = collect(outdir, False)
    if include_trash:
        items += collect(os.path.join(outdir, "_trash"), True)
    # 排序：置顶 → 星标 → 时间倒序
    items.sort(key=lambda x: (0 if x.get("pin") else 1,
                              0 if x.get("star") else 1,
                              -x.get("mtime", 0)))
    return items


def open_minutes(base, style=None, variant=None):
    """打开一份已生成的纪要：按需重排版式，返回 HTML / Markdown / 元信息。"""
    outdir = config.ensure_output_dir()
    base = _safe_name(base)
    payload = _load_payload(base)
    hp = os.path.join(outdir, base + ".html")
    if not payload and not os.path.exists(hp):
        return None
    if payload:
        sty = styles.get_style(style or payload.get("_style") or config.get("html_style"))
        txt = payload.get("_transcript_text", "")
        if not str(txt).strip():
            tp = os.path.join(outdir, base + ".txt")
            if os.path.exists(tp):
                try:
                    with open(tp, encoding="utf-8") as f:
                        txt = f.read()
                except Exception:
                    pass
        meta_extra = payload.get("_meta_extra", "")
        v = _pick_variant(variant if variant is not None else payload.get("_variant"))
        payload["_style"] = sty
        payload["_variant"] = v
        html = render.render_minutes(payload, txt, meta_extra, doc_name=base,
                                     style=sty, variant=v)
        with open(hp, "w", encoding="utf-8") as f:
            f.write(html)
        try:
            with open(os.path.join(_meta_dir(), base + ".data.json"), "w",
                      encoding="utf-8") as f:
                json.dump(payload, f, ensure_ascii=False, indent=1)
        except Exception:
            pass
    else:
        # 只有 HTML 的老文件：直接读
        with open(hp, encoding="utf-8") as f:
            html = f.read()
        sty = styles.get_style(style or config.get("html_style"))
        v = _pick_variant(variant)
        txt = ""
        tp = os.path.join(outdir, base + ".txt")
        if os.path.exists(tp):
            with open(tp, encoding="utf-8") as f:
                txt = f.read()
    md = ""
    mp = os.path.join(outdir, base + ".md")
    if os.path.exists(mp):
        with open(mp, encoding="utf-8") as f:
            md = f.read()
    return {
        "ok": True, "base": base, "html": html, "markdown": md,
        "title": (payload or {}).get("title") or base,
        "transcript_text": txt,
        "style": sty, "style_label": styles.style_label(sty),
        "variant": v, "html_path": hp,
        "meeting_type": (payload or {}).get("meeting_type") or "",
        "meta_date": (payload or {}).get("meta_date") or "",
        "edited": bool((payload or {}).get("_edited")),
        "audio_path": _find_audio(base),
    }


def _find_audio(base):
    """找与纪要对应的原始录音。

    ★ 这里以前是「声纹写不进去」的元凶之一：只按 base 前缀找，
    而录音刚归档时叫 `2026-11-13_093012_ab12cd.webm`（时间+随机串），
    找得到是运气；被归档/删进回收站后更是完全找不到 → 声纹样本无从提取。
    现在按四层兜底找：
      ① 纪要自己记着的 `_audio_path`（最准）
      ② audio/ 根目录同名文件（成功生成后会重命名成「日期 会议名」）
      ③ _archived / _trash 里的同名文件
      ④ 同日期前缀的最新录音（认不出名字时的兜底）
    """
    base = _safe_name(base)
    # ① 纪要里记着的路径
    try:
        payload = _load_payload(base)
        ap = str((payload or {}).get("_audio_path") or "")
        if ap and os.path.isfile(ap):
            return ap
    except Exception:
        pass
    # ②③④ 按名字找
    roots = [audio_dir(), archive_dir(), trash_dir()]
    for d in roots:
        try:
            for fn in os.listdir(d):
                if fn.startswith(base) and os.path.isfile(os.path.join(d, fn)):
                    return os.path.join(d, fn)
        except Exception:
            continue
    # ④ 同日期前缀的最新录音
    date_pre = base[:10] if re.match(r"^\d{4}-\d{2}-\d{2}", base) else ""
    if date_pre:
        cands = []
        for d in roots:
            try:
                for fn in os.listdir(d):
                    if fn.startswith(date_pre) and os.path.isfile(os.path.join(d, fn)):
                        p = os.path.join(d, fn)
                        cands.append((os.path.getmtime(p), p))
            except Exception:
                continue
        if cands:
            cands.sort(reverse=True)
            return cands[0][1]
    return ""


def _count_blocks(data):
    """纪要里到底有多少个内容块（顶层 blocks + parts 里嵌的 blocks）。"""
    n = len((data or {}).get("blocks") or [])
    for part in (data or {}).get("parts") or []:
        if isinstance(part, dict):
            n += len(part.get("blocks") or [])
    return n


def regenerate_minutes(base, style=None, variant=None, on_progress=None):
    """用已存的原始转写重新提炼内容（不重跑 ASR，只重跑摘要）。"""
    outdir = config.ensure_output_dir()
    base = _safe_name(base)
    payload = _load_payload(base)
    if not payload:
        return None
    txt = payload.get("_transcript_text") or ""
    if not txt.strip():
        tp = os.path.join(outdir, base + ".txt")
        if os.path.exists(tp):
            with open(tp, encoding="utf-8") as f:
                txt = f.read()
    if not str(txt).strip():
        raise RuntimeError("找不到原始转写文本，无法重新生成内容")
    meta_extra = payload.get("_meta_extra", "")
    if on_progress:
        on_progress("llm", "重新提炼会议内容…")
    data = summarize(txt, meta_extra, on_progress=on_progress)
    data["_segments"] = payload.get("_segments") or []
    data["_meta_extra"] = meta_extra
    sty = styles.get_style(style or payload.get("_style") or config.get("html_style"))
    v = _pick_variant(variant)
    data["_style"] = sty
    data["_variant"] = v
    html = render.render_minutes(data, txt, meta_extra, doc_name=base,
                                 style=sty, variant=v)
    md = render.render_markdown(data, txt)
    save_outputs(data, html, md, base)
    return {
        "ok": True, "base": base, "html": html, "markdown": md,
        "title": data.get("title") or base,
        "transcript_text": txt,
        "style": sty, "style_label": styles.style_label(sty),
        "variant": v,
        "n_blocks": _count_blocks(data),
        "html_path": os.path.join(outdir, base + ".html"),
    }


# ---------------------------------------------------------------------------
# 说话人观点标注：把「这段是谁说的」标出来 → 更新转写 + 回写声纹库
# ---------------------------------------------------------------------------
def minutes_segments(base):
    """取一份纪要的说话人分段（给前端标注用）。"""
    base = _safe_name(base)
    payload = _load_payload(base)
    if not payload:
        return []
    segs = payload.get("_segments") or []
    groups = {}
    order = []
    for s in segs:
        spk = str(s.get("speaker") or "未知")
        if spk not in groups:
            groups[spk] = {"speaker": spk, "n": 0, "text": "", "start": s.get("start"),
                           "end": s.get("end"), "sim": s.get("speaker_sim")}
            order.append(spk)
        g = groups[spk]
        g["n"] += 1
        g["text"] = (g["text"] + " " + str(s.get("text") or "")).strip()
        if g.get("start") is None:
            g["start"] = s.get("start")
        if s.get("end") is not None:
            g["end"] = s.get("end")
    out = []
    for spk in order:
        g = groups[spk]
        g["text"] = g["text"][:120]
        out.append(g)
    return out


def label_speakers(base, labels):
    """给说话人打标：labels = [{"speaker":"S1","name":"曹志杰"}]。

    做三件事：
    1. 把分段的 speaker 换成真名（转写正文同步重组）
    2. 用归档录音按这些人的时间段再切一遍声纹样本 → 声纹库越来越准
    3. 把标注结果存回结构化数据（下次「重提炼」会带上人名）
    """
    base = _safe_name(base)
    payload = _load_payload(base)
    if not payload:
        return {"ok": False, "error": "找不到这份纪要的结构化数据"}
    segs = list(payload.get("_segments") or [])
    labels = labels or []
    name_map = {}
    for lb in labels:
        nm = str(lb.get("name") or "").strip()
        spk = str(lb.get("speaker") or "").strip()
        if nm and spk:
            name_map[spk] = nm
    if not name_map:
        return {"ok": False, "error": "没有有效的标注"}

    # ① 分段换名
    changed = 0
    for s in segs:
        spk = str(s.get("speaker") or "")
        if spk in name_map:
            s["speaker_raw"] = s.get("speaker")
            s["speaker"] = name_map[spk]
            s["speaker_labeled"] = True
            changed += 1
    payload["_segments"] = segs
    txt = speaker_track.rebuild_text(segs)
    if txt:
        payload["_transcript_text"] = txt
        try:
            with open(os.path.join(config.ensure_output_dir(), base + ".txt"),
                      "w", encoding="utf-8") as f:
                f.write(txt)
        except Exception:
            pass

    # ② 用归档音频回写声纹库（这些人的样本越多，后面认得越准）
    learned = {}
    eng = voiceprint.active_engine()
    ap = _find_audio(base)
    if ap:
        try:
            audio_arr = _decode_audio_16k(ap)
        except Exception:
            audio_arr = None
        if audio_arr is not None:
            # 按新名字分组，用「该人全部发言」合并成块取样（干净且稳）
            grouped = {}
            for s in segs:
                nm = str(s.get("speaker") or "")
                if nm not in name_map.values():
                    continue
                if s.get("start") is None:
                    continue
                grouped.setdefault(nm, []).append(s)
            for nm, ss in grouped.items():
                ss.sort(key=lambda x: float(x.get("start") or 0))
                if eng == voiceprint.ENGINE_ONNX:
                    vecs = speaker_track._vectors_onnx(audio_arr, ss)
                else:
                    vecs = []
                    for s in ss:
                        st = s.get("start")
                        en = s.get("end")
                        if en is None or en <= st:
                            en = st + 3.0
                        vecs.extend(speaker_track.vectors_from_slice(audio_arr, st, en))
                if vecs:
                    voiceprint.save(nm, vecs, meta={"src": "label"}, engine=eng)
                    learned[nm] = learned.get(nm, 0) + len(vecs)

    try:
        with open(os.path.join(_meta_dir(), base + ".data.json"), "w",
                  encoding="utf-8") as f:
            json.dump(payload, f, ensure_ascii=False, indent=1)
    except Exception:
        pass
    return {"ok": True, "base": base, "labeled": len(name_map),
            "segments_changed": changed, "learned": learned,
            "transcript": payload.get("_transcript_text", "")}


# ---------------------------------------------------------------------------
# AI 对话：调取生成纪要的那个模型，边聊边改纪要
# ---------------------------------------------------------------------------
def _llm_call_with_rotation(endpoint, key, model, msgs, timeout=None,
                            temperature=0.3, max_tokens=12000):
    """LLM 调用 → (原始文本, finish_reason)。

    ★ 走工作台统一模型层后**不需要在模块里轮换 Key**（工作台内部负责），
      保留函数名与签名只为兼容旧调用点。
    """
    data = _chat_completion(endpoint, key, model, msgs,
                            temperature=temperature,
                            max_tokens=max_tokens, timeout=timeout)
    ch = (data.get("choices") or [{}])[0]
    return ((ch.get("message") or {}).get("content") or "",
            ch.get("finish_reason") or "")


def chat_with_minutes(base, history, on_progress=None):
    """跟纪要对话；模型判定要改时，直接把这份纪要改了。"""
    base = _safe_name(base)
    payload = _load_payload(base)
    if not payload:
        raise RuntimeError("找不到这份纪要的结构化数据")
    txt = payload.get("_transcript_text") or ""
    if not txt.strip():
        # 老纪要的结构化数据里没存转写正文 → 去输出目录找同名 .txt
        tp = os.path.join(config.ensure_output_dir(), base + ".txt")
        if os.path.exists(tp):
            try:
                with open(tp, "r", encoding="utf-8") as f:
                    txt = f.read()
            except Exception:
                pass
    endpoint, key, model = _resolve_llm()
    is_local = config.get("llm_provider") == "local"
    timeout = LOCAL_LLM_TIMEOUT if is_local else None

    sys_msg = chat_mod.CHAT_SYSTEM
    if config.get("dictionary_enabled"):
        sys_msg += "\n\n" + dictionary.llm_hint(
            config.get("custom_dictionary", ""),
            payload.get("meeting_type") or "")
    sys_msg += "\n\n" + chat_mod.REVISION_SPEC
    ctx = chat_mod.build_context(payload, txt)
    msgs = [{"role": "system", "content": sys_msg},
            {"role": "user", "content": ctx}]
    msgs += chat_mod.history_to_messages(history)
    if on_progress:
        on_progress("llm", "AI 正在结合纪要与转写思考…（%s）" % model)
    raw, _fin = _llm_call_with_rotation(endpoint, key, model, msgs,
                                         timeout=timeout, temperature=0.3)
    reply, revised = chat_mod.parse_reply(raw)
    result = {"ok": True, "base": base, "reply": reply, "revised": False,
              "model": model, "title": payload.get("title") or base}
    if not revised:
        return result

    # ---- 应用修订：整份替换内容字段，内部元数据一律保留 ----
    new_data = dict(payload)
    for k in chat_mod.EDITABLE_KEYS:
        if k in revised:
            new_data[k] = revised[k]
    new_data = render.normalize(new_data)
    for k in ("_meta_extra", "_transcript_text", "_audio_path", "_pending_keys",
              "_edited", "_notes", "_llm_note"):
        if k in payload:
            new_data[k] = payload[k]
    new_data["_style"] = payload.get("_style") or styles.get_style(
        config.get("html_style"))
    new_data["_variant"] = payload.get("_variant", 0)
    meta_extra = new_data.get("_meta_extra", "")
    html = render.render_minutes(new_data, txt, meta_extra, doc_name=base,
                                 style=new_data["_style"],
                                 variant=new_data["_variant"])
    md = render.render_markdown(new_data, txt)
    save_outputs(new_data, html, md, base)
    pushed = auto_push_ima(base, new_data.get("title") or base, md)
    result.update({"revised": True, "html": html, "markdown": md,
                   "title": new_data.get("title") or base,
                   "n_blocks": _count_blocks(new_data),
                   "style": new_data["_style"],
                   "style_label": styles.style_label(new_data["_style"]),
                   "variant": new_data["_variant"],
                   "ima_auto_pushed": pushed,
                   "html_path": os.path.join(config.ensure_output_dir(),
                                             base + ".html")})
    return result


# ---------------------------------------------------------------------------
# 核心观点发言人：提炼 → 认领声纹 → 推荐
# ---------------------------------------------------------------------------
# 解码缓存：62MB 的 webm 解成 16k 单声道要 6 秒，
# 每次打开「核心观点发言人」都重解码一遍会卡住界面 → 按路径+修改时间缓存。
_AUDIO_CACHE = {}
_AUDIO_CACHE_MAX = 3


def _decode_audio_or_none(path):
    if not path or not os.path.isfile(path):
        return None
    try:
        st = os.stat(path)
        key = (os.path.abspath(path), int(st.st_mtime), int(st.st_size))
    except Exception:
        return None
    hit = _AUDIO_CACHE.get(key)
    if hit is not None:
        return hit
    try:
        arr = _decode_audio_16k(path)
    except Exception:
        return None
    if arr is None:
        return None
    if len(_AUDIO_CACHE) >= _AUDIO_CACHE_MAX:
        _AUDIO_CACHE.pop(next(iter(_AUDIO_CACHE)))
    _AUDIO_CACHE[key] = arr
    return arr


def _replace_speaker_in_data(obj, old, new):
    """把数据里的说话人标识换成真名（只动确定是说话人的位置）。"""
    if not old or old == new:
        return 0
    n = 0

    def walk(o):
        nonlocal n
        if isinstance(o, dict):
            for k, v in list(o.items()):
                if k in ("speaker", "asker", "answerer", "owner", "name") \
                        and isinstance(v, str) and v.strip() == old:
                    o[k] = new
                    n += 1
                elif k in ("text", "content", "body", "quote", "task") \
                        and isinstance(v, str) and ("【%s】" % old) in v:
                    o[k] = v.replace("【%s】" % old, "【%s】" % new)
                    n += 1
                else:
                    walk(v)
        elif isinstance(o, list):
            for it in o:
                walk(it)

    walk(obj)
    return n


def extract_key_speakers(base, on_progress=None):
    """从转写 + 纪要里提炼「核心观点发言人」。

    结果只落在 `_meta/<纪要名>.people.json`，**不会进纪要文件**。
    """
    base = _safe_name(base)
    payload = _load_payload(base)
    if not payload:
        raise RuntimeError("找不到这份纪要的结构化数据")
    segs = payload.get("_segments") or []
    digest = insight.build_speaker_digest(segs)
    if not digest:
        raise RuntimeError("这份纪要没有说话人分段，无法提炼发言人")
    endpoint, key, model = _resolve_llm()
    is_local = config.get("llm_provider") == "local"
    timeout = LOCAL_LLM_TIMEOUT if is_local else None
    sys_msg = "你是会议分析助手，负责识别「谁在这场会里真正推动了核心观点」。"
    if config.get("dictionary_enabled"):
        sys_msg += "\n\n" + dictionary.llm_hint(
            config.get("custom_dictionary", ""),
            payload.get("meeting_type") or "")
    user_msg = ("=== 按人聚合的发言摘要 ===\n" + insight.digest_text(digest)
                + "\n\n=== 已整理的纪要结构（用来判断哪些是核心观点）===\n"
                + chat_mod.minutes_view(payload)
                + "\n\n" + insight.KEY_SPEAKER_SPEC)
    msgs = [{"role": "system", "content": sys_msg},
            {"role": "user", "content": user_msg}]
    if on_progress:
        on_progress("llm", "提炼核心观点发言人…")
    raw, _ = _llm_call_with_rotation(endpoint, key, model, msgs, timeout=timeout,
                                     temperature=0.25, max_tokens=4000)
    people = insight.parse_key_speakers(raw)
    if not people:
        raise RuntimeError("模型没有识别出核心观点发言人")
    rec = {"base": base, "title": payload.get("title") or base,
           "updated": time.time(), "speakers": people}
    insight.save_people(base, rec)
    out = dict(rec)
    out["ok"] = True
    out["library"] = voiceprint.list_people()
    return out


def speakers_insight(base):
    """纪要下方的「核心观点发言人」面板数据（含声纹推荐）。"""
    base = _safe_name(base)
    payload = _load_payload(base) or {}
    rec = insight.load_people(base) or {}
    people = rec.get("speakers") or []
    segs = payload.get("_segments") or []
    lib = voiceprint.list_people()
    audio_path = _find_audio(base)
    need_vp = any(not p.get("name") for p in people)
    audio_arr = _decode_audio_or_none(audio_path) if (need_vp and audio_path) else None
    out = []
    for p in people:
        item = dict(p)
        spk = str(p.get("speaker") or "")
        cand = []
        recommend = ""
        if audio_arr is not None and spk:
            vec = insight.speaker_embedding(audio_arr, segs, spk)
            if vec is not None:
                # 列出库里每个人与这个发言人的距离（不设硬门槛，让人自己看）
                scored = []
                for lp in lib:
                    if lp.get("legacy"):
                        continue
                    pv = voiceprint.profile(lp["name"])
                    if pv is None:
                        continue
                    d = voiceprint.distance(vec, pv)
                    r = voiceprint.radius(lp["name"])
                    z = d / r if r > 0 else 99.0
                    scored.append({"name": lp["name"], "dist": round(d, 2),
                                   "z": round(z, 3),
                                   "sim": round(voiceprint.similarity(vec, pv), 3),
                                   "n": lp.get("n_samples", 0),
                                   "hit": (z <= voiceprint.MATCH_Z
                                           and d <= voiceprint.MATCH_DIST)})
                scored.sort(key=lambda x: x["z"])
                cand = scored[:5]
                # ★ 推荐条件（三条都满足才敢推荐）：
                #   ① 归一化分数够低 ② 与第二名拉开差距（不能有两个都像）③ 库里样本够厚
                if cand:
                    best = cand[0]
                    second = cand[1]["z"] if len(cand) > 1 else 1e9
                    if (best.get("hit")
                            and best.get("n", 0) >= 3
                            and (second - best["z"]) >= 0.15):
                        recommend = best["name"]
        item["candidates"] = cand
        item["recommended"] = recommend
        item["matched"] = bool(p.get("name"))
        out.append(item)
    return {"ok": True, "base": base, "speakers": out,
            "has_data": bool(out),
            "library": voiceprint.list_people(),
            "audio_path": audio_path,
            "pending": voiceprint.list_pending()[:20]}


def match_speaker(base, speaker, name):
    """把某个发言人认领成真名 → 声纹样本正式入库 + 分段换名 + 纪要里的说话人字段同步。"""
    base = _safe_name(base)
    speaker = str(speaker or "").strip()
    name = str(name or "").strip()
    if not name or not speaker:
        return {"ok": False, "error": "缺少发言人或姓名"}
    payload = _load_payload(base)
    if not payload:
        return {"ok": False, "error": "找不到这份纪要"}
    segs = list(payload.get("_segments") or [])

    # ① 声纹入库（必须在换名之前切样本 —— 换完名就找不到这个发言人的时间段了）
    #    优先用「待认领池」（原始录音可能已被删），再补切原始录音
    learned = 0
    pkeys = payload.get("_pending_keys") or {}
    key = pkeys.get(speaker)
    vecs = voiceprint.load_pending(key) if key else []
    audio_path = _find_audio(base)
    if not vecs and audio_path:
        audio_arr = _decode_audio_or_none(audio_path)
        if audio_arr is not None:
            vecs = speaker_track.vectors_for_speaker(audio_arr, segs, speaker)
    if vecs:
        voiceprint.save(name, vecs, meta={"src": "match", "base": base},
                        engine=voiceprint.active_engine())
        learned = len(vecs)
    if key:
        voiceprint.drop_pending(key)

    # ② 分段换名
    changed = 0
    for s in segs:
        if str(s.get("speaker") or "").strip() == speaker:
            s["speaker_raw"] = s.get("speaker")
            s["speaker"] = name
            s["speaker_labeled"] = True
            changed += 1

    # ③ 回写分段与转写
    payload["_segments"] = segs
    txt = speaker_track.rebuild_text(segs)
    if txt:
        payload["_transcript_text"] = txt
        try:
            with open(os.path.join(config.ensure_output_dir(), base + ".txt"),
                      "w", encoding="utf-8") as f:
                f.write(txt)
        except Exception:
            pass

    # ④ 纪要内容里的说话人字段同步换名（quotes / qa / people / decision / todo）
    hits = _replace_speaker_in_data(payload, speaker, name)

    _update_payload(base, _segments=segs,
                    _transcript_text=payload.get("_transcript_text", ""))
    # 重新渲染（内容里说话人名变了）
    txt2 = payload.get("_transcript_text") or ""
    meta_extra = payload.get("_meta_extra", "")
    try:
        fresh = _load_payload(base) or payload
        html = render.render_minutes(fresh, txt2, meta_extra, doc_name=base,
                                     style=fresh.get("_style") or config.get("html_style"),
                                     variant=fresh.get("_variant", 0))
        md = render.render_markdown(fresh, txt2)
        save_outputs(fresh, html, md, base)
    except Exception:
        html, md = "", ""

    # ⑤ people.json 更新
    rec = insight.load_people(base) or {}
    for p in (rec.get("speakers") or []):
        if str(p.get("speaker")) == speaker:
            p["name"] = name
            p["matched"] = True
    insight.save_people(base, rec)

    return {"ok": True, "base": base, "speaker": speaker, "name": name,
            "segments_changed": changed, "content_hits": hits,
            "learned": learned, "library": voiceprint.list_people(),
            "html": html, "markdown": md}


def _safe_audio_path(p):
    """只允许访问输出目录 audio/ 下的文件，越权返回空串。"""
    if not p:
        return ""
    ap = os.path.abspath(os.path.expanduser(p))
    root = os.path.abspath(audio_dir())
    if ap == root or not ap.startswith(root + os.sep):
        return ""
    return ap if os.path.isfile(ap) else ""


def process_audio(fname, audio_bytes, meeting_meta, on_progress=None, reuse_asr=True,
                  audio_path="", speaker_marks=None):
    """音频 → ASR → LLM → 渲染。返回结果 dict。
    全局串行：同一时刻只允许一个任务，避免并发抢占 Whisper 实例导致双双失败。
    audio_path：已归档的录音路径（由调用方先行落盘，保证失败也不丢）。
    """
    if not PROC_LOCK.acquire(blocking=False):
        raise BusyError("上一个任务还在处理中，请等它完成再试。")
    try:
        return _process_audio_inner(fname, audio_bytes, meeting_meta, on_progress,
                                    reuse_asr, audio_path, speaker_marks)
    finally:
        PROC_LOCK.release()


class BusyError(RuntimeError):
    pass


# ---------------------------------------------------------------------------
# ima 自动同步（生成成功后后台推送，无需手动点击）
# ---------------------------------------------------------------------------
IMA_SYNC = {}          # base -> {"status":..., "error":..., "at":...}
IMA_SYNC_LOCK = threading.Lock()


def _ima_sync_state(base):
    with IMA_SYNC_LOCK:
        return dict(IMA_SYNC.get(base) or {})


def _set_ima_sync(base, status, error=""):
    with IMA_SYNC_LOCK:
        IMA_SYNC[base] = {"status": status, "error": error,
                          "at": time.time(),
                          "kb": config.get("ima_kb_name", "")}
    # 同步落地到文件，重启后仍可查
    try:
        p = os.path.join(WORK_DIR, "ima_sync.json")
        with IMA_SYNC_LOCK:
            allst = dict(IMA_SYNC)
        with open(p, "w", encoding="utf-8") as f:
            json.dump(allst, f, ensure_ascii=False, indent=1)
    except Exception:
        pass


def _push_to_ima_async(base, title, md, kb_id=None):
    """后台线程：把 Markdown 推送到 ima 知识库。失败不影响纪要生成。"""
    def _work():
        try:
            local_path = os.path.join(config.ensure_output_dir(), base + ".md")
            if not os.path.exists(local_path):
                local_path = None
            res = ima_client.upload_md(title, md, kb_id or config.get("ima_kb_id"),
                                       local_path=local_path)
            _set_ima_sync(base, "done", "")
            set_progress("ima", "已同步到 ima · %s" % (res.get("kb_name") or ""), 100)
        except Exception as e:
            _set_ima_sync(base, "failed", str(e)[:300])
    t = threading.Thread(target=_work, daemon=True, name="ima-push")
    t.start()
    return t


def auto_push_ima(base, title, md):
    """纪要生成后自动同步到 ima（受配置开关控制）。返回是否已启动。"""
    if not config.get("ima_auto_push"):
        return False
    if not ima_client.available():
        _set_ima_sync(base, "failed", "未配置 ima 凭证")
        return False
    if not (md or "").strip():
        return False
    _set_ima_sync(base, "syncing", "")
    _push_to_ima_async(base, title, md)
    return True


def load_ima_sync_states():
    """读取历史同步状态（服务启动时恢复）。"""
    p = os.path.join(WORK_DIR, "ima_sync.json")
    try:
        if os.path.exists(p):
            with open(p, "r", encoding="utf-8") as f:
                data = json.load(f) or {}
            with IMA_SYNC_LOCK:
                IMA_SYNC.update(data)
    except Exception:
        pass
    return IMA_SYNC


def _run_asr(mono, tag, on_progress=None):
    """执行转写，返回 (asr_dict, fallback_note)。云端不可用时降级本地并显式标注。"""
    if config.get("asr_provider") == "local":
        asr = asr_local(mono,
                        model_name=config.get("asr_local_model") or "medium",
                        compute_type=config.get("asr_local_compute") or "auto",
                        language=config.get("asr_language") or "zh",
                        on_progress=on_progress)
        return asr, "本地 Whisper(%s) 转写 · 不带说话人分离" % (
            config.get("asr_local_model") or "medium")

    key = config.minimax_key()
    if not key:
        raise RuntimeError("ASR 选择云端，但未检测到 MiniMax Key。请改用本地 ASR 或先配置 Key。")
    try:
        return asr_minimax(split_audio(mono, tag), key, on_progress=on_progress), ""
    except Exception as e:
        # 云端转写不可用（含额度用尽）→ 降级本地 Whisper，但必须显式告知
        mname = config.get("asr_local_model") or "medium"
        if not installed_local_models():
            if isinstance(e, QuotaError):
                raise RuntimeError(
                    "云端转写额度已用尽，且本机未安装任何 Whisper 模型，无法降级。\n"
                    "请给 MiniMax 充值，或到「设置 → 本地模型」安装 Whisper。")
            raise
        if on_progress:
            on_progress("asr", "⚠ 云端转写不可用，已切本地 Whisper(%s)…" % mname)
        asr = asr_local(mono, model_name=mname,
                        compute_type=config.get("asr_local_compute") or "auto",
                        language=config.get("asr_language") or "zh",
                        on_progress=on_progress)
        reason = "云端额度已用尽" if isinstance(e, QuotaError) else \
                 re.split(r"[：:]", str(e))[0][:40]
        return asr, ("⚠ %s，本次转写改用本地 Whisper(%s)，不含说话人分离"
                     % (reason, mname))


def _process_audio_inner(fname, audio_bytes, meeting_meta, on_progress=None,
                         reuse_asr=True, audio_path="", speaker_marks=None):
    os.makedirs(WORK_DIR, exist_ok=True)
    tag = uuid.uuid4().hex[:12]
    ext = os.path.splitext(fname)[1] or ".webm"
    src = os.path.join(WORK_DIR, "%s_in%s" % (tag, ext))
    with open(src, "wb") as f:
        f.write(audio_bytes)

    # ① 录音归档由调用方先行完成（失败也不丢）；此处兜底补一次
    if not audio_path:
        try:
            audio_path = _archive_audio(audio_bytes, ext)
        except Exception:
            audio_path = ""

    if not FFMPEG:
        raise RuntimeError("未找到 ffmpeg，无法处理音频。")
    if on_progress:
        on_progress("audio", "音频预处理…")
    mono = transcode_to_mono(src, tag)

    # ② 转写结果缓存：同一段音频失败后重试，不必重新转写
    cache = _asr_cache_path(audio_bytes)
    asr = None
    fallback_note = ""
    if reuse_asr and os.path.exists(cache):
        try:
            with open(cache, encoding="utf-8") as f:
                cj = json.load(f)
            if (cj.get("text") or "").strip():
                asr = cj
                fallback_note = cj.get("_fallback_note") or ""
                if on_progress:
                    on_progress("asr", "复用上次的转写结果（跳过重新转写）…")
        except Exception:
            asr = None

    if asr is None:
        asr, fallback_note = _run_asr(mono, tag, on_progress)
        try:
            with open(cache, "w", encoding="utf-8") as f:
                json.dump({k: v for k, v in asr.items() if k != "audio"} | {"_fallback_note": fallback_note},
                          f, ensure_ascii=False)
        except Exception:
            pass

    text = (asr.get("text") or "").strip()
    if not text:
        _dur = asr.get("duration") or 0
        _eng = asr.get("engine") or "未知引擎"
        _sz = os.path.getsize(mono) if os.path.exists(mono) else 0
        raise RuntimeError(
            "没识别到人声（引擎 %s，音频 %.1f 秒 / %.0f KB）。"
            "常见原因：① 麦克风没收到声音或音量过低；② 录音太短；"
            "③ 用的是系统测试音源而非真实说话。请确认麦克风输入后重录一段 10 秒以上。"
            % (_eng, _dur, _sz / 1024.0))

    # ② 说话人处理：先按人工标注对齐 → 学声纹 → 再尝试自动识别其他人
    segs = asr.get("segments") or []
    speaker_hits = {}
    learned = {}
    try:
        if speaker_marks:
            if on_progress:
                on_progress("speaker", "按标注切分说话人并学习声纹…")
            audio_arr = _decode_audio_16k(mono)
            learned = speaker_track.learn_from_marks(audio_arr, speaker_marks)
            segs = speaker_track.apply_marks_to_segments(segs, speaker_marks)
        # 自动识别：把 S1/S2… 与声纹库比对
        if segs and voiceprint.list_people():
            if on_progress:
                on_progress("speaker", "尝试识别说话人身份…")
            # ⚠️ 不能用 `locals().get("audio_arr") or ...` —— numpy 数组求真值会抛
            #    ValueError（数组元素 >1 时真值不明确），会把后面的逻辑打断
            audio_arr = locals().get("audio_arr")
            if audio_arr is None:
                audio_arr = _decode_audio_16k(mono)
            segs, speaker_hits = speaker_track.identify_segments(audio_arr, segs)
            if speaker_hits:
                text = speaker_track.rebuild_text(segs)
    except Exception:
        pass
    # ★ 声纹源头兜底：不管有没有匹配上，都先把每个说话人的样本存进「待认领池」。
    #   没有这一步，声纹库永远是空的 —— 第一次开会库里没人 → 自动识别不触发 →
    #   永远没人 → 死循环。用户之后在界面上认领发言人时，样本直接搬进正式库。
    pending_keys = {}
    try:
        audio_arr = locals().get("audio_arr")
        if audio_arr is None and segs:
            audio_arr = _decode_audio_16k(mono)
        if audio_arr is not None and segs:
            ahash = hashlib.sha1(audio_bytes).hexdigest()[:16]
            spks = []
            for s in segs:
                sp = str(s.get("speaker") or "").strip()
                if sp and sp not in spks:
                    spks.append(sp)
            for sp in spks:
                vecs = speaker_track.vectors_for_speaker(audio_arr, segs, sp)
                if vecs:
                    key = "%s|%s" % (ahash, sp)
                    voiceprint.save_pending(key, vecs,
                                            meta={"audio": audio_path or "",
                                                  "n": len(vecs)})
                    pending_keys[sp] = key
    except Exception:
        pass
    data = summarize(text, meeting_meta or "", on_progress=on_progress)
    data["_pending_keys"] = pending_keys
    data["_segments"] = segs
    if learned:
        data["_notes"] = list(data.get("_notes") or []) + [
            "已学习声纹：%s（下次会议将尝试自动识别）" % "、".join(
                "%s×%d" % (k, v) for k, v in learned.items())]
    if speaker_hits:
        data["_notes"] = list(data.get("_notes") or []) + [
            "声纹识别命中：%s" % "、".join(
                "%s×%d" % (k, v) for k, v in speaker_hits.items())]

    n_spk = asr.get("n_speakers", 0)
    if speaker_hits:
        n_spk = max(n_spk, len(speaker_hits))
    dur = asr.get("duration", 0)
    dur_txt = _fmt_ts(dur) if dur else "未知"
    meta_extra = "%s · 时长约 %s%s" % (
        asr.get("engine", ""), dur_txt,
        (" · %d 位说话人" % n_spk) if n_spk else "")
    # 降级警告单独成条，渲染成纪要里的醒目提示条
    # ⚠️ 必须"追加"而不是"覆盖" —— 否则会把上面写入的说话人/声纹提示冲掉
    for _n in (fallback_note, data.get("_llm_note") or ""):
        if _n:
            data["_notes"] = list(data.get("_notes") or []) + [_n]
    data["_meta_extra"] = meta_extra

    base = doc_basename(data)
    if on_progress:
        on_progress("render", "生成纪要风格…")
    style = styles.get_style(config.get("html_style"))
    data["_style"] = style
    # 每次生成都换一次排布微扰：同内容不同排布，不会「每次刷新都一样」
    variant = _pick_variant(None if config.get("auto_variant", True) else 0)
    data["_variant"] = variant
    html = render.render_minutes(data, text, meta_extra, doc_name=base,
                                 style=style, variant=variant)
    md = render.render_markdown(data, text)
    # ★ 把原始录音路径写进结构化数据 —— 这是「声纹源头」的锚点：
    #   后面给人匹配声纹时，靠它回到原始音频去切样本。
    data["_audio_path"] = audio_path or ""
    hp, mp = save_outputs(data, html, md, base)

    # ③ 归档的录音重命名成「日期 + 会议名」，和纪要文件成对
    audio_path = _rename_archive(audio_path, base, ext)
    if audio_path and audio_path != data.get("_audio_path"):
        data["_audio_path"] = audio_path
        _update_payload(base, _audio_path=audio_path)
    # ④ 转写文本也留档，失败/重看都能拿到原始记录
    tp = os.path.join(config.ensure_output_dir(), base + ".txt")
    try:
        with open(tp, "w", encoding="utf-8") as f:
            f.write(text)
    except Exception:
        tp = ""

    # ⑤ 自动同步到 ima（后台推送，不阻塞返回；失败也不影响纪要）
    pushed = auto_push_ima(base, data.get("title") or base, md)

    return {
        "ok": True, "html": html, "markdown": md, "base": base,
        "title": data.get("title", "会议纪要"), "transcript_text": text,
        "n_speakers": n_spk, "duration": dur, "meta_extra": meta_extra,
        "style": style, "style_label": styles.style_label(style),
        "variant": variant,
        "n_blocks": _count_blocks(data),
        "ima_auto_pushed": pushed,
        "ima_kb_name": config.get("ima_kb_name", ""),
        "data": {k: v for k, v in data.items() if not k.startswith("_")},
        "html_path": hp, "md_path": mp,
        "audio_path": audio_path, "txt_path": tp,
        "engine_note": fallback_note,
    }


def _rename_archive(audio_path, base, ext):
    """把归档录音改成「日期 会议名」，与纪要同名成对。

    两种情况都会改名：
      ① 临时命名（YYYY-MM-DD_HHMMSS_hex）→ 换成正式名
      ② 已是正式名但与本次纪要标题不一致 → 也换成新名（重试时 LLM 改了标题）
    幂等：目标名与原名相同则不动，避免反复重试时路径漂移。
    """
    if not audio_path or not os.path.exists(audio_path):
        return audio_path or ""
    stem = os.path.splitext(os.path.basename(audio_path))[0]
    target = os.path.join(os.path.dirname(audio_path), _safe_name(base) + ext)
    if os.path.abspath(target) == os.path.abspath(audio_path):
        return audio_path
    try:
        if os.path.exists(target):
            os.remove(target)
        shutil.move(audio_path, target)
        return target
    except Exception:
        return audio_path


def demo_result(style=None):
    raw = dict(render.DEMO_DATA)
    raw["_segments"] = []
    data = render.normalize(raw)
    base = doc_basename(data, "2026-11-11")
    style = styles.get_style(style or config.get("html_style"))
    variant = _pick_variant(None if config.get("auto_variant", True) else 0)
    html = render.render_minutes(data, render.DEMO_TRANSCRIPT,
                                 "示例数据 · 时长约 12:00", doc_name=base,
                                 style=style, variant=variant)
    md = render.render_markdown(data, render.DEMO_TRANSCRIPT)
    return {"ok": True, "html": html, "markdown": md, "base": base,
            "title": data["title"], "transcript_text": render.DEMO_TRANSCRIPT,
            "n_speakers": 0, "duration": 0,
            "meta_extra": "示例数据 · 时长约 12:00",
            "style": style, "style_label": styles.style_label(style),
            "variant": variant,
            "data": {k: v for k, v in data.items() if not k.startswith("_")},
            "html_path": "", "md_path": ""}


# ===========================================================================
# ★★ 边录边转写（Live Transcription）后端
# ---------------------------------------------------------------------------
# 设计：
#   ① POST /api/live/transcribe
#        multipart: recording_id, chunk_index, audio(file), meta
#        → ASR 转写这一段 → store.live_upsert_segment()【覆盖式合并】
#        → 用**全部最新段落**重新生成纪要（summarize + render），覆盖写入
#        → 返回 {transcript, cumulative_text, segments, version, html, base}
#   ② GET /api/live/status?recording_id=
#        → {segments, total_text, version, base, updated_at, ...}
#
# ★ 为什么「后转写覆盖前转写」而不是追加：
#   段落按 chunk_index 建索引；同一 idx 再提交 = 替换该段。
#   累计文本 = 所有段落按 idx 排序拼接 → 不会出现「A 段 A 段」。
# ★ 纪要 HTML 每次用**最新全部段落**重新生成 → 覆盖写入同名文件。
# ===========================================================================

# 同一 recording_id 的转写串行；不同 recording 之间不互相阻塞
LIVE_LOCKS = {}
LIVE_LOCKS_GUARD = threading.Lock()
# ★ 纪要重生成限流已改为**按内容哈希**判断（内容没变就复用旧 HTML），
#   所以「后转写覆盖前转写」不会被时间窗口挡住 —— 见 _live_regenerate_minutes。


def _live_lock_for(rid):
    """取（并创建）某个 recording 的串行锁。"""
    with LIVE_LOCKS_GUARD:
        lk = LIVE_LOCKS.get(rid)
        if lk is None:
            lk = threading.RLock()
            LIVE_LOCKS[rid] = lk
        return lk


def _live_state_view(recording_id):
    """把 store 里的运行态整成前端要的形状。"""
    rec = store.live_get(recording_id)
    if not rec:
        return None
    segs = rec.get("segments") or []
    total = store.live_total_text(recording_id)
    return {
        "recording_id": recording_id,
        "segments": segs,
        "total_text": total,
        "text": total,
        "version": int(rec.get("version") or 0),
        "base": rec.get("base") or "",
        "meta": rec.get("meta") or "",
        "created_at": rec.get("created_at") or 0,
        "updated_at": rec.get("updated_at") or 0,
    }


def live_transcribe(recording_id, chunk_index, audio_bytes, fname="live.webm",
                    meta=""):
    """转写一段音频 → 覆盖式合并 → 重生成纪要。返回结果 dict。

    ★ 不抛异常给调用方处理「失败不影响录音」：失败时返回 ok:False + error。
    """
    rid = str(recording_id or "").strip()
    if not rid:
        return {"ok": False, "error": "recording_id 不能为空"}
    if not audio_bytes or len(audio_bytes) < 512:
        return {"ok": False, "error": "音频片段过小，疑似无效"}

    lk = _live_lock_for(rid)
    with lk:
        os.makedirs(WORK_DIR, exist_ok=True)
        tag = uuid.uuid4().hex[:10]
        ext = os.path.splitext(fname or ".webm")[1] or ".webm"
        src = os.path.join(WORK_DIR, "%s_live%s" % (tag, ext))
        with open(src, "wb") as f:
            f.write(audio_bytes)

        # ---- ① 转写这一段（复用现有 ASR，不重写）----
        try:
            if not FFMPEG:
                raise RuntimeError("未找到 ffmpeg，无法处理音频。")
            mono = transcode_to_mono(src, tag)
            asr, note = _run_asr(mono, tag)
        except Exception as e:
            return {"ok": False, "error": "转写失败：%s" % str(e)[:200],
                    "retryable": True}

        text = (asr.get("text") or "").strip()
        asr_segs = asr.get("segments") or []
        dur = float(asr.get("duration") or 0)

        # ---- ② 覆盖式合并（同一 chunk_index = 替换该段）----
        try:
            rec = store.live_upsert_segment(
                rid, chunk_index, text, segments=asr_segs,
                duration=dur, meta=meta or "")
        except Exception as e:
            return {"ok": False, "error": "写入运行态失败：%s" % str(e)[:200]}

        cumulative = store.live_total_text(rid)

        # ---- ③ 用最新全部段落重新生成纪要（覆盖）----
        html = ""
        base = rec.get("base") or ""
        version = int(rec.get("version") or 0)
        minutes_err = ""
        if cumulative.strip():
            try:
                base, html, minutes_err = _live_regenerate_minutes(
                    rid, cumulative, meta or "")
                version = int((store.live_get(rid) or {}).get("version") or version)
            except Exception as e:
                # ★ 纪要重生成失败**绝不影响转写结果**：转写文本照常返回，
                #   这里只记一条原因，前端会提示「纪要待生成」。
                minutes_err = "纪要重生成失败：%s" % str(e)[:200]
                prev = store.live_get(rid) or {}
                base = str(prev.get("base") or "")
                html = ""
                if base:
                    try:
                        hp = os.path.join(config.ensure_output_dir(),
                                          base + ".html")
                        if os.path.exists(hp):
                            with open(hp, "r", encoding="utf-8") as f:
                                html = f.read()
                    except Exception:
                        pass

        return {
            "ok": True,
            "recording_id": rid,
            "chunk_index": int(chunk_index),
            "transcript": text,
            "cumulative_text": cumulative,
            "total_text": cumulative,
            "segments": rec.get("segments") or [],
            "version": version,
            "base": base,
            "html": html,
            "duration": dur,
            "n_speakers": int(asr.get("n_speakers") or 0),
            "engine": asr.get("engine") or "",
            "note": note or "",
            "minutes_error": minutes_err,
        }


def _live_regenerate_minutes(rid, cumulative_text, meta=""):
    """用**最新全部段落**重新生成纪要并覆盖写入。

    ★ 返回 (base, html, error)。LLM 失败不抛 —— 纪要失败不影响转写结果。

    ★★ 限流策略：**按内容哈希**而不是盲目按时间。
       用户要求「后转写的可以覆盖前转写的」→ 只要累计文本变了就必须重生成，
       所以：
         ① 内容哈希没变 → 直接复用旧 HTML（不浪费 LLM）
         ② 内容哈希变了 → **一定重生成**（哪怕只隔了 1 秒）
       仅当「同一份内容在极短时间内被反复提交」时才跳过。
    """
    prev = store.live_get(rid) or {}
    now = time.time()
    text_hash = hashlib.sha1(
        (cumulative_text or "").encode("utf-8")).hexdigest()
    last_hash = str(prev.get("minutes_hash") or "")
    last = float(prev.get("minutes_at") or 0)

    # ① 内容没变 → 复用旧产物（不重跑 LLM）
    if last_hash and last_hash == text_hash and prev.get("base"):
        html = ""
        try:
            hp = os.path.join(config.ensure_output_dir(),
                              prev["base"] + ".html")
            if os.path.exists(hp):
                with open(hp, "r", encoding="utf-8") as f:
                    html = f.read()
        except Exception:
            pass
        if html:
            return prev["base"], html, ""

    # ② 内容变了 → 一定重生成（这就是「覆盖」的落点）
    prev_base = str(prev.get("base") or "")
    try:
        data = summarize(cumulative_text, meta or "")
    except Exception as e:
        # ★ 摘要失败 → 转写结果照样有效，只是这版纪要没生成。
        #   base 先用一个稳定兜底名，保证「文件/标题」不会每次都变。
        base = prev_base or doc_basename(
            {"title": "实时会议纪要", "meta_date": time.strftime("%Y-%m-%d")})
        return base, "", "摘要生成失败：%s" % str(e)[:200]
    # ★ base 要**稳定**：一旦定下就别再变，否则每版都生成新文件、
    #   旧文件还留在目录里（用户看到一堆同场会的重复纪要）。
    #   LLM 有可能改标题，所以这里优先沿用上一版的 base。
    base = prev_base or doc_basename(data)
    if not base:
        base = doc_basename(data)
    # 标题跟着 base 走（base 形如「日期 会议名」→ 取后半截当标题），
    # 免得每版 LLM 改一次标题，纪要头部就跟着抖。
    if prev_base:
        try:
            data["title"] = prev_base.split(" ", 1)[1] if " " in prev_base \
                else data.get("title") or prev_base
        except Exception:
            pass
    style = styles.get_style(config.get("html_style"))
    data["_style"] = style
    data["_variant"] = _pick_variant(
        None if config.get("auto_variant", True) else 0)
    meta_extra = "实时转写 · %d 段 · 边录边写" % len(
        prev.get("segments") or [])
    data["_meta_extra"] = meta_extra
    html = render.render_minutes(data, cumulative_text, meta_extra,
                                 doc_name=base, style=style,
                                 variant=data["_variant"])
    md = render.render_markdown(data, cumulative_text)
    # ★ 转写文本**先**落盘：save_outputs 会读 .txt 填进结构化数据，
    #   顺序反了会把上一版的旧文本写进 payload。
    try:
        outdir = config.ensure_output_dir()
        with open(os.path.join(outdir, base + ".txt"), "w", encoding="utf-8") as f:
            f.write(cumulative_text)
    except Exception:
        pass
    data["_transcript_text"] = cumulative_text
    save_outputs(data, html, md, base)
    # 旧 base 的 .txt 也清一下，避免同一场会留下过期文件
    try:
        old_base = str(prev.get("base") or "")
        if old_base and old_base != base:
            op = os.path.join(config.ensure_output_dir(), old_base + ".txt")
            if os.path.exists(op) and old_base.startswith(str(prev.get("meta_date") or "")):
                os.remove(op)
    except Exception:
        pass
    # 记下 base + 上次重生成时间 + 内容哈希（供下次「内容没变就复用」判断）
    try:
        store.live_set_base(rid, base)
        st = store._load_live_state()
        with store._LIVE_LOCK:
            st[rid]["minutes_at"] = now
            st[rid]["minutes_hash"] = text_hash
            store._save_live_state(st)
    except Exception:
        pass
    return base, html, ""


# ---------------------------------------------------------------------------
# HTTP Handler
# ---------------------------------------------------------------------------
class Handler(BaseHTTPRequestHandler):
    server_version = "MeetingRecorder/2.0"

    def handle_one_request(self):
        """浏览器关页面 / 刷新时连接会被重置 —— 这是正常现象，不该打一屏栈。"""
        try:
            BaseHTTPRequestHandler.handle_one_request(self)
        except (ConnectionResetError, BrokenPipeError, ConnectionAbortedError):
            self.close_connection = True
    protocol_version = "HTTP/1.1"

    def log_message(self, fmt, *args):
        sys.stderr.write("[recorder] %s\n" % (fmt % args))

    # ---- 响应 ----
    def _cors(self):
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Content-Type")

    def _send_bytes(self, body, ctype, status=200, extra=None):
        try:
            self.send_response(status)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(body)))
            self._cors()
            for k, v in (extra or {}).items():
                self.send_header(k, v)
            self.end_headers()
            self.wfile.write(body)
        except (BrokenPipeError, ConnectionResetError):
            # 前端已断开（用户切页/刷新/等太久）：结果已落盘，不必报错
            self.close_connection = True

    def _send_json(self, obj, status=200):
        self._send_bytes(json.dumps(obj, ensure_ascii=False).encode("utf-8"),
                         "application/json; charset=utf-8", status)

    # ---- 静态资源（v5 视觉层：css / js / 背景大图） ----
    _STATIC_ROOTS = ("/assets", "/static")
    _MIME = {
        ".css": "text/css; charset=utf-8",
        ".js": "application/javascript; charset=utf-8",
        ".jpg": "image/jpeg", ".jpeg": "image/jpeg",
        ".png": "image/png", ".webp": "image/webp",
        ".svg": "image/svg+xml", ".ico": "image/x-icon",
    }

    def _serve_static(self, path):
        """从模块的 web/ 目录提供静态文件。找不到就返回 False。"""
        root = os.path.realpath(os.path.join(BASE_DIR, "web"))
        if path in ("/v5-core.css", "/v5-flat.css", "/v5-runtime.js",
                    "/v5-tokens.css", "/v5-themes.css", "/v5-theme.js",
                    # ★ v5-icons.js：iconSvg 的来源。缺了它 →
                    #   v5-theme.js 填不出 SVG → 右上角主题按钮全空。
                    "/v5-icons.js",
                    # ★ 2026-12-07 页面粒子背景引擎（8 种效果 + 关闭）
                    "/v5-particles.js",
                    # ★ 2026-12-05 统一动效层（进度条纹 / 按下涟漪 / 状态脉冲）
                    "/v5-motion.css", "/v5-motion.js",
                    "/v5-motion-boot.js"):
            rel = path.lstrip("/")
        else:
            hit = False
            for prefix in self._STATIC_ROOTS:
                if path.startswith(prefix + "/"):
                    rel = path.lstrip("/")
                    hit = True
                    break
            if not hit:
                return False
        # 防目录穿越
        full = os.path.realpath(os.path.join(root, rel))
        if not full.startswith(root + os.sep):
            return False
        if not os.path.isfile(full):
            return False
        ext = os.path.splitext(full)[1].lower()
        ctype = self._MIME.get(ext, "application/octet-stream")
        with open(full, "rb") as f:
            self._send_bytes(f.read(), ctype)
        return True

    def _read_body(self):
        length = int(self.headers.get("Content-Length") or 0)
        return self.rfile.read(length) if length > 0 else b""

    def _json_body(self):
        raw = self._read_body()
        try:
            return json.loads(raw.decode("utf-8") or "{}")
        except Exception:
            return {}

    def do_OPTIONS(self):
        self.send_response(204)
        self._cors()
        self.send_header("Content-Length", "0")
        self.end_headers()

    # ---- GET ----
    def do_GET(self):
        u = urlparse(self.path)
        path, qs = u.path, parse_qs(u.query)
        try:
            if path in ("/", "/index.html"):
                with open(os.path.join(BASE_DIR, "index.html"), "rb") as f:
                    self._send_bytes(f.read(), "text/html; charset=utf-8")
            elif path in ("/v5-core.css", "/v5-flat.css", "/v5-runtime.js",
                          "/v5-tokens.css", "/v5-themes.css",
                          "/v5-theme.js", "/v5-icons.js",
                          # ★ 2026-12-07 页面粒子背景引擎（8 种效果 + 关闭）
                          "/v5-particles.js",
                          "/v5-motion.css", "/v5-motion.js",
                          "/v5-motion-boot.js") or \
                    path.startswith("/assets/") or path.startswith("/static/"):
                # v5 视觉层静态资源
                if self._serve_static(path):
                    return
                self._send_bytes(b"not found", "text/plain; charset=utf-8", 404)
            elif path == "/api/status":
                # ★ 工作台统一状态接口：工作台用它判断「服务是否 running」
                self._send_json(module_status())
            elif path == "/health":
                # 健康检查别名（注册表 health 字段可能指向这里）
                self._send_json(module_status())
            elif path == "/api/speakers":
                # 声纹库：列出已登记的说话人
                people = voiceprint.list_people()
                names = [p["name"] for p in people]
                # 合并设置里配置的常用人名（还没录过声纹的）
                extra = [n.strip() for n in
                         (config.get("speaker_names") or "").replace("，", ",").split(",")
                         if n.strip() and n.strip() not in names]
                self._send_json({"ok": True, "people": people, "extra": extra})
            elif path == "/api/live/status":
                rid = (qs.get("recording_id") or [""])[0].strip()
                if not rid:
                    self._send_json({"ok": False, "error": "缺少 recording_id"}, 400)
                    return
                view = _live_state_view(rid)
                if not view:
                    self._send_json({"ok": True, "recording_id": rid,
                                     "segments": [], "total_text": "",
                                     "version": 0, "base": "",
                                     "updated_at": 0, "exists": False})
                    return
                view["ok"] = True
                view["exists"] = True
                # 带上已生成的纪要 HTML（前端可直接换新预览）
                if view.get("base"):
                    try:
                        hp = os.path.join(config.ensure_output_dir(),
                                          view["base"] + ".html")
                        if os.path.exists(hp):
                            with open(hp, "r", encoding="utf-8") as f:
                                view["html"] = f.read()
                    except Exception:
                        pass
                self._send_json(view)
            elif path == "/api/live/list":
                self._send_json({"ok": True,
                                 "items": store.live_list()[:50]})
            elif path == "/api/progress":
                p = get_progress()
                if p.get("started"):
                    p["elapsed"] = round(time.time() - p["started"], 1)
                self._send_json(p)
            elif path == "/api/state":
                # ★ 右上角状态点要**真实**反映当前配置，所以这里要给出
                #   「工作台统一模型层通不通 / 当前型号 / 本地大模型通不通」。
                #   以前这三个状态是页面上写死的 ok，用户看到的和实际不符。
                _hub_ok = False
                _hub_model = ""
                try:
                    _hh = hub_ai.hub_health()
                    # warming/pending 表示「探测中」，不算坏
                    _hub_ok = bool(_hh.get("ok")) and (
                        _hh.get("source") not in (None, "none"))
                    _hub_model = hub_ai.current_model_fast() or ""
                except Exception:
                    _hub_ok = False
                _local_llm = []
                try:
                    _local_llm = list_local_models()
                except Exception:
                    _local_llm = []
                self._send_json({
                    "ok": True,
                    "config": config.load(),
                    "env": {
                        "port": PORT,
                        "minimax_available": bool(config.minimax_key()),
                        "ffmpeg": bool(FFMPEG),
                        "ima_available": ima_client.available(),
                        "chrome": bool(find_chrome()),
                        "output_dir": config.ensure_output_dir(),
                        "python": sys.version.split()[0],
                        # ★ 新增：工作台统一模型层状态
                        "hub_ai_available": _hub_ok,
                        "hub_model": _hub_model,
                        "local_llm_available": bool(_local_llm),
                        "local_llm_models": _local_llm[:20],
                    },
                    "local_models_installed": _safe_installed_models(),
                })
            elif path == "/api/models":
                # ★ 本地信息与云端信息必须解耦：
                #   云端模型查询失败（网络/额度）时，不能把本地模型列表一起搞没 ——
                #   之前就是这里抛异常 → 整个接口 500 → 前端 m={} →
                #   本地语音模型显示"未安装"、本地大模型显示"未连接"。
                whisper = []
                try:
                    whisper = installed_local_models()
                except Exception:
                    whisper = []
                lids = []
                try:
                    lids = list_local_models()
                except Exception:
                    lids = []
                self._send_json({
                    "ok": True,
                    "local_ids": lids,
                    "cloud_ids": list_cloud_models(),
                    "whisper_installed": whisper,
                })
            elif path == "/api/demo":
                sty = (qs.get("style") or [""])[0]
                res = demo_result(sty or None)
                if not sty:
                    res["is_demo"] = True
                self._send_json(res)
            elif path == "/api/ima/kbs":
                self._send_json({"ok": True, "kbs": ima_client.list_kbs()})
            elif path == "/api/export/png":
                # 直接下载长图（demo 或已生成文件）
                base = (qs.get("base") or [""])[0]
                src = (qs.get("src") or [""])[0]
                sty = (qs.get("style") or [""])[0]
                if src == "demo":
                    html = demo_result(sty or None)["html"]
                    name = "示例纪要"
                else:
                    hp = os.path.join(config.ensure_output_dir(), base + ".html")
                    if not os.path.exists(hp):
                        self._send_json({"ok": False, "error": "找不到纪要文件：%s" % hp}, 404)
                        return
                    with open(hp, encoding="utf-8") as f:
                        html = f.read()
                    name = base
                png = os.path.join(WORK_DIR, _safe_name(name) + ".png")
                html_to_png(html, png)
                with open(png, "rb") as f:
                    body = f.read()
                self._send_bytes(body, "image/png", extra={
                    "Content-Disposition": "attachment; filename*=UTF-8''%s"
                    % urllib.parse.quote(_safe_name(name) + ".png")})
            elif path == "/api/export/md":
                base = (qs.get("base") or [""])[0]
                src = (qs.get("src") or [""])[0]
                mp = os.path.join(config.ensure_output_dir(), base + ".md")
                if src == "demo" or not base:
                    r = demo_result()
                    base = r["base"]
                    body = r["markdown"].encode("utf-8")
                    mp = os.path.join(config.ensure_output_dir(), base + ".md")
                    try:
                        with open(mp, "wb") as f:
                            f.write(body)
                    except Exception:
                        pass
                elif not os.path.exists(mp):
                    self._send_json({"ok": False, "error": "找不到纪要文件：%s" % mp}, 404)
                    return
                else:
                    with open(mp, "rb") as f:
                        body = f.read()
                self._send_bytes(body, "text/markdown; charset=utf-8", extra={
                    "Content-Disposition": "attachment; filename*=UTF-8''%s"
                    % urllib.parse.quote(base + ".md")})
            elif path == "/api/audio":
                # 下载/试听已归档的原始录音（成功/失败都在）
                # inline=1 → 浏览器内播放；默认 → 下载
                ap = _safe_audio_path((qs.get("path") or [""])[0])
                if not ap:
                    self._send_json({"ok": False, "error": "录音文件不存在或路径越权"}, 404)
                    return
                with open(ap, "rb") as f:
                    body = f.read()
                ext = os.path.splitext(ap)[1].lower()
                ctype = {".webm": "audio/webm", ".m4a": "audio/mp4",
                         ".wav": "audio/wav", ".mp3": "audio/mpeg",
                         ".aiff": "audio/aiff", ".ogg": "audio/ogg",
                         ".flac": "audio/flac", ".aac": "audio/aac"
                         }.get(ext, "application/octet-stream")
                disp = "inline" if (qs.get("inline") or [""])[0] == "1" else "attachment"
                self._send_bytes(body, ctype, extra={
                    "Content-Disposition": "%s; filename*=UTF-8''%s"
                    % (disp, urllib.parse.quote(os.path.basename(ap)))})
            elif path == "/api/voiceprint/engine":
                # 声纹引擎状态（前端显示用）
                eng = voiceprint.active_engine()
                self._send_json({
                    "ok": True,
                    "engine": eng,
                    "model_present": os.path.isfile(spk_embed.MODEL_PATH),
                    "model_size": (os.path.getsize(spk_embed.MODEL_PATH)
                                   if os.path.isfile(spk_embed.MODEL_PATH) else 0),
                    "dim": voiceprint.engine_dim(eng),
                    "people": len(voiceprint.list_people()),
                })
            elif path == "/api/speakers/segments":
                # 某份纪要的说话人分段（给「标说话人」用）
                base = (qs.get("base") or [""])[0]
                self._send_json({"ok": True, "segments": minutes_segments(base),
                                 "people": voiceprint.list_people(),
                                 "extra": [n.strip() for n in
                                           (config.get("speaker_names") or "")
                                           .replace("，", ",").split(",")
                                           if n.strip()]})
            elif path == "/api/insight/speakers":
                # 核心观点发言人（含声纹推荐）
                base = (qs.get("base") or [""])[0]
                try:
                    self._send_json(speakers_insight(base))
                except Exception as e:
                    self._send_json({"ok": False, "error": str(e)[:200]}, 500)
            elif path == "/api/beautify/meta":
                # ★ 文档美化的能力清单（★ 风格 / 汇报对象 / 输出格式 ★）
                try:
                    self._send_json(beautify.meta())
                except Exception as e:
                    self._send_json({"ok": False, "error": str(e)[:200]}, 500)
            elif path == "/api/chat/actions":
                # AI 对话的快捷指令
                self._send_json({"ok": True, "actions": chat_mod.QUICK_ACTIONS})
            elif path == "/api/asr/install/status":
                # 本地语音模型安装进度（前端轮询用）
                self._send_json({"ok": True, "state": dict(ASR_INSTALL),
                                 "installed": [x.get("name") for x in
                                               _safe_installed_models()]})
            elif path == "/api/doctor":
                # 引擎体检：这台机器能跑什么、推荐怎么配
                try:
                    self._send_json(doctor.check())
                except Exception as e:
                    self._send_json({"ok": False, "error": str(e)[:200]}, 500)
            elif path == "/api/minutes":
                # 纪要库：列出所有已生成的纪要
                inc_trash = (qs.get("include_trash") or ["0"])[0] == "1"
                self._send_json({"ok": True,
                                 "minutes": list_minutes(include_trash=inc_trash),
                                 "output_dir": config.ensure_output_dir()})
            elif path == "/api/recap/import-preview":
                # 外部纪要预览（GET 版：?url=…），★ 不落盘
                url = (qs.get("url") or qs.get("link") or [""])[0].strip()
                if not url:
                    self._send_json({"ok": False, "error": "请先粘贴分享链接"},
                                     400)
                    return
                try:
                    res = recap_import.preview_recap(url)
                except Exception as e:
                    self._send_json({"ok": False,
                                     "error": "解析失败：%s" % str(e)[:200]}, 500)
                    return
                self._send_json(res)
            elif path == "/api/recordings":
                inc_arch = (qs.get("include_archived") or ["1"])[0] != "0"
                inc_trash = (qs.get("include_trash") or ["0"])[0] == "1"
                self._send_json({"ok": True, "recordings": list_recordings(
                    include_archived=inc_arch, include_trash=inc_trash)})
            elif path == "/api/health":
                # 真实探测云端额度与本地模型可用性，避免"选了云端实际跑了本地"的困惑
                self._send_json({"ok": True, "health": probe_health()})
            elif path == "/api/keys":
                # ★ 密钥只归工作台统一 AI 层管（data/.env），模块只读、不落盘。
                keys = config.minimax_keys()
                self._send_json({"ok": True, "n": len(keys),
                                 "key_pool": [_mask_key(k) for k in keys],
                                 "managed_by": "hub",
                                 "env_file": config.env_file_path(),
                                 "env_vars": config.key_env_names()})
            elif path == "/api/ima/sync":
                # 查询自动同步状态：?base=xxx
                base = (qs.get("base") or [""])[0]
                if base:
                    self._send_json({"ok": True, "state": _ima_sync_state(base)})
                else:
                    with IMA_SYNC_LOCK:
                        allst = dict(IMA_SYNC)
                    self._send_json({"ok": True, "states": allst})
            elif path == "/api/dictionary":
                # 词典统计 + 分组明细（设置页展示）
                extra = config.get("dictionary_extra") or {}
                st = dictionary.stats(config.get("custom_dictionary", ""), extra)
                groups = dictionary.all_groups(config.get("custom_dictionary", ""), extra)
                self._send_json({"ok": True, "stats": st, "groups": groups})
            elif path == "/api/dictionary/export":
                # 导出词典 TXT（可直接编辑后导回）
                extra = config.get("dictionary_extra") or {}
                txt = dictionary.export_text(config.get("custom_dictionary", ""), extra)
                body = txt.encode("utf-8")
                self._send_bytes(body, "text/plain; charset=utf-8", extra={
                    "Content-Disposition": "attachment; filename*=UTF-8''%s"
                    % urllib.parse.quote("会议纪要专业词典.txt")})
            elif path == "/api/styles":
                # 版式列表
                self._send_json({"ok": True, "styles": styles.list_styles(),
                                 "current": styles.get_style(config.get("html_style"))})
            elif path == "/api/open":
                target = (qs.get("path") or [""])[0]
                if target and os.path.exists(target):
                    subprocess.Popen(["open", target])
                    self._send_json({"ok": True})
                else:
                    outdir = config.ensure_output_dir()
                    subprocess.Popen(["open", outdir])
                    self._send_json({"ok": True, "opened": outdir})
            elif path == "/favicon.ico":
                self.send_response(204)
                self.send_header("Content-Length", "0")
                self.end_headers()
            else:
                self._send_json({"ok": False, "error": "not found"}, 404)
        except Exception as e:
            self._send_json({"ok": False, "error": str(e)}, 500)

    # ---- POST ----
    def do_POST(self):
        path = urlparse(self.path).path
        try:
            if path == "/api/process":
                self._handle_process()
            elif path == "/api/live/transcribe":
                self._handle_live_transcribe()
            elif path == "/api/save":
                # 「结束录音」后立即存盘：不等生成、不靠内存，关页面/刷新都不会丢
                ctype = self.headers.get("Content-Type", "")
                body = self._read_body()
                fields, files = parse_multipart(body, ctype)
                audio = files.get("audio")
                if not audio:
                    self._send_json({"ok": False, "error": "未收到音频"}, 400)
                    return
                fname, blob = audio
                if len(blob) < 2048:
                    self._send_json({"ok": False, "error": "音频过小，疑似无效"}, 400)
                    return
                ext = os.path.splitext(fname)[1] or ".webm"
                try:
                    p = _archive_audio(blob, ext)
                except Exception as e:
                    self._send_json({"ok": False, "error": "存盘失败：%s" % e}, 500)
                    return
                self._send_json({"ok": True, "audio_path": p, "size": len(blob),
                                 "name": os.path.basename(p)})
            elif path == "/api/config":
                patch = self._json_body()
                cfg = config.save(patch)
                self._send_json({"ok": True, "config": cfg})
            elif path == "/api/restyle":
                # 换风格重渲染（用已存结构化数据，不重跑 LLM）
                body = self._json_body()
                base = _safe_name(body.get("base") or "")
                sty = styles.get_style(body.get("style"))
                try:
                    res = rerender_with_style(base, sty, variant=body.get("variant"))
                except Exception as e:
                    self._send_json({"ok": False, "error": "换风格失败：%s" % str(e)[:200]}, 500)
                    return
                if not res:
                    self._send_json({"ok": False, "error": "找不到该纪要的结构化数据，无法换风格"}, 404)
                    return
                self._send_json(res)
            elif path == "/api/dictionary/import":
                # 导入词典 TXT：按分组合并进用户词典
                body = self._read_body()
                ctype = self.headers.get("Content-Type", "")
                fields, files = parse_multipart(body, ctype)
                raw = (fields.get("text") or "")
                fname = ""
                if files.get("file"):
                    fname, blob = files["file"]
                    raw = blob.decode("utf-8", "ignore")
                if not raw.strip():
                    self._send_json({"ok": False, "error": "没有读到词典内容"}, 400)
                    return
                try:
                    groups, custom = dictionary.parse_text(raw)
                except Exception as e:
                    self._send_json({"ok": False, "error": "解析失败：%s" % str(e)[:200]}, 400)
                    return
                extra = dictionary.merge_extra(config.get("dictionary_extra") or {}, groups)
                patch = {"dictionary_extra": extra}
                if custom:
                    cur = config.get("custom_dictionary", "")
                    merged = custom_terms_merge(cur, custom)
                    patch["custom_dictionary"] = merged
                cfg = config.save(patch)
                st = dictionary.stats(cfg.get("custom_dictionary", ""),
                                      cfg.get("dictionary_extra") or {})
                self._send_json({"ok": True, "config": cfg, "stats": st,
                                 "imported_groups": len(groups),
                                 "imported_words": sum(len(v) for v in groups.values()),
                                 "imported_custom": len(custom)})
            elif path == "/api/recordings/manage":
                # 录音管理：重命名 / 归档 / 删除 / 恢复
                body = self._json_body()
                try:
                    res = manage_recording(body.get("action") or "",
                                           body.get("path") or "",
                                           body.get("name") or "")
                except Exception as e:
                    self._send_json({"ok": False, "error": str(e)[:200]}, 500)
                    return
                self._send_json(res)
            elif path == "/api/minutes/open":
                # 打开一份已生成的纪要（可同时换版式 / 换排布）
                body = self._json_body()
                base = _safe_name(body.get("base") or "")
                try:
                    res = open_minutes(base, style=body.get("style"),
                                       variant=body.get("variant"))
                except Exception as e:
                    self._send_json({"ok": False, "error": str(e)[:200]}, 500)
                    return
                if not res:
                    self._send_json({"ok": False, "error": "找不到这份纪要"}, 404)
                    return
                self._send_json(res)
            elif path == "/api/minutes/regenerate":
                # 用已存转写重新提炼内容（不重跑 ASR）
                body = self._json_body()
                base = _safe_name(body.get("base") or "")
                if not PROC_LOCK.acquire(blocking=False):
                    self._send_json({"ok": False,
                                     "error": "上一个任务还在处理中，请等它完成再试。"}, 409)
                    return
                try:
                    res = regenerate_minutes(base, style=body.get("style"),
                                             variant=body.get("variant"),
                                             on_progress=lambda st, tx: set_progress(st, tx))
                except Exception as e:
                    self._send_json({"ok": False, "error": str(e)[:300]}, 500)
                    return
                finally:
                    PROC_LOCK.release()
                if not res:
                    self._send_json({"ok": False,
                                     "error": "找不到这份纪要的结构化数据"}, 404)
                    return
                self._send_json(res)
            elif path == "/api/recap/import-preview":
                # 外部纪要预览：抓取 + 解析，★ 不落盘
                #   body: {url}
                body = self._json_body()
                url = str(body.get("url") or body.get("link") or "").strip()
                if not url:
                    self._send_json({"ok": False, "error": "请先粘贴分享链接"},
                                     400)
                    return
                try:
                    res = recap_import.preview_recap(url)
                except Exception as e:
                    self._send_json({"ok": False,
                                     "error": "解析失败：%s" % str(e)[:200]}, 500)
                    return
                self._send_json(res, 200 if res.get("ok") else 200)
            elif path == "/api/recap/import":
                # 外部纪要导入：抓取 → 解析 → 落盘进纪要库
                #   body: {url, style?, selected?}
                body = self._json_body()
                url = str(body.get("url") or body.get("link") or "").strip()
                if not url:
                    self._send_json({"ok": False, "error": "请先粘贴分享链接"},
                                     400)
                    return
                try:
                    res = recap_import.import_recap(
                        url, style=body.get("style"),
                        selected=body.get("selected"))
                except Exception as e:
                    self._send_json({"ok": False,
                                     "error": "导入失败：%s" % str(e)[:200]}, 500)
                    return
                self._send_json(res)
            elif path == "/api/speakers/label":
                body = self._json_body()
                base = _safe_name(body.get("base") or "")
                try:
                    res = label_speakers(base, body.get("labels") or [])
                except Exception as e:
                    self._send_json({"ok": False, "error": str(e)[:200]}, 500)
                    return
                self._send_json(res)
            elif path == "/api/speakers/match":
                # 认领发言人 → 声纹样本入库
                body = self._json_body()
                base = _safe_name(body.get("base") or "")
                try:
                    res = match_speaker(base, body.get("speaker") or "",
                                        body.get("name") or "")
                except Exception as e:
                    self._send_json({"ok": False, "error": str(e)[:200]}, 500)
                    return
                self._send_json(res)
            elif path == "/api/doctor/apply":
                # 按体检推荐写引擎配置（首次启动向导用）
                body = self._json_body()
                plan = str(body.get("plan") or "").strip()
                if not plan:
                    self._send_json({"ok": False, "error": "缺少方案"}, 400)
                    return
                patch = doctor.plan_to_config(plan, body.get("local_model"))
                # Key 也要能一步写好
                key = str(body.get("key") or "").strip()
                if key:
                    # ★ 写进工作台统一密钥文件 data/.env，不再自建模块密钥文件
                    try:
                        config.save_minimax_key_to_env(key)
                    except Exception as e:
                        self._send_json({"ok": False, "error": "Key 保存失败：%s" % e}, 400)
                        return
                cfg = config.save(patch)
                self._send_json({"ok": True, "config": cfg,
                                 "applied": patch,
                                 "key_saved": bool(key)})
            elif path == "/api/insight/extract":
                # 提炼「核心观点发言人」（结果不进纪要文件）
                body = self._json_body()
                base = _safe_name(body.get("base") or "")
                if not PROC_LOCK.acquire(blocking=False):
                    self._send_json({"ok": False,
                                     "error": "上一个任务还在处理中，请等它完成再试。"}, 409)
                    return
                try:
                    res = extract_key_speakers(
                        base, on_progress=lambda st, tx: set_progress(st, tx))
                except Exception as e:
                    self._send_json({"ok": False, "error": str(e)[:300]}, 500)
                    return
                finally:
                    PROC_LOCK.release()
                self._send_json(res)
            elif path == "/api/chat":
                # 与纪要对话（可改纪要）
                body = self._json_body()
                base = _safe_name(body.get("base") or "")
                if not CHAT_LOCK.acquire(blocking=False):
                    self._send_json({"ok": False, "error": "AI 正在思考上一条，请稍候"}, 409)
                    return
                try:
                    res = chat_with_minutes(
                        base, body.get("messages") or [],
                        on_progress=lambda st, tx: set_progress(st, tx))
                except Exception as e:
                    self._send_json({"ok": False, "error": str(e)[:300]}, 500)
                    return
                finally:
                    CHAT_LOCK.release()
                self._send_json(res)
            # ★ ★ ★ 2026-12-10 新增：★ 项目页（关键事项 → 框选 → 同步日历）★★ ★ ★
            elif path == "/api/projects/items":
                # 提取关键事项（★ 只读 meeting_highlights，★ 不重跑 LLM ★）
                body = self._json_body()
                base = _safe_name(body.get("base") or "")
                if not base:
                    self._send_json({"ok": False, "error": "缺少 base"}, 400)
                    return
                try:
                    res = projects.extract_items(
                        base, kinds=body.get("kinds") or None,
                        limit=int(body.get("limit") or 200))
                except Exception as e:
                    self._send_json({"ok": False, "error": str(e)[:300]}, 500)
                    return
                self._send_json(res)
            elif path == "/api/projects/selection":
                # 框选内容 → 结构化事项（★ 纯规则，★ 走 schedule 的现成接口 ★）
                body = self._json_body()
                base = _safe_name(body.get("base") or "")
                texts = body.get("texts") or []
                if isinstance(texts, str):
                    texts = [texts]
                try:
                    res = projects.analyze_selection(base, texts)
                except Exception as e:
                    self._send_json({"ok": False, "error": str(e)[:300]}, 500)
                    return
                self._send_json(res)
            elif path == "/api/projects/sync":
                # ① 同步到个人行程日历  ② 同步到电脑日历 APP
                body = self._json_body()
                base = _safe_name(body.get("base") or "")
                items = body.get("items") or []
                if not isinstance(items, list) or not items:
                    self._send_json({"ok": False, "error": "没有要同步的事项"}, 400)
                    return
                targets = body.get("targets") or ["schedule"]
                if isinstance(targets, str):
                    targets = [targets]
                day = str(body.get("day") or "")[:10]
                cal = str(body.get("calendar") or "工作")
                out = {"ok": True, "targets": targets}
                try:
                    if "schedule" in targets:
                        out["schedule"] = projects.sync_to_schedule(base, items, day)
                    if "calendar" in targets:
                        out["calendar"] = projects.sync_to_system_calendar(
                            base, items, day, cal)
                except Exception as e:
                    self._send_json({"ok": False, "error": str(e)[:300]}, 500)
                    return
                out["ok"] = any((out.get(t) or {}).get("ok")
                                for t in ("schedule", "calendar"))
                self._send_json(out)
            # ★ ★ ★ 2026-12-10 新增：★ 一键导入美化文档（PPT/Word/Excel）★★ ★ ★
            elif path == "/api/beautify/export":
                # 纪要 → 文档美化 → 成品下载（★ 转发调用 docbeautify ★）
                body = self._json_body()
                base = _safe_name(body.get("base") or "")
                fmt = str(body.get("out_format") or "pptx").strip().lower()
                if fmt not in ("pptx", "docx", "xlsx", "html"):
                    self._send_json({"ok": False,
                                     "error": "只支持 pptx / docx / xlsx / html"}, 400)
                    return
                # ★ 内容：★ 优先用纪要落盘的 .md，★ 没有就用 _meta 里的数据现生成 ★
                md = ""
                title = base
                mp = os.path.join(config.ensure_output_dir(), base + ".md")
                if os.path.exists(mp):
                    try:
                        with open(mp, "r", encoding="utf-8") as f:
                            md = f.read()
                    except Exception:
                        md = ""
                if not md:
                    # ★ 没有 .md ⇒ ★ 从 _meta 的结构化数据现生成 Markdown ★ ★ ★
                    try:
                        data = _load_payload(base)
                        if data:
                            md = render.render_markdown(data, "")
                            title = str(data.get("title") or base)
                    except Exception:
                        md = ""
                if not md.strip():
                    self._send_json({"ok": False,
                                     "error": "找不到这场纪要的内容"}, 404)
                    return
                try:
                    res = beautify.beautify(
                        md, title=title,
                        style_key=str(body.get("style_key") or "business"),
                        audience=str(body.get("audience") or "leader"),
                        out_format=fmt,
                        anti_ai=bool(body.get("anti_ai", True)),
                        settings=body.get("settings") or None)
                except Exception as e:
                    self._send_json({"ok": False, "error": str(e)[:300]}, 500)
                    return
                if not res.get("ok"):
                    self._send_json({"ok": False,
                                     "error": res.get("error") or "导出失败"}, 500)
                    return
                # ★ 直接把成品二进制回给浏览器，★ ★ ★
                # ★ 前端不用再跨端口去 8924 拿文件 ★ ★ ★
                fname = res.get("filename") or ("会议纪要.%s" % fmt)
                ctype = res.get("content_type") or "application/octet-stream"
                if fmt == "html":
                    ctype = "text/html; charset=utf-8"
                self._send_bytes(res.get("content") or b"", ctype, extra={
                    "Content-Disposition": "attachment; filename*=UTF-8''%s"
                    % urllib.parse.quote(fname),
                    "X-Doc-Task-Id": str(res.get("task_id") or ""),
                })
            elif path == "/api/minutes/flags":
                body = self._json_body()
                try:
                    res = set_minute_flags(body.get("base") or "",
                                           star=body.get("star"),
                                           pin=body.get("pin"),
                                           tags=body.get("tags"),
                                           note=body.get("note"))
                except Exception as e:
                    self._send_json({"ok": False, "error": str(e)[:200]}, 500)
                    return
                self._send_json(res)
            elif path == "/api/minutes/manage":
                # 纪要管理：删除 / 恢复
                body = self._json_body()
                try:
                    res = manage_minutes(body.get("action") or "", body.get("base") or "")
                except Exception as e:
                    self._send_json({"ok": False, "error": str(e)[:200]}, 500)
                    return
                self._send_json(res)
            elif path == "/api/save_html":
                # 保存用户在预览里微调过的 HTML → 落盘 + 自动同步 ima
                body = self._json_body()
                base = _safe_name(body.get("base") or "")
                html = body.get("html") or ""
                if not base:
                    self._send_json({"ok": False, "error": "缺少纪要名称"}, 400)
                    return
                if not html.strip():
                    self._send_json({"ok": False, "error": "内容为空"}, 400)
                    return
                try:
                    res = save_edited_html(base, html)
                except Exception as e:
                    self._send_json({"ok": False, "error": str(e)[:200]}, 500)
                    return
                self._send_json(res)
            elif path == "/api/keys":
                if self.command == "POST":
                    # ★ 模块不再自建密钥文件：Key 写进工作台统一密钥文件 data/.env
                    body = self._json_body()
                    raw = body.get("keys")
                    if isinstance(raw, str):
                        raw = [x for x in re.split(r"[\s,，;；]+", raw) if x]
                    if not isinstance(raw, list):
                        self._send_json({"ok": False, "error": "keys 必须是数组或文本"}, 400)
                        return
                    new_keys = [k for k in raw if isinstance(k, str)
                                and k.strip().startswith("sk-")
                                and len(k.strip()) > 30 and "…" not in k and "..." not in k]
                    if not new_keys:
                        self._send_json({"ok": False, "error":
                                         "没有新 Key（框内是脱敏值）。粘贴完整 Key 再保存。",
                                         "n": len(config.minimax_keys()),
                                         "key_pool": [_mask_key(k) for k in config.minimax_keys()]}, 400)
                        return
                    saved = 0
                    for k in new_keys:
                        try:
                            if config.save_minimax_key_to_env(k.strip()):
                                saved += 1
                        except Exception as e:
                            self._send_json({"ok": False, "error": str(e)[:200]}, 400)
                            return
                    keys = config.minimax_keys()
                    self._send_json({"ok": True, "saved": saved, "n": len(keys),
                                     "key_pool": [_mask_key(k) for k in keys],
                                     "managed_by": "hub",
                                     "env_file": config.env_file_path()})
                else:
                    keys = config.minimax_keys()
                    self._send_json({"ok": True, "n": len(keys),
                                     "key_pool": [_mask_key(k) for k in keys],
                                     "managed_by": "hub",
                                     "env_file": config.env_file_path(),
                                     "env_vars": config.key_env_names()})
            elif path == "/api/ima/push":
                body = self._json_body()
                base = body.get("base") or ""
                md = body.get("markdown") or body.get("md") or ""
                title = body.get("title") or base or "会议纪要"
                kb = body.get("kb_id") or config.get("ima_kb_id")
                if not md.strip() and base:
                    p0 = os.path.join(config.ensure_output_dir(), base + ".md")
                    if os.path.exists(p0):
                        with open(p0, encoding="utf-8") as f:
                            md = f.read()
                if not md.strip():
                    self._send_json({"ok": False, "error": "内容为空"}, 400)
                    return
                # 直接上传 .md 文件入库（不写笔记）
                local_path = ""
                if base:
                    p = os.path.join(config.ensure_output_dir(), base + ".md")
                    if os.path.exists(p):
                        local_path = p
                res = ima_client.upload_md(title, md, kb, local_path=local_path or None)
                self._send_json({"ok": True, "result": res})
            elif path == "/api/retry":
                # 用已归档的录音重跑（转写走缓存，只重做 LLM+渲染），不必重录
                body = self._json_body()
                apath = _safe_audio_path(body.get("audio_path") or "")
                if not apath:
                    self._send_json({"ok": False, "error": "找不到可重试的录音文件"}, 400)
                    return
                with open(apath, "rb") as f:
                    blob = f.read()
                meta = (body.get("meta") or "").strip()

                set_progress("start", "重试中…", 5)
                PROGRESS["started"] = time.time()
                PROGRESS["base"] = ""
                PROGRESS["error"] = ""

                def _on_prog2(stage, text):
                    pct_map = {"audio": 18, "asr": 45, "speaker": 55, "llm": 72,
                               "render": 90, "save": 96}
                    set_progress(stage, text, pct_map.get(stage))

                try:
                    marks = body.get("speaker_marks") or None
                    res = process_audio(os.path.basename(apath), blob, meta,
                                        on_progress=_on_prog2, audio_path=apath,
                                        speaker_marks=marks)
                    PROGRESS["base"] = res.get("base", "")
                    set_progress("done", "完成", 100)
                    self._send_json(res)
                except QuotaError as e:
                    set_progress("error", str(e)[:200], 0)
                    PROGRESS["error"] = str(e)
                    self._send_json({"ok": False, "error": str(e), "quota": True,
                                     "audio_path": apath, "retryable": True})
                except BusyError as e:
                    set_progress("error", str(e), 0)
                    self._send_json({"ok": False, "error": str(e), "busy": True})
                except Exception as e:
                    set_progress("error", str(e)[:200], 0)
                    PROGRESS["error"] = str(e)
                    self._send_json({"ok": False, "error": str(e),
                                     "audio_path": apath, "retryable": True})
            elif path == "/api/asr/warm":
                # 预热本地模型（避免首次转写等待）
                name = self._json_body().get("model") or config.get("asr_local_model") or "small"
                _get_whisper(name, config.get("asr_local_compute") or "auto")
                self._send_json({"ok": True, "model": name})
            elif path == "/api/speakers/forget":
                # 删除某人的声纹
                body = self._json_body()
                nm = (body.get("name") or "").strip()
                ok = voiceprint.forget(nm) if nm else False
                self._send_json({"ok": ok, "name": nm})
            elif path == "/api/voiceprint/model/download":
                # 下载说话人嵌入模型（25MB，走 hf-mirror 镜像）
                try:
                    ok = spk_embed.download_model()
                except Exception as e:
                    self._send_json({"ok": False, "error": str(e)[:200]}, 500)
                    return
                if not ok:
                    self._send_json({"ok": False,
                                     "error": "下载失败，请检查网络（hf-mirror 直连）"}, 500)
                    return
                # 装好后立刻启用（清掉 ONNX 会话缓存，下次调用重新加载）
                try:
                    spk_embed.reload()
                except Exception:
                    pass
                self._send_json({"ok": True, "engine": voiceprint.active_engine()})
            elif path == "/api/voiceprint/create":
                # 新建声纹档案（先登记人，样本可以后补）
                body = self._json_body()
                try:
                    res = voiceprint.create(body.get("name") or "",
                                            body.get("note") or "",
                                            meta={"src": body.get("src") or "manual"})
                except Exception as e:
                    self._send_json({"ok": False, "error": str(e)[:200]}, 500)
                    return
                self._send_json(res)
            elif path == "/api/voiceprint/enroll":
                # ★ 录入声纹样本：上传一段音频（现场录的 / 选历史录音片段）
                body = self._read_body()
                ctype = self.headers.get("Content-Type", "")
                fields, files = parse_multipart(body, ctype)
                name = (fields.get("name") or "").strip()
                note = (fields.get("note") or "").strip()
                audio = files.get("audio")
                if not name:
                    self._send_json({"ok": False, "error": "缺少姓名"}, 400)
                    return
                if not audio:
                    self._send_json({"ok": False, "error": "未收到音频"}, 400)
                    return
                fname, blob = audio
                if len(blob) < 2048:
                    self._send_json({"ok": False,
                                     "error": "音频太小（%d 字节），至少录 3 秒以上"
                                              % len(blob)}, 400)
                    return
                ext = os.path.splitext(fname)[1] or ".webm"
                if ext.lower() not in AUDIO_EXTS:
                    ext = ".webm"
                # ★ 临时文件名必须带 uuid —— 用秒级时间戳会在同一秒的两个请求里撞名，
                #   而音频解码有缓存（路径+mtime秒+大小）→ 第二个请求会读到第一个的缓存。
                tmp = os.path.join(WORK_DIR, "vp_%s%s" % (uuid.uuid4().hex[:10], ext))
                os.makedirs(WORK_DIR, exist_ok=True)
                try:
                    with open(tmp, "wb") as f:
                        f.write(blob)
                    arr = _decode_audio_or_none(tmp)
                except Exception as e:
                    arr = None
                    err = str(e)[:150]
                finally:
                    try:
                        os.remove(tmp)
                    except Exception:
                        pass
                if arr is None:
                    self._send_json({"ok": False,
                                     "error": "音频解码失败（格式不支持？）"}, 400)
                    return
                try:
                    res = voiceprint.enroll(name, arr, meta={"src": "enroll"})
                except Exception as e:
                    self._send_json({"ok": False, "error": str(e)[:200]}, 500)
                    return
                if not res.get("ok"):
                    self._send_json(res, 400)
                    return
                if note:
                    voiceprint.create(name, note)
                res["library"] = voiceprint.list_people()
                self._send_json(res)
            elif path == "/api/voiceprint/from_recording":
                # 从已有录音里取一段（start~end 秒）录成某个人的声纹样本
                body = self._json_body()
                name = (body.get("name") or "").strip()
                path = body.get("path") or ""
                speaker = str(body.get("speaker") or "").strip()
                try:
                    st = float(body.get("start") or 0)
                    en = float(body.get("end") or 0)
                except Exception:
                    st, en = 0, 0
                if not name:
                    self._send_json({"ok": False, "error": "缺少姓名"}, 400)
                    return
                ap = _safe_audio_path(path)
                if not ap or not os.path.isfile(ap):
                    self._send_json({"ok": False, "error": "录音文件不可用"}, 400)
                    return
                arr = _decode_audio_or_none(ap)
                if arr is None:
                    self._send_json({"ok": False, "error": "音频解码失败"}, 400)
                    return
                eng = voiceprint.active_engine()
                if speaker:
                    # ★ 指定说话人 → 只取他本人的发言（跳过间隙里的别人）→ 库是干净的
                    base = _safe_name(body.get("base") or
                                      os.path.splitext(os.path.basename(ap))[0])
                    payload = _load_payload(base) or {}
                    segs = [s for s in (payload.get("_segments") or [])
                            if str(s.get("speaker") or "").strip() == speaker]
                    if not segs:
                        self._send_json({"ok": False,
                                         "error": "找不到「%s」的分段，"
                                                  "请改用「按纪要说话人录入」" % speaker}, 400)
                        return
                    vecs = speaker_track.vectors_for_speaker(arr, segs, speaker)
                    if not vecs:
                        self._send_json({"ok": False, "error": "没能提取到声纹样本"}, 400)
                        return
                    before = len((voiceprint.load(name) or {}).get("vectors") or [])
                    d = voiceprint.save(name, vecs,
                                        meta={"src": "enroll", "file": os.path.basename(ap)},
                                        engine=eng)
                    res = {"ok": True, "name": name, "samples": len(vecs),
                           "total": len(d.get("vectors") or []),
                           "added": len(vecs), "before": before,
                           "engine": eng, "radius": d.get("radius", 0),
                           "library": voiceprint.list_people()}
                    self._send_json(res)
                    return
                if en > st:
                    a = int(st * 16000)
                    b = int(en * 16000)
                    arr = arr[max(0, a):max(0, b)]
                try:
                    res = voiceprint.enroll(name, arr,
                                            meta={"src": "enroll", "file": os.path.basename(ap)})
                except Exception as e:
                    self._send_json({"ok": False, "error": str(e)[:200]}, 500)
                    return
                if not res.get("ok"):
                    self._send_json(res, 400)
                    return
                res["library"] = voiceprint.list_people()
                self._send_json(res)
            elif path == "/api/voiceprint/from_minutes":
                # ★ 精确录入：从某份纪要的说话人分段里取样（推荐路径）
                #   一段录音往往含好几个人；按时间段盲切会把不同人的声音混进同一个库。
                #   走纪要的分段就天然知道「这几秒是谁在说」→ 样本绝对干净。
                body = self._json_body()
                base = _safe_name(body.get("base") or "")
                speaker = str(body.get("speaker") or "").strip()
                name = str(body.get("name") or "").strip()
                if not base or not speaker or not name:
                    self._send_json({"ok": False, "error": "缺少纪要 / 发言人 / 姓名"}, 400)
                    return
                payload = _load_payload(base)
                if not payload:
                    self._send_json({"ok": False, "error": "找不到这份纪要"}, 404)
                    return
                segs = list(payload.get("_segments") or [])
                mine = [s for s in segs
                        if str(s.get("speaker") or "").strip() == speaker]
                if not mine:
                    self._send_json({"ok": False,
                                     "error": "这份纪要里没有「%s」的分段" % speaker}, 400)
                    return
                vecs = []
                ap = _find_audio(base)
                arr = _decode_audio_or_none(ap) if ap else None
                if arr is not None:
                    vecs = speaker_track.vectors_for_speaker(arr, mine, speaker)
                if not vecs:
                    # 原始录音不在了 → 退回到待认领池
                    pkeys = payload.get("_pending_keys") or {}
                    key = pkeys.get(speaker)
                    if key:
                        vecs = voiceprint.load_pending(key) or []
                if not vecs:
                    self._send_json({"ok": False,
                                     "error": "找不到原始录音，无法提取样本"}, 400)
                    return
                voiceprint.save(name, vecs, meta={"src": "enroll", "base": base},
                                engine=voiceprint.active_engine())
                res = {"ok": True, "name": name, "samples": len(vecs),
                       "library": voiceprint.list_people(),
                       "sentences": len(mine)}
                self._send_json(res)
            elif path == "/api/voiceprint/test":
                # 录完立刻自测：这段声音像不像库里某个人
                body = self._read_body()
                ctype = self.headers.get("Content-Type", "")
                fields, files = parse_multipart(body, ctype)
                audio = files.get("audio")
                if not audio:
                    self._send_json({"ok": False, "error": "未收到音频"}, 400)
                    return
                fname, blob = audio
                ext = os.path.splitext(fname)[1] or ".webm"
                if ext.lower() not in AUDIO_EXTS:
                    ext = ".webm"
                tmp = os.path.join(WORK_DIR, "vpt_%s%s" % (uuid.uuid4().hex[:10], ext))
                os.makedirs(WORK_DIR, exist_ok=True)
                try:
                    with open(tmp, "wb") as f:
                        f.write(blob)
                    arr = _decode_audio_or_none(tmp)
                except Exception:
                    arr = None
                finally:
                    try:
                        os.remove(tmp)
                    except Exception:
                        pass
                if arr is None:
                    self._send_json({"ok": False, "error": "音频解码失败"}, 400)
                    return
                try:
                    res = voiceprint.test_match(arr)
                except Exception as e:
                    self._send_json({"ok": False, "error": str(e)[:200]}, 500)
                    return
                self._send_json(res)
            elif path == "/api/voiceprint/update":
                # 改备注 / 改名
                body = self._json_body()
                old = (body.get("name") or "").strip()
                new = (body.get("new_name") or "").strip()
                note = body.get("note")
                if not old:
                    self._send_json({"ok": False, "error": "缺少姓名"}, 400)
                    return
                if new and new != old:
                    d = voiceprint.load(old)
                    if not d:
                        self._send_json({"ok": False, "error": "找不到这个人"}, 404)
                        return
                    if voiceprint.load(new):
                        self._send_json({"ok": False, "error": "「%s」已经在库里了" % new}, 400)
                        return
                    d["name"] = new
                    d["updated"] = int(time.time())
                    with open(voiceprint._path(new), "w", encoding="utf-8") as f:
                        json.dump(d, f, ensure_ascii=False)
                    voiceprint.forget(old)
                    old = new
                if note is not None:
                    voiceprint.create(old, str(note))
                self._send_json({"ok": True, "name": old,
                                 "library": voiceprint.list_people()})
            elif path == "/api/asr/install/status":
                # 安装进度（下载几个 G，得有进度条）
                self._send_json({"ok": True, "state": dict(ASR_INSTALL),
                                 "installed": [x.get("name") for x in
                                               _safe_installed_models()]})
            elif path == "/api/asr/install":
                # 下载安装本地 Whisper 模型（走镜像源，避免直连 HF 不通）
                body = self._json_body()
                name = (body.get("model") or "").strip()
                if name not in ("tiny", "base", "small", "medium", "large-v3", "large"):
                    self._send_json({"ok": False, "error": "不支持的模型：%s" % name}, 400)
                    return
                if ASR_INSTALL.get("running"):
                    self._send_json({"ok": False, "error": "已有安装任务在进行中"}, 409)
                    return
                # 已经在磁盘上了 → 直接整理目录即可，不用重下
                have = [x.get("name") for x in _safe_installed_models()]
                if name in have:
                    _normalize_model_dir(name)
                    self._send_json({"ok": True, "model": name, "already": True,
                                     "installed": [x.get("name") for x in
                                                   _safe_installed_models()]})
                    return
                # 下载要几分钟 → 放后台，前端轮询进度
                ASR_INSTALL.update({"running": True, "step": "准备中…", "pct": 3,
                                    "error": "", "model": name})
                t = threading.Thread(target=_install_asr_model, args=(name,),
                                     daemon=True, name="asr-install")
                t.start()
                self._send_json({"ok": True, "model": name, "started": True})
            else:
                self._send_json({"ok": False, "error": "not found"}, 404)
        except Exception as e:
            self._send_json({"ok": False, "error": str(e)}, 500)

    def _handle_live_transcribe(self):
        """★ 边录边转写：收一段音频 → 转写 → 覆盖式合并 → 重生成纪要。"""
        body = self._read_body()
        ctype = self.headers.get("Content-Type", "")
        fields, files = parse_multipart(body, ctype)
        rid = (fields.get("recording_id") or "").strip()
        if not rid:
            self._send_json({"ok": False, "error": "缺少 recording_id"}, 400)
            return
        try:
            idx = int((fields.get("chunk_index") or "0").strip() or 0)
        except Exception:
            idx = 0
        audio = files.get("audio")
        if not audio:
            self._send_json({"ok": False, "error": "未收到音频（字段名应为 audio）"}, 400)
            return
        fname, blob = audio
        meta = (fields.get("meta") or "").strip()
        res = live_transcribe(rid, idx, blob, fname=fname, meta=meta)
        self._send_json(res, 200 if res.get("ok") else 500)

    def _handle_process(self):
        body = self._read_body()
        ctype = self.headers.get("Content-Type", "")
        fields, files = parse_multipart(body, ctype)
        audio = files.get("audio")
        if not audio:
            self._send_json({"ok": False, "error": "未收到音频（字段名应为 audio）"})
            return
        fname, blob = audio
        if len(blob) < 2048:
            self._send_json({"ok": False, "error": "音频过小，疑似无效"})
            return
        meta = (fields.get("meta") or "").strip()
        # 允许本次请求临时覆盖（前端一般不改，走设置页）
        for k in ("asr_provider", "llm_provider", "llm_cloud_model", "llm_local_model",
                  "asr_local_model"):
            v = (fields.get(k) or "").strip()
            if v:
                config.save({k: v})

        set_progress("start", "开始处理…", 5)
        PROGRESS["started"] = time.time()
        PROGRESS["base"] = ""
        PROGRESS["error"] = ""

        def _on_prog(stage, text):
            pct_map = {"audio": 18, "asr": 45, "speaker": 55, "llm": 72,
                               "render": 90, "save": 96}
            set_progress(stage, text, pct_map.get(stage))

        # 先归档录音：后面无论成功失败，用户的原始录音都在
        # 若前端「结束录音」时已存过（字段 audio_saved），校验一致后直接复用
        ext = os.path.splitext(fname)[1] or ".webm"
        saved = (fields.get("audio_saved") or "").strip()
        try:
            audio_path = _archive_audio(blob, ext, reuse_path=saved)
        except Exception:
            audio_path = _safe_audio_path(saved)

        # 说话人标注（JSON 字符串，作为 multipart 表单字段）
        marks = None
        try:
            raw_marks = (fields.get("speaker_marks") or "").strip()
            if raw_marks:
                marks = json.loads(raw_marks)
                if not isinstance(marks, list):
                    marks = None
        except Exception:
            marks = None

        try:
            res = process_audio(fname, blob, meta, on_progress=_on_prog,
                                audio_path=audio_path, speaker_marks=marks)
        except BusyError as e:
            set_progress("error", str(e), 0)
            PROGRESS["error"] = str(e)
            self._send_json({"ok": False, "error": str(e), "busy": True,
                             "audio_path": audio_path})
            return
        except QuotaError as e:
            msg = str(e)
            set_progress("error", msg[:200], 0)
            PROGRESS["error"] = msg
            self._send_json({"ok": False, "error": msg, "quota": True,
                             "audio_path": audio_path, "retryable": True})
            return
        except Exception as e:
            msg = str(e)
            set_progress("error", msg[:200], 0)
            PROGRESS["error"] = msg
            self._send_json({"ok": False, "error": msg, "audio_path": audio_path,
                             "retryable": True})
            return

        PROGRESS["base"] = res.get("base", "")
        set_progress("done", "完成", 100)
        self._send_json(res)


def parse_multipart(body, content_type):
    """标准库手写 multipart 解析 → (fields, files)"""
    m = re.search(r'boundary="?([^";]+)"?', content_type or "")
    if not m:
        return {}, {}
    boundary = ("--" + m.group(1)).encode()
    fields, files = {}, {}
    for part in body.split(boundary):
        if not part or part == b"--\r\n" or part == b"--":
            continue
        if part.startswith(b"\r\n"):
            part = part[2:]
        if part.endswith(b"\r\n"):
            part = part[:-2]
        idx = part.find(b"\r\n\r\n")
        if idx < 0:
            continue
        head = part[:idx].decode("utf-8", "replace")
        data = part[idx + 4:]
        nm = re.search(r'name="([^"]*)"', head)
        if not nm:
            continue
        fnm = re.search(r'filename="([^"]*)"', head)
        if fnm is None:
            fields[nm.group(1)] = data.decode("utf-8", "replace")
        else:
            files[nm.group(1)] = (fnm.group(1), data)
    return fields, files


def _lan_ips():
    """列出本机局域网 IP（用于手机/iPad 访问）。"""
    ips = []
    try:
        import socket
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.settimeout(0.3)
        # 连一个公网地址不会真的发包，只是让系统选路
        s.connect(("223.5.5.5", 80))
        ips.append(s.getsockname()[0])
        s.close()
    except Exception:
        pass
    if not ips:
        try:
            out = subprocess.run(["ifconfig"], capture_output=True, text=True,
                                 timeout=3).stdout
            for m in re.finditer(r"inet (\d+\.\d+\.\d+\.\d+)", out):
                ip = m.group(1)
                if not ip.startswith("127.") and ip not in ips:
                    ips.append(ip)
        except Exception:
            pass
    return ips


def _ensure_cert():
    """生成自签名证书（含本机所有局域网 IP 的 SAN）。

    iOS Safari 的 getUserMedia 只在 secure context（HTTPS）下可用，
    所以手机/iPad 录音必须走 HTTPS。
    """
    cert_dir = os.path.join(WORK_DIR, "cert")
    os.makedirs(cert_dir, exist_ok=True)
    crt = os.path.join(cert_dir, "server.crt")
    key = os.path.join(cert_dir, "server.key")
    if os.path.exists(crt) and os.path.exists(key):
        return crt, key
    ips = _lan_ips() or ["127.0.0.1"]
    san = ",".join(["DNS:localhost", "IP:127.0.0.1"] +
                   ["IP:%s" % ip for ip in ips])
    try:
        subprocess.run([
            "openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes",
            "-keyout", key, "-out", crt, "-days", "3650",
            "-subj", "/CN=Meeting Recorder",
            "-addext", "subjectAltName=%s" % san,
        ], check=True, capture_output=True, timeout=30)
        return crt, key
    except Exception as e:
        sys.stderr.write("[recorder] 证书生成失败: %s\n" % e)
        return None, None


def _parse_args(argv):
    """解析命令行参数（工作台 supervisor 用 ``--port 8911`` 启动）。

    支持：
      --port N        监听端口
      --host H        监听地址
      --lan           局域网模式（0.0.0.0 + HTTPS）
      --bg            兼容参数（后台启动由 run.sh 负责）
    """
    global HOST, PORT
    i = 0
    while i < len(argv):
        a = argv[i]
        if a == "--port" and i + 1 < len(argv):
            try:
                PORT = int(argv[i + 1])
            except ValueError:
                pass
            i += 2
            continue
        if a == "--host" and i + 1 < len(argv):
            HOST = argv[i + 1]
            i += 2
            continue
        if a == "--lan":
            os.environ["RECORDER_HOST"] = "0.0.0.0"
            os.environ["RECORDER_HTTPS"] = "1"
            HOST = "0.0.0.0"
            i += 1
            continue
        i += 1


def _pid_of_port(port):
    """谁在监听这个端口（尽力而为，返回 pid 字符串或空串）。"""
    try:
        out = subprocess.run(["lsof", "-nP", "-iTCP:%d" % port, "-sTCP:LISTEN", "-t"],
                             stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                             timeout=5).stdout.decode().strip()
        return out.splitlines()[0].strip() if out else ""
    except Exception:
        return ""


def _who_holds_port(port):
    """给端口占用者一个人类可读的描述：是自己的另一个实例，还是别的程序。"""
    pid = _pid_of_port(port)
    if not pid:
        return ""
    cmd = ""
    try:
        cmd = subprocess.run(["ps", "-p", pid, "-o", "command="],
                             stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                             timeout=5).stdout.decode().strip()
    except Exception:
        pass
    try:
        status, body = http_get_json("http://127.0.0.1:%d/api/status" % port, timeout=2)
        if status == 200:
            try:
                info = json.loads(body)
            except Exception:
                info = {}
            if info.get("app") == "meeting":
                return "另一个会议录音实例（PID %s，已运行 %s 秒）" % (
                    pid, int(info.get("uptime_sec") or 0))
    except Exception:
        pass
    return "PID %s%s" % (pid, (" · " + cmd[:80]) if cmd else "")


def main():
    _parse_args(sys.argv[1:])
    os.makedirs(WORK_DIR, exist_ok=True)
    load_ima_sync_states()
    # ★ 先把工作台模型健康探测放到后台线程里跑（daemon，不挡启动）：
    #   这样第一个 /api/status 就能立刻返回，不会去同步请求工作台。
    hub_ai.start_health_refresher()
    https = os.environ.get("RECORDER_HTTPS", "").lower() in ("1", "true", "yes")
    crt = key = None
    if https:
        crt, key = _ensure_cert()
    try:
        httpd = ThreadingHTTPServer((HOST, PORT), Handler)
    except OSError as e:
        # ★ 端口占用/权限不够时，把**具体原因**打清楚再退出：
        #   工作台会把这段日志原样显示在「启动失败」的详情里。
        who = _who_holds_port(PORT)
        # 写到 stderr（不缓冲），工作台日志能立刻看到原因
        lines = ["=" * 62,
                 "  ❌ 无法启动：绑定 %s:%d 失败（%s）" % (HOST, PORT, e)]
        if who:
            lines += ["  端口被占用：%s" % who,
                      "  如果那个是上次没退干净的会议录音，先停掉它：",
                      "    kill %s   # 或在工作台点「停止」" % (_pid_of_port(PORT) or "<PID>")]
        else:
            lines.append("  端口可能被别的程序占着。换端口启动：--port 8912")
        lines += ["  排查：lsof -nP -iTCP:%d -sTCP:LISTEN" % PORT, "=" * 62]
        sys.stderr.write("\n".join(lines) + "\n")
        sys.stderr.flush()
        sys.exit(2)
    httpd.daemon_threads = True
    # 长任务（转写+生成可超 3 分钟）不能被默认超时打断
    httpd.timeout = 1800
    scheme = "http"
    if crt and key:
        import ssl
        ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        ctx.load_cert_chain(crt, key)
        httpd.socket = ctx.wrap_socket(httpd.socket, server_side=True)
        scheme = "https"
    print("=" * 62)
    print("  会议录音纪要 · 本地服务已启动")
    print("  本机访问:    %s://127.0.0.1:%d" % (scheme, PORT))
    if HOST in ("0.0.0.0", ""):
        for ip in _lan_ips():
            print("  手机/iPad:   %s://%s:%d" % (scheme, ip, PORT))
    else:
        print("  访问地址:    %s://%s:%d" % (scheme, HOST, PORT))
    if scheme == "https":
        print("  ⚠ 首次用 iPad/Safari 打开会提示证书不受信任，")
        print("    需在「设置 → 通用 → VPN与设备管理」里信任该证书，")
        print("    之后才能录音（Safari 要求 HTTPS 才能用麦克风）。")
    mm_keys = config.minimax_keys()
    # ★ 横幅只是给人看的：模型名用「纯内存读」，探不到就先显示「探测中」，
    #   绝不能在 serve_forever 之前同步请求工作台 —— 那会把端口监听推迟 1 秒以上，
    #   正好撞上工作台 2 秒的启动探活。
    print("  纪要模型:    %s" % ((hub_ai.current_model_fast() or "工作台模型（探测中，稍后见设置页）")
                                  if _is_hub_route()
                                  else config.get("llm_local_model") or "本地模型"))
    print("  ASR Key:     %s (%d 个 · 取自工作台 data/.env)"
          % ("已配置" if mm_keys else "未检测到（本地 Whisper 不受影响）", len(mm_keys)))
    print("  ima 凭据:    %s" % ("已配置" if ima_client.available() else "未检测到"))
    print("  ima 自动同步: %s" % ("开启" if config.get("ima_auto_push") else "关闭"))
    print("  ffmpeg:      %s" % (FFMPEG or "未找到"))
    print("  本地 Whisper: %s" % (", ".join(
        m["name"] for m in installed_local_models()) or "未安装模型"))
    print("  输出目录:    %s" % config.ensure_output_dir())
    print("=" * 62)
    sys.stdout.flush()      # 日志重定向到文件时行缓冲会压住，启动即刷出来
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        print("\n已停止。")
        httpd.server_close()


if __name__ == "__main__":
    main()
