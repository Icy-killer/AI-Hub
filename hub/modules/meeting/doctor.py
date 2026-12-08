#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""引擎体检：这台机器能不能跑，跑哪个引擎最合适。

为什么要它
----------
把这套东西复制到另一台电脑时，最容易卡住的三件事：
  ① Python / numpy / ffmpeg 装没装（环境不齐，服务起不来）
  ② 没有 MiniMax Key（在线转写和摘要都用不了）
  ③ 本机能不能跑本地模型（内存/加速够不够）

体检把这三件事一次性查清楚，并给出**推荐方案**：
  - 有 Key            → 全部走云端（最快、最稳、零额外下载）
  - 无 Key + 本地模型齐 → 全本地（离线可用）
  - 无 Key + 只有本地语音 → 语音本地 + 摘要仍需云端 Key（折中）

体检结果同时暴露给界面（首次启动向导用）和命令行（launch.command 用）。
"""
import os
import platform
import shutil
import subprocess
import sys
import urllib.request
import json


# ---------------------------------------------------------------------------
# 硬件
# ---------------------------------------------------------------------------
def _total_memory_gb():
    """总内存（GB）。取不到返回 0。"""
    try:
        if sys.platform == "darwin":
            out = subprocess.run(["sysctl", "-n", "hw.memsize"],
                                 stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                                 timeout=5)
            return round(int(out.stdout.decode().strip()) / (1024 ** 3), 1)
        pages = os.sysconf("SC_PHYS_PAGES")
        psize = os.sysconf("SC_PAGE_SIZE")
        return round(pages * psize / (1024 ** 3), 1)
    except Exception:
        return 0.0


def _gpu_info():
    """GPU 情况。macOS 统一内存；Windows 看有没有 NVIDIA。"""
    info = {"kind": "cpu", "detail": "纯 CPU 运行"}
    try:
        if sys.platform == "darwin":
            chip = subprocess.run(["sysctl", "-n", "machdep.cpu.brand_string"],
                                  stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                                  timeout=5).stdout.decode().strip()
            if platform.machine() == "arm64":
                info = {"kind": "apple_silicon", "detail": chip or "Apple Silicon（统一内存）"}
            else:
                info = {"kind": "intel_mac", "detail": chip or "Intel Mac"}
        else:
            nv = shutil.which("nvidia-smi")
            if nv:
                try:
                    out = subprocess.run([nv, "--query-gpu=name,memory.total",
                                          "--format=csv,noheader"],
                                         stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                                         timeout=6).stdout.decode().strip()
                    info = {"kind": "nvidia", "detail": out}
                except Exception:
                    info = {"kind": "nvidia", "detail": "检测到 nvidia-smi"}
    except Exception:
        pass
    return info


# ---------------------------------------------------------------------------
# 依赖
# ---------------------------------------------------------------------------
def _module_info(name):
    try:
        mod = __import__(name)
        ver = getattr(mod, "__version__", "") or ""
        return {"installed": True, "version": ver}
    except Exception:
        return {"installed": False, "version": ""}


def _ffmpeg_info():
    """ffmpeg 可用性（imageio_ffmpeg 自带静态二进制）。"""
    try:
        import imageio_ffmpeg
        exe = imageio_ffmpeg.get_ffmpeg_exe()
        if exe and os.path.exists(exe):
            return {"installed": True, "path": exe, "version": _ffmpeg_version(exe)}
    except Exception:
        pass
    # 退路：系统 PATH 里的 ffmpeg
    exe = shutil.which("ffmpeg")
    if exe:
        return {"installed": True, "path": exe, "version": _ffmpeg_version(exe)}
    return {"installed": False, "path": "", "version": ""}


def _ffmpeg_version(exe):
    try:
        out = subprocess.run([exe, "-version"], stdout=subprocess.PIPE,
                             stderr=subprocess.DEVNULL, timeout=6).stdout.decode()
        return out.splitlines()[0].strip() if out else ""
    except Exception:
        return ""


def _whisper_models(model_root):
    """本地 faster-whisper 已下载的模型。"""
    out = []
    try:
        if not os.path.isdir(model_root):
            return out
        for fn in sorted(os.listdir(model_root)):
            p = os.path.join(model_root, fn)
            if os.path.isdir(p) and os.path.exists(os.path.join(p, "model.bin")):
                size = 0
                for root, _dirs, files in os.walk(p):
                    for f in files:
                        try:
                            size += os.path.getsize(os.path.join(root, f))
                        except Exception:
                            pass
                out.append({"name": fn.replace("faster-whisper-", ""),
                            "size_mb": round(size / 1024 / 1024, 1)})
    except Exception:
        pass
    return out


def _local_llm_probe(url):
    """探一下本地 LLM 服务（LM Studio / vLLM）在不在。"""
    base = (url or "").rsplit("/chat/completions", 1)[0].rstrip("/")
    if not base:
        return {"alive": False, "models": []}
    try:
        with urllib.request.urlopen(base + "/models", timeout=4) as r:
            d = json.loads(r.read().decode("utf-8", "replace"))
        ids = [m.get("id") for m in (d.get("data") or []) if m.get("id")]
        return {"alive": True, "models": ids[:12]}
    except Exception:
        return {"alive": False, "models": []}


def _minimax_state():
    """MiniMax Key 状态（只读，不发请求）。"""
    try:
        import config
        keys = config.minimax_keys()
        return {"count": len(keys), "configured": bool(keys),
                "pool": [config.mask_key(k) for k in keys]}
    except Exception:
        return {"count": 0, "configured": False, "pool": []}


# ---------------------------------------------------------------------------
# 能力判定
# ---------------------------------------------------------------------------
def _capability(mem_gb, gpu, whisper_ok, whisper_models, llm_alive, key_ok):
    """给出各引擎方案是否可行 + 推荐。"""
    acc = gpu.get("kind")
    # 本地语音：faster-whisper 装好 + 有模型 + 内存够
    asr_local_ok = bool(whisper_ok and whisper_models and mem_gb >= 5)
    # 本地大模型：至少 16G 内存（7B 量化）/ 24G 起（35B 量化）
    llm_local_ok = bool(llm_alive and mem_gb >= 16)

    # ★ 实测基准（这台机器 · 2026-11-13）：
    #   本地 Whisper medium（MPS）36 分钟会议 → 560 秒 ≈ 3.9 倍实时
    #   本地 35B 出纪要 → 20 tok/s，一份 8K token 的纪要要 6~8 分钟
    #   ★ 本地语音**没有说话人分离** → 声纹识别与「核心观点发言人」直接失效
    # 所以默认推荐云端；本地能力全部保留，随时可切。
    plans = []
    if key_ok:
        plans.append({"id": "cloud", "label": "全部云端",
                      "detail": "语音识别 + 纪要生成都走 MiniMax 云端。"
                                "云端语音带说话人分离 —— 声纹识别与「核心观点发言人」靠它；"
                                "实测本机 3.9 倍实时的本地语音反而更慢，且没有说话人分离",
                      "ready": True, "score": 100})
    if llm_local_ok:
        plans.append({"id": "local_llm", "label": "本地大模型 + 云端语音",
                      "detail": "纪要生成在本地跑（实测 20 tok/s，一份纪要 6~8 分钟），"
                                "语音识别仍走云端以保留说话人分离",
                      "ready": True, "score": 70})
    if asr_local_ok and llm_local_ok:
        plans.append({"id": "all_local", "label": "全本地（离线可用）",
                      "detail": "完全离线可用。代价：本地语音没有说话人分离"
                                "（声纹/发言人失效），且纪要生成要 6~8 分钟",
                      "ready": True, "score": 80})
    if asr_local_ok:
        plans.append({"id": "asr_local_only", "label": "仅本地语音 + 云端纪要",
                      "detail": "语音识别本地跑，纪要生成仍需 MiniMax Key。"
                                "注意：本地语音没有说话人分离，声纹与发言人功能会失效",
                      "ready": True, "score": 50})

    # 推荐：云端优先（说话人分离 + 快 + 准），本地能力随时可切
    recommend = None
    for pid in ("cloud", "local_llm", "all_local", "asr_local_only"):
        for p in plans:
            if p["id"] == pid:
                recommend = p["id"]
                break
        if recommend:
            break

    notes = []
    if not key_ok:
        notes.append("未检测到 MiniMax Key —— 云端转写与纪要生成都用不了，"
                     "请先填一个 Key（推荐，最省事）")
    if not whisper_ok and whisper_models:
        notes.append("本地语音：模型文件已在，但 faster-whisper 库没装 —— "
                     "装上库即可用（pip install faster-whisper）")
    elif not whisper_ok:
        notes.append("本地语音：faster-whisper 库与模型都没有 —— "
                     "要用的话需下载（medium 约 1.5GB）")
    elif not whisper_models:
        notes.append("本地语音：faster-whisper 已装但还没有模型文件 —— 还需下载模型")
    if not llm_alive:
        notes.append("本机没有检测到本地大模型服务（LM Studio / vLLM）")
    if mem_gb and mem_gb < 16:
        notes.append("内存 %.1fGB —— 跑 35B 级本地大模型会吃力，建议用云端" % mem_gb)
    if acc == "cpu":
        notes.append("未检测到独立显卡 —— 本地大模型只能 CPU 推理，速度很慢")
    if asr_local_ok:
        notes.append("本地 Whisper 没有说话人分离：选本地语音后，"
                     "声纹识别与「核心观点发言人」会失效（云端语音才有 S1/S2/S3）")

    return {
        "plans": plans,
        "recommend": recommend,
        "asr_local_ok": asr_local_ok,
        "llm_local_ok": llm_local_ok,
        "notes": notes,
    }


# ---------------------------------------------------------------------------
# 主入口
# ---------------------------------------------------------------------------
def _live_cloud_model():
    """当前云端模型名 —— 问工作台要，问不到才退回配置/中性文案。

    ★ 以前自检接口直接把配置里的 ``llm_cloud_model`` 报出来，配置里躺着
      早年的 ``MiniMax-M2.7``，工作台其实已经换成 ``MiniMax-M3`` ——
      用户看到的就是个过期型号。现在一律以工作台运行时为准。
    """
    try:
        import config
        import hub_ai
        mid = hub_ai.current_model_refresh(timeout=4.0) or hub_ai.current_model()
        if mid:
            return mid
        return (config.get("llm_cloud_model") or "").strip() or "工作台默认模型"
    except Exception:
        return "未知（工作台未响应）"


def check():
    """体检 → 一个大 dict（界面与命令行共用）。"""
    import config

    mem = _total_memory_gb()
    gpu = _gpu_info()
    numpy_info = _module_info("numpy")
    pil_info = _module_info("PIL")
    whisper_info = _module_info("faster_whisper")
    ort_info = _module_info("onnxruntime")
    ff = _ffmpeg_info()
    models = _whisper_models(os.path.join(config.APP_SUPPORT, "models"))
    llm = _local_llm_probe(config.get("local_llm_url"))
    mm = _minimax_state()
    vp = _voiceprint_state(config.APP_SUPPORT)

    py_ok = sys.version_info >= (3, 8)
    caps = _capability(mem, gpu, whisper_info["installed"], models,
                        llm["alive"], mm["configured"])

    return {
        "ok": True,
        "runtime": {
            "python": "%d.%d.%d" % sys.version_info[:3],
            "python_ok": py_ok,
            "platform": "%s %s" % (platform.system(), platform.machine()),
            "executable": sys.executable,
        },
        "hardware": {"memory_gb": mem, "cpu_cores": os.cpu_count() or 0, "gpu": gpu},
        "deps": {
            "numpy": numpy_info,
            "pillow": pil_info,
            "ffmpeg": ff,
            "faster_whisper": whisper_info,
            "onnxruntime": ort_info,
        },
        "whisper_models": models,
        "voiceprint": vp,
        "local_llm": llm,
        "minimax": mm,
        "current": {
            "asr_provider": config.get("asr_provider"),
            "asr_local_model": config.get("asr_local_model"),
            "llm_provider": config.get("llm_provider"),
            # ★ 云端模型名从工作台统一模型层**动态取**（不再读配置里可能过期的硬编码值）
            "llm_cloud_model": _live_cloud_model(),
            "llm_cloud_model_config": config.get("llm_cloud_model") or "",
            "llm_local_model": config.get("llm_local_model"),
        },
        "capability": caps,
        "first_run": _is_first_run(),
    }


def _voiceprint_state(app_support):
    """声纹引擎状态：onnxruntime 装没装 + 说话人嵌入模型在不在。"""
    model = os.path.join(app_support, "models", "cnceleb_resnet34.onnx")
    has_model = os.path.isfile(model)
    size = os.path.getsize(model) if has_model else 0
    try:
        import importlib
        importlib.import_module("onnxruntime")
        ort_ok = True
    except Exception:
        ort_ok = False
    engine = "onnx" if (has_model and ort_ok) else "mfcc"
    return {
        "onnxruntime": ort_ok,
        "model_present": has_model,
        "model_size_mb": round(size / 1048576.0, 1) if size else 0,
        "engine": engine,
        "note": ("说话人嵌入模型已就绪，识别更准" if engine == "onnx"
                 else "未装说话人嵌入模型 → 声纹识别用基础模式（精度有限）"),
    }


def _is_first_run():
    """首次运行判定。

    ★ 以「这台机器有没有自己的 config.json」为准 —— 拷贝到新电脑时，
      config.json 不会被带过去（也不该带，Key 是各自的），
      所以新机器一定会走首次向导；哪怕它已经从别处读到了 Key，
      引擎方案仍然需要在这台机器上选一次。
    """
    try:
        import config
        if not os.path.exists(config.CONFIG_PATH):
            return True
        if config.minimax_keys():
            return False
        return not (config.get("llm_provider") or config.get("asr_provider"))
    except Exception:
        return True


def plan_to_config(plan_id, local_model=None):
    """把体检推荐的方案翻译成 config 补丁。"""
    patch = {}
    if plan_id == "cloud":
        patch["asr_provider"] = "minimax"
        patch["llm_provider"] = "hub"        # ★ 纪要一律走工作台统一模型层
    elif plan_id == "all_local":
        patch["asr_provider"] = "local"
        patch["asr_local_model"] = local_model or "medium"
        patch["llm_provider"] = "local"
    elif plan_id == "local_llm":
        patch["asr_provider"] = "minimax"
        patch["llm_provider"] = "local"
    elif plan_id == "asr_local_only":
        patch["asr_provider"] = "local"
        patch["asr_local_model"] = local_model or "medium"
        patch["llm_provider"] = "hub"        # ★ 同上：不写 minimax 直连
    return patch


# ---------------------------------------------------------------------------
# 命令行
# ---------------------------------------------------------------------------
def cli():
    import config
    r = check()
    print("=" * 62)
    print("  会议录音纪要 · 引擎体检")
    print("=" * 62)
    rt, hw, dp = r["runtime"], r["hardware"], r["deps"]
    print("  Python:    %s  (%s)" % (rt["python"], rt["platform"]))
    print("  内存:      %s GB   CPU 核心: %s   %s"
          % (hw["memory_gb"], hw["cpu_cores"], hw["gpu"]["detail"]))
    print("  numpy:     %s" % ("已安装 " + dp["numpy"]["version"]
                             if dp["numpy"]["installed"] else "未安装"))
    print("  Pillow:    %s" % ("已安装" if dp["pillow"]["installed"] else "未安装"))
    print("  ffmpeg:    %s" % (dp["ffmpeg"]["path"] or "未找到"))
    _wm = ", ".join(m["name"] for m in r["whisper_models"])
    print("  本地语音:  %s%s" % (
        "库已装" if dp["faster_whisper"]["installed"] else "库未装",
        ("，模型：%s" % _wm) if _wm else "，无模型"))
    print("  本地大模型: %s" % ("在线 %d 个：%s" % (len(r["local_llm"]["models"]),
                                                 ", ".join(r["local_llm"]["models"][:3]))
                             if r["local_llm"]["alive"] else "未检测到服务"))
    print("  MiniMax:   %s" % ("已配置 %d 个 Key" % r["minimax"]["count"]
                             if r["minimax"]["configured"] else "未配置"))
    print("-" * 62)
    for p in r["capability"]["plans"]:
        mark = "★推荐" if p["id"] == r["capability"]["recommend"] else "  可选"
        print("  %s %s" % (mark, p["label"]))
        print("        %s" % p["detail"])
    for n in r["capability"]["notes"]:
        print("  ⚠ %s" % n)
    print("=" * 62)
    return 0 if (r["minimax"]["configured"] or r["capability"]["recommend"]) else 1


if __name__ == "__main__":
    sys.exit(cli())
