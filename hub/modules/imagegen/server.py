#!/usr/bin/env python3
"""贾虎 AI 工作台 · 本地生图 · 服务端。

一个进程同时提供：
  - JSON API（模型盘点、出图、风格、角色、工作流）
  - 标签页 Web UI（文生图 / 专人专图 / 修图 / 工作流）

数据全在工作台统一库 ``data/hub.db``（表前缀 ``imagegen_``）。
LLM 走 ``hub.ai``（提示词扩写等）。
ComfyUI 本体不搬进来，这里只做管控 + 调用。

用法：
    python3 server.py --port 8916
"""
from __future__ import annotations

import argparse
import asyncio
import json
import mimetypes
import os
import re
import shutil
import sys
import time
import traceback
import urllib.parse
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

# 允许以脚本方式直接跑：把 AI-Hub 加到 sys.path
_HUB_ROOT = Path(__file__).resolve().parent.parent.parent.parent
if str(_HUB_ROOT) not in sys.path:
    sys.path.insert(0, str(_HUB_ROOT))

# ★★ 2026-12-04 修「扩写报错」：
#   之前是 `from hub import ai, db` 然后调 `ai.chat(...)` ——
#   但 **hub/ai.py 里根本没有 chat 函数**（它只有 get_config / set_config /
#   validate_config 三个配置 API，聊天在 `hub.ai.ai` 这个 AIService 单例上）。
#   所以调 `ai.chat(...)` 直接 AttributeError: module 'hub.ai' has no attribute 'chat'。
#
#   ★ 正确做法：用 **hub.ai_service**（工作台统一 AI 层）。
#     它比裸调多了三层保护：
#       - 重试（retries）：网络抖动自动重试
#       - 超时（timeout）：整体超时保护
#       - 错误翻译：AIError → AIServiceError，message 可直接显示给用户
#     而且返回的是 **dict**（不是对象），所以要用 r.get("text") 取值。
from hub import ai_service, db                             # noqa: E402

# ★ 2026-11-30 修「模块起不来」：
#   本模块内部一律用相对导入（from . import ...），所以**必须以包的方式运行**。
#   工作台的 supervisor 跑的是 `python <abs_entry>/server.py`，
#   那种方式下 __package__ 是空的 → `from . import ...` 直接报
#   「attempted relative import with no known parent package」。
#   这里的做法：脚本方式启动时，先把自己注册成包
#   （把模块文件冒充 `hub.modules.imagegen.server`），再按包内相对导入走。
if __package__ in (None, ""):
    import importlib.util

    _PKG = "hub.modules.imagegen"
    __package__ = _PKG
    # 让 `from . import characters` 能找到同目录的兄弟模块
    _spec = importlib.util.spec_from_file_location(
        f"{_PKG}.server", __file__, submodule_search_locations=[])
    _mod = importlib.util.module_from_spec(_spec)
    sys.modules[f"{_PKG}.server"] = _mod
    _spec.loader.exec_module(_mod)
    globals().update({k: v for k, v in vars(_mod).items()
                      if k not in ("__name__", "__file__", "__package__", "__loader__",
                                   "__spec__", "__builtins__", "__doc__")})

from . import characters, comfy, edit, jobs, paths, store, styles, workflows   # noqa: E402
from . import zh_fallback                                                     # noqa: E402

# ---------------------------------------------------------------- 全局

PORT = 8916
HOST = "127.0.0.1"
STARTED_AT = time.time()


# ---------------------------------------------------------------- 业务

def do_inventory(sync_db: bool = True) -> dict[str, Any]:
    """做一次模型盘点并落库。"""
    inv = comfy.inventory()
    if sync_db:
        try:
            store.save_models(inv["models"])
        except Exception as e:      # noqa: BLE001
            inv["db_error"] = str(e)
    inv["db_counts"] = store.models_by_status()
    return inv


def do_sync() -> dict[str, Any]:
    """全量同步：模型 + 风格 + 工作流 + 角色。"""
    result: dict[str, Any] = {}
    inv = do_inventory()
    result["models"] = inv["summary"]
    result["missing"] = len(inv["missing"])

    result["styles"] = styles.sync_styles()
    result["workflows"] = store.save_workflows(workflows.builtin_workflows())

    xb = characters.import_xuebao()
    result["xuebao"] = xb

    db.log_event(
        f"本地生图：模型盘点 {inv['summary']['total']} 个"
        f"（可用 {inv['summary']['ok']}），风格 {result['styles']} 个",
        category="imagegen",
    )
    return result


def _out_name(prefix: str, mode: str) -> Path:
    stamp = time.strftime("%Y%m%d-%H%M%S")
    return paths.OUTPUT_DIR / mode / f"{stamp}-{abs(hash(prefix)) % 100000}.png"


def _resolve_tier(req: dict[str, Any]) -> dict[str, Any]:
    """★★ 把请求里的档位（tier）解析成「引擎 + 步数 + 尺寸」。

    ★★ 为什么要有这一层（2026-12-05）：
      - `hub/presets.py` 定义了三档（swift/standard/ultra），并对外提供 /api/tiers
      - ★ 但**出图接口根本不读它** —— 只认 `engine`（zimage/flux）
      - ★ 结果：用户在界面选「高质量」，实际跑的是标准档 → **两档没区别**
      - ★ 而且 presets.py 里 ultra 档指向的 flux1-dev-fp16.safetensors **本机没装**

    ✓ 修法：档位是**上层概念**，引擎是**底层实现**。
      档位 → 引擎的映射集中在这里，界面只给用户看档位名。
    """
    from hub import presets

    tier_id = str(req.get("tier") or "").strip()
    tier = presets.resolve_tier(tier_id or None, "image") if tier_id else None
    out: dict[str, Any] = {
        "tier_id": tier_id,
        "tier_name": "",
        "engine": str(req.get("engine") or ""),
        "steps": int(req.get("steps") or 0),
        "cfg": float(req.get("cfg") or 0) or None,
        "width": int(req.get("width") or 0),
        "height": int(req.get("height") or 0),
        "degraded": False,
        "degraded_reason": "",
        # ★★ 2026-12-07：档位声明的「出图后放大到 N」（0 = 不放大）
        "upscale_to": 0,
    }
    if tier:
        out["tier_name"] = tier.get("name", "")
        out["tier_id"] = tier.get("id", tier_id)
        if not out["engine"]:
            out["engine"] = tier.get("engine", "flux")
        if not out["steps"]:
            out["steps"] = int(tier.get("steps") or 24)
        if out["cfg"] is None:
            out["cfg"] = float(tier.get("cfg") or 1.0)
        if not out["width"] or not out["height"]:
            out["width"] = out["width"] or int(tier.get("width") or 0) or 1024
            out["height"] = out["height"] or int(tier.get("height") or 0) or 1024
        out["upscale_to"] = int(tier.get("upscale_to") or 0)
        # ★ 旧档位（standard/ultra）仍能跑，但界面不再提供 → 标记出来
        out["legacy"] = bool(tier.get("legacy"))
        if tier.get("degraded"):
            out["degraded"] = True
            out["degraded_reason"] = tier.get("degraded_reason", "")
    if not out["engine"]:
        out["engine"] = "zimage"
    if not out["steps"]:
        out["steps"] = 8 if out["engine"] == "zimage" else 24
    if out["cfg"] is None:
        out["cfg"] = 1.0 if out["engine"] != "zimage" else 4.0
    if not out["width"]:
        out["width"] = 1024
    if not out["height"]:
        out["height"] = 1024
    # ★★ 2026-12-07：把档位的**人物一致性策略**带出来。
    #   高档 = high（强制全套身份机制，不给用户关掉的余地）
    #   低档 = basic（保留，但不强制参考图）
    try:
        from hub import presets
        out["consistency"] = presets.consistency_for(tier) if tier else \
            dict(presets.CHARACTER_CONSISTENCY["basic"])
    except Exception:      # noqa: BLE001
        out["consistency"] = {
            "level": "basic", "label": "人物一致性：基础",
            "force_lora": True, "force_trigger_word": True,
            "force_ref_image": False, "force_layered_prompt": True,
            "force_anti_drift_negative": True,
            "ip_scale": 0.60, "lora_strength": 1.0, "uso_strength": 0.0,
        }
    return out


def _emit(on_event: Any, stage: str, value: int = 0, total: int = 0) -> None:
    """给异步任务的进度回调塞一条事件（回调炸了不影响出图）。"""
    if not on_event:
        return
    try:
        on_event({"stage": stage, "value": int(value), "max": int(total)})
    except Exception:      # noqa: BLE001
        pass


def _run_upscale(src: Path, target: int) -> Path | None:
    """★ 把出图用 RealESRGAN 放大到接近 ``target`` 的最长边。

    ★ RealESRGAN 只有 x2 / x4 / x8 三档 → 这里按需选倍率，
      再用 Lanczos 补到精确目标尺寸（补的部分只是插值，不会有额外细节）。
    ★ 返回放大后的文件路径；失败返回 None（主产物不受影响）。
    """
    from PIL import Image as _PILImage

    with _PILImage.open(src) as im:
        w, h = im.size
        longest = max(w, h)
        # 选**不超过**目标的倍率（宁可略小再插值，也不要过冲再缩小）
        factor = 1
        for f in (8, 4, 2):
            if longest * f <= target:
                factor = f
                break
        else:
            factor = 2 if longest * 2 <= target else 1

    model = {2: "RealESRGAN_x2.pth", 4: "RealESRGAN_x4.pth",
             8: "RealESRGAN_x8.pth"}.get(factor, "RealESRGAN_x4.pth")
    upload = comfy.upload_image(src)
    wf = workflows.build_upscale(upload, model=model,
                                 filename_prefix="aihub/imagegen/4k")
    pid = comfy.queue_prompt(wf)
    hist = comfy.wait_history(pid, timeout=float(900))
    out = src.with_name(f"{src.stem}_4k{src.suffix}")
    comfy.download_output(hist, out)
    if not out.exists():
        return None
    # 精确对齐到目标最长边
    with _PILImage.open(out) as im:
        ow, oh = im.size
        if max(ow, oh) != target:
            scale = target / float(max(ow, oh))
            nw, nh = max(1, int(round(ow * scale))), max(1, int(round(oh * scale)))
            im = im.convert("RGB").resize((nw, nh), _PILImage.LANCZOS)
            im.save(out)
    return out


def _crop_face_for_ip(src_path: str) -> str:
    """把参考图裁成**脸部特写**，给 IP-Adapter 用。

    ★ 为什么：母版是 900x1200 的竖版全身构图，脸只占画面 ~20%。
      IP-Adapter 直接吃整张图时，CLIP-ViT 抽到的**身份特征很弱**
      （大部分 token 给了背景和衣服）。
      裁成脸特写后，喂给 IP-Adapter 的就是纯身份信息。

    ★ 用 OpenCV YuNet 检脸（跟 face_consistency.py 同一个模型），
      检不到就退回原图（不让这一步把整次出图搞挂）。
    """
    import cv2
    import numpy as np

    model = paths.MODEL_ROOT.parent / "assets" / "face_models" / \
        "face_detection_yunet_2023mar.onnx"
    if not model.exists():
        model = Path(__file__).resolve().parents[3] / "assets" / "face_models" / \
            "face_detection_yunet_2023mar.onnx"
    if not model.exists():
        raise FileNotFoundError(f"找不到人脸检测模型：{model}")

    img = cv2.imread(str(src_path))
    if img is None:
        raise ValueError(f"读不出图：{src_path}")
    h, w = img.shape[:2]
    det = cv2.FaceDetectorYN.create(str(model), "", (320, 320), 0.6, 0.3, 5000)
    det.setInputSize((w, h))
    _, faces = det.detect(img)
    if faces is None or len(faces) == 0:
        raise ValueError("检测不到人脸")
    best = max(faces, key=lambda f: f[2] * f[3])
    x, y, fw, fh = int(best[0]), int(best[1]), int(best[2]), int(best[3])
    # ★ 人脸框往外扩：YuNet 只框五官，额头/下巴在外面
    pad = int(fw * 0.45)
    x = max(0, x - pad); y = max(0, y - int(fh * 0.55))
    fw = min(w - x, fw + pad * 2); fh = min(h - y, int(fh * 1.9))
    crop = img[y:y + fh, x:x + fw]
    # 存到角色的临时目录（同一个角色同名覆盖，不会堆积）
    out_dir = characters.character_dir("ip_face_crops")
    out_dir.mkdir(parents=True, exist_ok=True)
    out = out_dir / (Path(src_path).stem + "_face.jpg")
    cv2.imwrite(str(out), crop)
    return str(out)


def _emit_cb(on_event: Any) -> Any:
    """把外部回调包成 comfy.watch_progress 要的形状。"""
    def _cb(ev: dict[str, Any]) -> None:
        _emit(on_event, str(ev.get("stage") or ""),
              int(ev.get("value") or 0), int(ev.get("max") or 0))
    return _cb


def generate(req: dict[str, Any], on_event: Any = None,
             on_prompt: Any = None, cancel_check: Any = None) -> dict[str, Any]:
    """统一出图入口。

    ``on_event(dict)``    进度回调（阶段名 + 采样步数），异步任务用来喂进度条
    ``on_prompt(pid)``    拿到 ComfyUI 的 prompt_id 时回调（用于精确取消）
    ``cancel_check()``    返回 True 时尽快中止等待（用户点了取消）
    """
    mode = str(req.get("mode") or "t2i")
    t0 = time.perf_counter()
    seed = int(req.get("seed") or 0)
    run_meta: dict[str, Any] | None = None
    # ★★ 2026-12-05 档位统一：请求可带 tier（swift/standard/ultra）
    #   → 这里解析成 engine / steps / cfg / 宽高
    #   → 界面只给用户看档位名，底层引擎由这里决定
    _tier = _resolve_tier(req)

    try:
        if mode == "character":
            _emit(on_event, "整理角色档案")
            cid = str(req.get("character_id") or "")
            ch = store.get_character(cid)
            if not ch:
                raise ValueError(f"找不到角色：{cid}")
            scene = str(req.get("scene") or "")
            extra = str(req.get("extra") or "")
            prompt, w, h = characters.build_character_prompt(
                ch, scene=scene, extra=extra,
                expression=req.get("expression"),
                outfit=req.get("outfit"),
            )
            char_negative = str(ch.get("negative") or "")
            # ★★★ 2026-12-07 人物一致性**硬约束**（用户诉求：
            #   「而且人物出图要严格对照一致」）。
            #   高档强制：分层提示词 + anti-drift 负面 + 身份 LoRA + 触发词 + 参考图
            #   —— 请求层**不能**把它们关掉（高档是承诺，不是选项）。
            _cons = _tier.get("consistency") or {}
            _force_layered = bool(_cons.get("force_layered_prompt"))
            _force_antidrift = bool(_cons.get("force_anti_drift_negative"))
            # ★★ 2026-12-05：分层提示词（身份段独立前置 + anti-drift 负面）
            #   ★ 默认开启 —— 实测旧提示词对 FLUX 是**空指代**
            #     （"the SAME woman as in the reference photo" —— FLUX 看不到参考图），
            #     身份锚定形同虚设，SFace 感知相似度只有 0.14。
            #   ★ 请求传 layered_prompt=false 可以退回旧行为（A/B 用），
            #     但**高档不允许**关。
            if _force_layered or req.get("layered_prompt") is not False:
                p2, n2, w2, h2 = characters.build_layered_character_prompt(
                    ch, scene=scene, extra=extra,
                    expression=req.get("expression"),
                    outfit=req.get("outfit"),
                )
                prompt = p2
                if _force_antidrift:
                    char_negative = n2
                elif req.get("layered_prompt") is not False:
                    char_negative = n2
                if not (req.get("width") and req.get("height")):
                    w, h = w2, h2
            # ★ 2026-12-05：请求显式给了宽高就用请求的（否则场景预设的尺寸说了算，
            #   前端和迭代脚本**无法在单次请求里换构图**）。
            #   ★ 动机：母版是 900x1200 竖版，场景预设是 1024x1024 方形
            #   → 生成图里人脸占画面 36% 宽 vs 母版 20%，构图不一致直接拉低一致性分。
            if req.get("width") and req.get("height"):
                w = int(req.get("width"))
                h = int(req.get("height"))
            elif _tier["tier_id"]:
                # ★ 只给了档位 → 尺寸仍以场景预设为准（档位只管模型/步数/质量）
                w = int(req.get("width") or w)
                h = int(req.get("height") or h)
            # ★ 2026-12-05：允许请求直接给整条提示词（prompt_override）和
            #   整条负向（negative_override）—— 用于**单变量 A/B 迭代**：
            #   改提示词时不用反复改数据库里的角色档案。
            #   ★ 不传就走角色档案的正常逻辑（前端默认路径完全不变）。
            if req.get("prompt_override"):
                prompt = str(req.get("prompt_override"))
            # ★ 注意：不要在这里覆盖 char_negative —— 它现在装的是
            #   分层提示词带来的 anti-drift 负面词。
            #   negative_override 在下面 build_character 调用处单独优先处理。
            # ★★ 2026-12-07 高档**强制**触发词（安全网）：
            #   触发词是 LoRA 身份的绑定 token —— 提示词里没有它
            #   = 不触发触发词地加载 LoRA = 身份强度大打折扣。
            #   角色档案里已经写死了 `xuebao`（import_xuebao 每次启动覆盖），
            #   这里再兜一层：高档时提示词开头没有触发词就补上。
            if _cons.get("force_trigger_word"):
                _tw = str((ch.get("extra") or {}).get("trigger_word") or
                          "xuebao").strip()
                if _tw and _tw.lower() not in prompt.lower():
                    prompt = f"A photo of {_tw}. {prompt}"

            style_id = str(req.get("style_id") or "")
            lora = ch.get("lora_file") or None
            # ★★★ 高档**强制**身份 LoRA：
            #   请求不能把 lora_strength 传到 0 来「关掉」一致性 ——
            #   那是上一轮用户的真实踩坑点（关掉就生成出不像的人）。
            if _cons.get("force_lora") and not lora:
                # 角色档案没配 LoRA → 退回内置角色 LoRA（雪宝）
                lora = "xuebao_best.safetensors"
            # ★★ 2026-12-07：请求可**指定 LoRA 文件**（A/B 新旧 LoRA 用）
            #   ★ 高档的「强制 LoRA」指的是「必须挂 LoRA」，
            #     不是「不许换 LoRA」——换哪个文件由请求决定。
            _req_lora = str(req.get("lora_file") or "").strip()
            if _req_lora:
                lora = _req_lora
            lora_strength = float(
                req.get("lora_strength")
                if req.get("lora_strength") is not None
                else (ch.get("lora_strength") or 1.0))
            if _cons.get("force_lora"):
                # ★ 高档锁死 1.0（实测 1.3 无收益，0 会丢身份）
                lora_strength = max(0.6, min(1.2, lora_strength))
            # 风格 LoRA 叠加在角色 LoRA 之后（FLUX 一次只能挂一个 LoraLoaderModelOnly，
            # 第二个风格 LoRA 走第二级串联）
            style_lora = styles.style_lora_file(style_id) if style_id else None

            # ---- 选参考图：用户可以指定用哪几张；不指定就用主参考 ----
            refs = store.list_character_refs(cid)
            chosen: list[dict[str, Any]] = []
            want_ids = req.get("ref_ids")
            if isinstance(want_ids, list) and want_ids:
                wanted = {int(x) for x in want_ids}
                chosen = [r for r in refs if int(r["id"]) in wanted]
            elif req.get("use_ref"):
                prim = store.primary_ref(cid)
                if prim:
                    chosen = [prim]
            chosen = [r for r in chosen if Path(r["file_path"]).exists()]
            if not chosen and req.get("use_ref"):
                # 主参考文件丢了 → 退回任何一张能用的
                chosen = [r for r in refs if Path(r["file_path"]).exists()][:1]
            # ★★★ 2026-12-07 高档**强制**参考图（IP-Adapter 锁脸）：
            #   请求不带 use_ref 时也要挂上主参考 —— 否则高档出图会「不像」。
            if _cons.get("force_ref_image") and not chosen:
                prim = store.primary_ref(cid)
                if prim and Path(prim["file_path"]).exists():
                    chosen = [prim]
                else:
                    fallback = [r for r in refs if Path(r["file_path"]).exists()]
                    chosen = fallback[:1]

            ref_upload = None
            if chosen:
                ref_src = chosen[0]["file_path"]
                # ★ 2026-12-05：IP-Adapter 的参考图可以先**裁成脸特写**再喂进去。
                #   ★ 动机：母版是 900x1200 全身构图，IP-Adapter 直接吃整张图时
                #     提取到的身份特征很弱（脸只占画面 ~20%）。
                #     裁成脸部特写后，CLIP-ViT 看到的是纯粹的identity 信息。
                if req.get("ip_face_crop"):
                    try:
                        ref_src = _crop_face_for_ip(str(ref_src))
                    except Exception:
                        ref_src = chosen[0]["file_path"]
                ref_upload = comfy.upload_image(ref_src)

            uso_upload = None
            if req.get("use_uso"):
                # ★★ 2026-12-05：USO 角色参考的图可以**指定**（uso_ref_id）。
                #   ★ 之前只认 kind=="face" 的图 —— 而雪宝的 kind=face 全是
                #     **AI 生成的**脸部细节图（实测 SFace 感知相似度只有
                #     0.23 / 0.26 / -0.05，真人基准是 0.41~0.57）
                #     → 拿 AI 脸当「角色参考」等于把假脸注入模型。
                #   ✓ 现在：指定 uso_ref_id 就用它；没指定则优先用**真人母版**，
                #     再退回 kind=="face"。
                uso_ref = None
                uso_id = req.get("uso_ref_id")
                if uso_id:
                    uso_ref = next(
                        (r for r in refs if int(r["id"]) == int(uso_id)
                         and Path(r["file_path"]).exists()),
                        None,
                    )
                if not uso_ref:
                    # ★ 优先真人母版（REAL_* / kind=master）
                    uso_ref = next(
                        (r for r in refs
                         if r.get("kind") == "master"
                         and Path(r["file_path"]).exists()),
                        None,
                    )
                if not uso_ref:
                    uso_ref = next(
                        (r for r in refs
                         if r.get("kind") == "face" and Path(r["file_path"]).exists()),
                        None,
                    )
                if uso_ref:
                    uso_upload = comfy.upload_image(uso_ref["file_path"])

            wf = workflows.build_character(
                prompt,
                # ★ 负面提示词优先级：
                #   1. 请求显式给了 negative_override → 用它（迭代用）
                #   2. 请求显式给了 negative=""        → 尊重（不要负面词）
                #   3. 角色档案配了 negative            → 用角色的
                #   4. 都没有                            → FULL_NEGATIVE
                negative=(
                    str(req.get("negative_override"))
                    if req.get("negative_override") is not None
                    else ("" if req.get("negative") == ""
                          else (str(req.get("negative") or char_negative)
                                or workflows.FULL_NEGATIVE))
                ),
                width=w, height=h,
                steps=int(req.get("steps") or _tier["steps"] or 25),
                cfg=float(req.get("cfg") or _tier["cfg"] or 1.0),
                seed=seed,
                lora=lora,
                lora_strength=lora_strength,
                ref_image=ref_upload,
                # ★★ 2026-12-05 修 bug：原来**只读角色档案**、忽略请求里的 ip_scale
                #   → 用户/前端/迭代脚本**无法在单次请求里调锁脸强度**
                #   → 「单变量迭代」根本做不到（每次都只能跑档案里的 0.75）。
                # ✓ 改成：请求显式给了就用请求的，否则用角色档案的。
                # ★★ 2026-12-07 高档：锁死到实测甜点窗口（0.60~0.70 的中值 0.65）
                #   —— 0.93（官方默认）实测会把脸推歪，0.50/0.75 更差。
                ip_scale=(
                    _cons.get("ip_scale", 0.65)
                    if _cons.get("level") == "high"
                    else float(req.get("ip_scale")
                               if req.get("ip_scale") is not None
                               else (ch.get("ip_scale") or 0.60))
                ),
                uso_image=uso_upload,
                # ★ 2026-12-05：档位 → 引擎（flux / flux_f16 = F16 GGUF 高质量档）
                engine=_tier["engine"],
                # ★ 2026-12-05：uso_strength 请求可覆盖（便于单变量迭代）
                # ★★ 2026-12-07：USO 实测**拉低**身份（r08：0.1325 vs 0.2244），
                #   高档默认 0（不叠 USO），要叠得显式请求。
                uso_strength=(
                    float(req.get("uso_strength") or 0.0)
                    if _cons.get("level") == "high"
                    else float(req.get("uso_strength")
                               if req.get("uso_strength") is not None
                               else 1.0)
                ),
                filename_prefix="aihub/imagegen/character",
            )
            # 风格 LoRA 串在角色 LoRA 之后
            if style_lora:
                _append_style_lora(wf, style_lora,
                                   float(req.get("style_strength") or 0.5))
            record = {
                "mode": "character",
                "prompt": prompt,
                "negative": req.get("negative", ""),
                "model_id": "checkpoint:flux1-dev-fp8.safetensors",
                "style_id": style_id,
                "character_id": cid,
                "workflow_id": ("wf_character_flux_f16"
                                if _tier["engine"] == "flux_f16"
                                else "wf_character_lora"),
                "tier": _tier["tier_id"],
                "tier_name": _tier["tier_name"],
                "seed": seed,
                "width": w, "height": h,
                "steps": int(req.get("steps") or 25),
            }
            # 本次用了哪些参考图
            run_meta = {
                "character_id": cid,
                "scene": scene,
                "prompt": prompt,
                "ref_ids": [int(r["id"]) for r in chosen],
                "ref_names": [r["name"] for r in chosen],
            }


        elif mode == "i2i":
            img_path = str(req.get("image_path") or "")
            if not img_path or not Path(img_path).exists():
                raise ValueError("缺少底图")
            uploaded = comfy.upload_image(img_path)
            style_id = str(req.get("style_id") or "")
            wf = workflows.build_i2i(
                str(req.get("prompt") or ""),
                image=uploaded,
                # ★ 双保险：没传 → FULL_NEGATIVE；显式传 "" → 尊重（不要负面词）
                negative=("" if req.get("negative") == ""
                          else (str(req.get("negative") or "") or workflows.FULL_NEGATIVE)),
                width=int(req.get("width") or 1024),
                height=int(req.get("height") or 1024),
                steps=int(req.get("steps") or 24),
                cfg=float(req.get("cfg") or 1.0),
                seed=seed,
                denoise=float(req.get("denoise") or 0.65),
                lora=styles.style_lora_file(style_id) if style_id else None,
                lora_strength=float(req.get("style_strength") or 0.6),
                engine=_tier["engine"],
                filename_prefix="aihub/imagegen/i2i",
            )
            record = {
                "mode": "i2i",
                "prompt": req.get("prompt", ""),
                "negative": req.get("negative", ""),
                "model_id": ("unet:flux1-dev-F16.gguf"
                             if _tier["engine"] == "flux_f16"
                             else "checkpoint:flux1-dev-fp8.safetensors"),
                "style_id": style_id,
                "workflow_id": ("wf_i2i_flux_f16" if _tier["engine"] == "flux_f16"
                                else "wf_i2i_flux"),
                "tier": _tier["tier_id"],
                "tier_name": _tier["tier_name"],
                "seed": seed,
                "width": _tier["width"],
                "height": _tier["height"],
                "steps": _tier["steps"],
            }

        elif mode == "inpaint":
            sub = str(req.get("sub_mode") or "inpaint")
            if sub not in edit.MODE_LABELS:
                sub = "inpaint"
            img_path = str(req.get("image_path") or "")
            mask_path = str(req.get("mask_path") or "")
            if not img_path or not Path(img_path).exists():
                raise ValueError("缺少原图")
            expand_info: dict[str, Any] = {}
            if sub == "outpaint":
                _emit(on_event, "扩展画布")
                prep = edit.prepare_outpaint(
                    img_path,
                    req.get("expand") if isinstance(req.get("expand"), dict) else {},
                    paths.OUTPUT_DIR / "inpaint",
                    direction=str(req.get("direction") or "right"),
                    ratio=float(req.get("expand_ratio") or 0.35),
                    max_side=int(req.get("max_side") or 1536),
                )
                img_path = prep["image_path"]
                mask_path = prep["mask_path"]
                width, height = prep["width"], prep["height"]
                expand_info = {
                    "expand": prep["expand"],
                    "source_image": str(req.get("image_path") or ""),
                }
            else:
                if sub in edit.FULL_MASK_MODES:
                    # ★ 换背景：不用涂抹，自动生成「主体以外全重绘」的整图蒙版
                    _emit(on_event, "生成整图蒙版（保护主体）")
                    mask_path = edit.build_full_mask(
                        img_path,
                        str(paths.OUTPUT_DIR / "inpaint" / f"{int(time.time()*1000)}-fullmask.png"),
                        subject_box=req.get("subject_box")
                        if isinstance(req.get("subject_box"), (list, tuple)) else None,
                    )
                elif not mask_path or not Path(mask_path).exists():
                    raise ValueError("缺少蒙版：请先在图上涂抹要改的区域")
                else:
                    fixed = edit.build_mask_from_canvas(
                        img_path, mask_path,
                        paths.OUTPUT_DIR / "inpaint" / f"{int(time.time()*1000)}-mask.png",
                    )
                    mask_path = str(fixed)
                width = int(req.get("width") or 0)
                height = int(req.get("height") or 0)
                if not width or not height:
                    from PIL import Image as _PILImage
                    with _PILImage.open(img_path) as im:
                        width, height = im.size
            prompt = edit.compose_prompt(
                sub, str(req.get("prompt") or ""), str(req.get("replace_from") or "")
            )
            denoise = float(req.get("denoise") or edit.DEFAULT_DENOISE.get(sub, 0.75))
            _emit(on_event, "上传原图与蒙版")
            uploaded = comfy.upload_image(img_path)
            uploaded_mask = comfy.upload_image(mask_path)
            style_id = str(req.get("style_id") or "")
            ref_upload = None
            ref_path = str(req.get("ref_image") or "")
            if ref_path and Path(ref_path).exists():
                ref_upload = comfy.upload_image(ref_path)
            wf = workflows.build_inpaint(
                prompt,
                image=uploaded,
                mask=uploaded_mask,
                # ★ 双保险：没传 → FULL_NEGATIVE；显式传 "" → 尊重（不要负面词）
                negative=("" if req.get("negative") == ""
                          else (str(req.get("negative") or "") or workflows.FULL_NEGATIVE)),
                width=width,
                height=height,
                steps=int(req.get("steps") or 24),
                cfg=float(req.get("cfg") or 1.0),
                seed=seed,
                denoise=denoise,
                lora=styles.style_lora_file(style_id) if style_id else None,
                lora_strength=float(req.get("style_strength") or 0.6),
                ref_image=ref_upload,
                ip_scale=float(req.get("ip_scale") or 0.6),
                engine=_tier["engine"],
                filename_prefix="aihub/imagegen/inpaint",
            )
            record = {
                "mode": "inpaint",
                "prompt": prompt,
                "negative": req.get("negative", ""),
                "model_id": "checkpoint:flux1-dev-fp8.safetensors",
                "style_id": style_id,
                "workflow_id": "wf_inpaint_flux",
                "seed": seed,
                "width": width, "height": height,
                "steps": int(req.get("steps") or 24),
                "extra": {
                    "sub_mode": sub,
                    "denoise": denoise,
                    "source_image": expand_info.get("source_image") or str(req.get("image_path") or ""),
                    "mask_path": str(req.get("mask_path") or ""),
                    "mask_fixed": mask_path,
                    "ref_image": ref_path,
                    "style_id": style_id,
                    "replace_from": str(req.get("replace_from") or ""),
                    **{k: v for k, v in expand_info.items() if k != "source_image"},
                },
            }

        else:   # t2i
            engine = _tier["engine"]
            style_id = str(req.get("style_id") or "")
            wf = workflows.build_t2i(
                str(req.get("prompt") or ""),
                engine=engine,
                # ★ 负面提示词兜底：即使用户留空，也要带上「抗抽象/抗色块」那一条，
                #   否则 FLUX 可能把主体画成纯色几何块（实测「红色的圈圈」）。
                #   ★ 但用户**显式**传空串时尊重它 —— 那样用户才关得掉默认负面词。
                negative=("" if req.get("negative") == ""
                          else (str(req.get("negative") or "") or workflows.FULL_NEGATIVE)),
                width=_tier["width"],
                height=_tier["height"],
                steps=_tier["steps"],
                cfg=_tier["cfg"],
                seed=seed,
                lora=styles.style_lora_file(style_id) if style_id else None,
                lora_strength=float(req.get("style_strength") or 0.6),
                filename_prefix="aihub/imagegen/t2i",
            )
            record = {
                "mode": "t2i",
                "prompt": req.get("prompt", ""),
                "negative": req.get("negative", ""),
                "model_id": ("unet:z_image_turbo_int8_convrot.safetensors"
                             if engine == "zimage"
                             else ("unet:flux1-dev-F16.gguf" if engine == "flux_f16"
                                   else "checkpoint:flux1-dev-fp8.safetensors")),
                "style_id": style_id,
                "workflow_id": ("wf_t2i_zimage" if engine == "zimage"
                                else ("wf_t2i_flux_f16" if engine == "flux_f16"
                                      else "wf_t2i_flux")),
                "tier": _tier["tier_id"],
                "tier_name": _tier["tier_name"],
                "seed": seed,
                "width": _tier["width"],
                "height": _tier["height"],
                "steps": _tier["steps"],
            }

        # 提交 + 等结果
        _emit(on_event, "提交工作流")
        client_id = str(uuid.uuid4())
        pid = comfy.queue_prompt(wf, client_id=client_id)
        if on_prompt:
            try:
                on_prompt(pid)
            except Exception:      # noqa: BLE001
                pass
        stop_watch = comfy.watch_progress(pid, client_id, wf, _emit_cb(on_event))
        try:
            hist = comfy.wait_history(
                pid, timeout=float(req.get("timeout") or 1800),
                should_stop=cancel_check,
            )
        finally:
            try:
                stop_watch()
            except Exception:      # noqa: BLE001
                pass
        _emit(on_event, "下载结果")
        out = _out_name(pid, record["mode"])
        comfy.download_output(hist, out)
        # 实际尺寸以产物为准（工作流会把宽高对齐到 16 的倍数）
        try:
            from PIL import Image as _PILImage
            with _PILImage.open(out) as im:
                record["width"], record["height"] = im.size
        except Exception:      # noqa: BLE001
            pass

        # ★★★ 2026-12-07 高档：**出图后放大到 4K**（用户诉求「4K 高清」）
        #   ★ 为什么不是直接让扩散模型出 4096²：
        #     FLUX 的**有效细节在 1024~1536 就饱和了**，直接出 4096²
        #     只会「更大但同样糊」，而且本机 MPS 扛不住（显存 + 耗时都爆）。
        #   ⇒ 正解：扩散出到细节饱和区（高档 1536²），再 RealESRGAN x4 → 4K。
        #   ★ 只在档位声明了 upscale_to 时才做；失败**不影响**主产物。
        _up_to = int(req.get("upscale_to") or _tier.get("upscale_to") or 0)
        if _up_to and out.exists():
            try:
                _emit(on_event, "超分放大到 4K")
                _up = _run_upscale(out, _up_to)
                if _up and _up.exists():
                    out = _up
                    record["upscale_to"] = _up_to
            except Exception as exc:      # noqa: BLE001
                record["upscale_error"] = str(exc)[:120]
                print(f"[imagegen] 4K 超分失败（不影响出图）：{exc}", file=sys.stderr)

        duration = int((time.perf_counter() - t0) * 1000)
        record.update({
            "file_path": str(out),
            "file_name": out.name,
            "preview_url": f"/media/{record['mode']}/{out.name}",
            "size_bytes": out.stat().st_size if out.exists() else 0,
            "duration_ms": duration,
            "status": "ok",
            "error": "",
        })
        # seed 回填（用户没指定时用的随机数）
        try:
            for nid, node in wf.items():
                if node.get("class_type") == "KSampler":
                    record["seed"] = int(node["inputs"].get("seed") or 0)
                    break
        except Exception:      # noqa: BLE001
            pass
        out_id = store.add_output(record)
        record["id"] = out_id
        record["prompt_id"] = pid
        # 角色出图：记录用了哪些参考图
        if run_meta:
            try:
                store.add_character_run({
                    **run_meta,
                    "output_id": out_id,
                    "file_path": str(out),
                    "seed": record["seed"],
                    "duration_ms": duration,
                    "status": "ok",
                })
                record["ref_names"] = run_meta.get("ref_names", [])
            except Exception:      # noqa: BLE001
                pass
        record["queue"] = comfy.queue_status()
        return record

    except Exception as e:      # noqa: BLE001
        msg = str(e)
        cancelled = bool(cancel_check and cancel_check()) or msg.strip() == "已取消"
        if cancelled:
            raise RuntimeError("已取消") from e
        try:
            store.add_output({
                "mode": mode,
                "prompt": str(req.get("prompt") or "")[:2000],
                "negative": "",
                "model_id": "", "style_id": "",
                "character_id": str(req.get("character_id") or ""),
                "workflow_id": "", "seed": seed,
                "width": int(req.get("width") or 1024),
                "height": int(req.get("height") or 1024),
                "steps": int(req.get("steps") or 0),
                "file_path": "", "file_name": "", "preview_url": "",
                "size_bytes": 0,
                "duration_ms": int((time.perf_counter() - t0) * 1000),
                "status": "failed", "error": msg[:1000],
            })
        except Exception:      # noqa: BLE001
            pass
        raise RuntimeError(msg) from e


def _append_style_lora(wf: dict, lora_file: str, strength: float) -> None:
    """在已有 LoraLoaderModelOnly 之后串一个风格 LoRA。"""
    last_lora = None
    for nid, node in wf.items():
        if node.get("class_type") == "LoraLoaderModelOnly":
            last_lora = nid
    if not last_lora:
        return
    # 找到消费角色 LoRA 输出的那个节点（KSampler 的 model）
    for nid, node in wf.items():
        if node.get("class_type") == "KSampler":
            model_ref = node["inputs"].get("model")
            if isinstance(model_ref, list) and model_ref[0] == last_lora:
                new_id = str(max(int(k) for k in wf.keys()) + 1)
                wf[new_id] = {
                    "class_type": "LoraLoaderModelOnly",
                    "inputs": {
                        "model": [last_lora, 0],
                        "lora_name": lora_file,
                        "strength_model": strength,
                    },
                }
                node["inputs"]["model"] = [new_id, 0]
                return


def _direction_from_expand(expand: Any) -> str:
    """从 {left,top,right,bottom} 反推扩图方向（重新生成时保持原来的方向）。"""
    if not isinstance(expand, dict):
        return "right"
    values = {k: int(expand.get(k) or 0) for k in ("left", "top", "right", "bottom")}
    if sum(1 for v in values.values() if v > 0) > 1:
        return "all"
    best = max(values, key=lambda k: values[k])
    return best if values[best] > 0 else "right"


def _req_from_output(rec: dict[str, Any]) -> dict[str, Any] | None:
    """把一条出图记录还原成可以重新提交的请求（「重新生成」用）。"""
    mode = str(rec.get("mode") or "")
    engine = "zimage" if "zimage" in str(rec.get("workflow_id") or "") else "flux"
    base: dict[str, Any] = {
        "mode": mode,
        "seed": int(rec.get("seed") or 0),
        "steps": int(rec.get("steps") or 0),
        "prompt": rec.get("prompt") or "",
        "negative": rec.get("negative") or "",
        "width": int(rec.get("width") or 0) or None,
        "height": int(rec.get("height") or 0) or None,
        "_title": "重新生成",
    }
    if mode == "character":
        cid = str(rec.get("character_id") or "")
        if not cid:
            return None
        scene = ""
        try:
            for run in store.list_character_runs(cid, 60):
                if int(run.get("output_id") or 0) == int(rec.get("id") or 0):
                    scene = str(run.get("scene") or "")
                    break
        except Exception:      # noqa: BLE001
            pass
        return {**base, "character_id": cid, "scene": scene, "use_ref": True}

    if mode == "inpaint":
        extra = rec.get("extra") or {}
        req = {
            **base,
            "sub_mode": extra.get("sub_mode") or "inpaint",
            "image_path": extra.get("source_image") or "",
            "mask_path": extra.get("mask_path") or "",
            "denoise": extra.get("denoise"),
            "style_id": extra.get("style_id") or "",
            "replace_from": extra.get("replace_from") or "",
            "ref_image": extra.get("ref_image") or "",
            "direction": _direction_from_expand(extra.get("expand")),
        }
        src = Path(str(req["image_path"]))
        if not req["image_path"] or not src.exists():
            return None
        if req["sub_mode"] != "outpaint":
            mk = Path(str(req["mask_path"]))
            if not req["mask_path"] or not mk.exists():
                return None
        return req

    if mode == "t2i":
        return {**base, "engine": engine, "style_id": rec.get("style_id") or ""}

    return None


# ★★ 扩写系统提示词（2026-12-04 重写）
#   之前的提示词太宽松，实测两个坑：
#     1) **张冠李戴**：让「火影佐助搓螺旋丸」，它写出 "Naruto Uzumaki stands in..."
#        —— 角色名被换成了漩涡鸣人。
#     2) **主体丢失**：提示词里只有「一个发光的球」类描述，没有人物的
#        服饰/发型/道具锚点 → FLUX 就画成「一个红色的圈圈」。
_EXPAND_SYSTEM = """You are a professional prompt engineer for the FLUX.1-dev \
image model. Rewrite the user's request into ONE English image prompt.

Hard rules:
1. NEVER change, translate-away, or substitute proper nouns. Keep every character \
name, franchise, brand, and place name EXACTLY as the user wrote it. If the user says \
"火影佐助" or "Sasuke", the prompt must say Sasuke Uchiha -- never Naruto, never \
"inspired by". If you are unsure of a name, keep the user's original wording.
2. The SUBJECT MUST BE CLEARLY RECOGNIZABLE. Always describe the subject's \
signature visual features: hairstyle, clothing, colors, accessories, weapon or prop. \
A viewer must be able to tell WHO or WHAT it is. Never reduce the subject to an \
abstract shape, a glowing orb, a circle, or a color field.
3. Describe an energy/weapon/technique as something HELD and PERFORMED by the \
character (which hand, which pose, how the light interacts with the body) -- never \
as a standalone geometric shape.
4. Include: subject + action + setting + lighting + camera/shot type + style/render.
5. Composition must be explicit: where the subject is in frame, shot size \
(close-up / medium / full body / wide), and camera angle.
6. 60-110 words. Comma-separated descriptive phrases. \
Output ONLY the prompt: no preamble, no quotes, no explanation, no labels."""

# 兜底负面提示词（AI 挂了也要保证出图不是色块）
_FALLBACK_NEGATIVE = workflows.FULL_NEGATIVE


def _expand_user_message(text: str, style_name: str) -> str:
    """拼给 LLM 的用户消息。★ 原文原样带给模型，**不要翻译** ——
    翻译是模型干的活，我们一翻译就有把专有名词换掉的风险。"""
    raw = (text or "").strip()
    if style_name:
        return f"{raw}\n\nAdditional style hint: {style_name}"
    return raw


async def expand_prompt_async(text: str, style_name: str = "") -> dict[str, Any]:
    """用工作台的 LLM 扩写提示词（走 hub.ai_service）。

    ★★ 2026-12-04 修：
      - 原来调 ``hub.ai.chat`` —— 那个函数**不存在**（AttributeError）
      - 原来按**对象**取 ``r.text`` —— 实际返回 dict，得用 ``r.get("text")``
      - 原来在 async 上下文里调 ``asyncio.run`` —— 会抛 RuntimeError
        （「asyncio.run() cannot be called from a running event loop」）。
        现在是 **async def**，调用点用 await。

    返回：
      ``{"ok": True,  "prompt": <英文>, "negative": <负面>, ...}``
      ``{"ok": True,  "prompt": <英文兜底>, "degraded": True, "fallback": True, ...}``
        —— AI 不可用时的**可降级**路径：仍然给英文提示词（不是原始中文！）
      ``{"ok": False, "error": "..."}``
        —— 真的失败。**不要**把中文原文塞回去让 FLUX 画色块。
    """
    raw = (text or "").strip()
    if not raw:
        return {"ok": False, "error": "提示词为空"}

    user_msg = _expand_user_message(raw, style_name)
    try:
        r = await ai_service.chat(
            [
                {"role": "system", "content": _EXPAND_SYSTEM},
                {"role": "user", "content": user_msg},
            ],
            temperature=0.75,
            max_tokens=600,
            retries=2,
            timeout=90,
        )
        text_out = str((r or {}).get("text") or "").strip()
        if not text_out:
            raise ValueError("AI 返回了空内容")
        # ★ 模型偶尔会加引号/前缀，剥掉
        text_out = text_out.strip().strip('"').strip("'").strip()
        # ★ 模型可能把中文专有名词原样留在英文提示词里（很常见：「火影佐助搓螺旋丸」
        #   → "Sasuke Uchiha from Naruto ..." 里夹一个「火影」）。
        #   **不要因此整条丢掉** —— 丢掉反而退回词典兜底，质量更差。
        #   正确做法：把残留中文按词典**就地替换成英文**，只有替换不掉才整条兜底。
        repaired = zh_fallback.replace_cjk(text_out)
        if repaired is not None:
            text_out = repaired
            cjk_repaired = True
        else:
            cjk_repaired = False
        # ★ 整条仍是中文 → 等于没扩写，走词典兜底
        if zh_fallback.has_cjk(text_out):
            fb = zh_fallback.build_fallback_prompt(raw, style_name)
            return {
                "ok": True, "prompt": fb, "negative": _FALLBACK_NEGATIVE,
                "provider": str((r or {}).get("provider") or ""),
                "model": str((r or {}).get("model") or ""),
                "degraded": True, "fallback": True,
                "warning": "AI 扩写结果含中文，已改用本地词典兜底",
                "original": raw,
            }
        return {
            "ok": True, "prompt": text_out, "negative": _FALLBACK_NEGATIVE,
            "provider": str((r or {}).get("provider") or ""),
            "model": str((r or {}).get("model") or ""),
            "degraded": bool((r or {}).get("degraded")),
            "fallback": False,
            "cjk_repaired": cjk_repaired,
            "original": raw,
        }
    except Exception as e:      # noqa: BLE001
        # ★ 可降级：AI 不可用 → 仍返回**英文兜底提示词**，不是原始中文。
        fb = zh_fallback.build_fallback_prompt(raw, style_name)
        return {
            "ok": True, "prompt": fb, "negative": _FALLBACK_NEGATIVE,
            "provider": "local-dict", "model": "", "degraded": True,
            "fallback": True,
            "error": str(e),
            "warning": f"AI 扩写失败（{e}），已改用本地词典兜底，请检查提示词",
            "original": raw,
        }


def expand_prompt(text: str, style_name: str = "") -> dict[str, Any]:
    """同步包装（给脚本/测试用）。

    ⚠️ **不要在 async 上下文里调这个** —— 里面的 asyncio.run 会抛
    RuntimeError。FastAPI / async handler 请直接 await ``expand_prompt_async``。
    """
    return asyncio.run(expand_prompt_async(text, style_name))


# ---------------------------------------------------------------- HTTP

def _json_bytes(obj: Any) -> bytes:
    return json.dumps(obj, ensure_ascii=False, default=str).encode("utf-8")


class Handler(BaseHTTPRequestHandler):
    server_version = "AIHubImageGen/1.0"

    def log_message(self, fmt: str, *args: Any) -> None:
        # 安静一点，只记错误
        if args and str(args[1] if len(args) > 1 else "").startswith(("4", "5")):
            print(f"[imagegen] {fmt % args}", file=sys.stderr)

    # ---- helpers ----

    def _send(self, code: int, body: bytes, ctype: str = "application/json; charset=utf-8",
              extra: dict[str, str] | None = None) -> None:
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        for k, v in (extra or {}).items():
            self.send_header(k, v)
        self.end_headers()
        try:
            self.wfile.write(body)
        except (BrokenPipeError, ConnectionResetError):
            pass

    def _json(self, obj: Any, code: int = 200) -> None:
        self._send(code, _json_bytes(obj))

    def _body(self) -> dict[str, Any]:
        n = int(self.headers.get("Content-Length") or 0)
        if not n:
            return {}
        raw = self.rfile.read(n)
        try:
            return json.loads(raw.decode("utf-8"))
        except json.JSONDecodeError:
            return {}

    # ---- 静态资源（v5 视觉层：css / js / 背景大图） ----
    _MIME = {
        ".css": "text/css; charset=utf-8",
        ".js": "application/javascript; charset=utf-8",
        ".jpg": "image/jpeg", ".jpeg": "image/jpeg",
        ".png": "image/png", ".webp": "image/webp",
        ".svg": "image/svg+xml", ".ico": "image/x-icon",
    }

    def _serve_static(self, path: str) -> bool:
        """从模块 web/ 目录提供静态文件（/v5-core.css、/assets/* 等）。"""
        web_root = (Path(__file__).resolve().parent / "web").resolve()
        if path in ("/v5-core.css", "/v5-flat.css", "/v5-runtime.js",
                    "/v5-tokens.css", "/v5-themes.css",
                    "/v5-theme.js", "/v5-icons.js",
                    # ★ 2026-12-07 页面粒子背景引擎（8 种效果 + 关闭）
                    "/v5-particles.js",
                    # ★ 2026-12-05 统一动效层（进度条纹 / 按下涟漪 / 状态脉冲）
                    "/v5-motion.css", "/v5-motion.js",
                    "/v5-motion-boot.js"):
            rel = path.lstrip("/")
        elif path.startswith("/assets/"):
            rel = path.lstrip("/")
        else:
            return False
        full = (web_root / rel).resolve()
        try:
            full.relative_to(web_root)
        except ValueError:
            return False
        if not full.is_file():
            return False
        ctype = self._MIME.get(full.suffix.lower(), "application/octet-stream")
        self._send(200, full.read_bytes(), ctype)
        return True

    # ---- GET ----

    def do_GET(self) -> None:      # noqa: N802
        p = urllib.parse.urlparse(self.path)
        path = p.path
        q = urllib.parse.parse_qs(p.query)

        try:
            if path == "/" or path == "/index.html":
                ui = paths.TEMPLATES_DIR / "index.html"
                if not ui.exists():
                    self._json({"error": "UI 模板缺失"}, 500)
                    return
                self._send(200, ui.read_bytes(), "text/html; charset=utf-8")
                return

            if path in ("/v5-core.css", "/v5-flat.css", "/v5-runtime.js",
                        "/v5-tokens.css", "/v5-themes.css",
                        "/v5-theme.js", "/v5-icons.js",
                        "/v5-particles.js",
                        "/v5-motion.css", "/v5-motion.js",
                        "/v5-motion-boot.js") or path.startswith("/assets/"):
                # v5 视觉层静态资源
                if self._serve_static(path):
                    return
                self._send(404, b"not found", "text/plain; charset=utf-8")
                return

            if path == "/health":
                self._json({
                    "ok": True,
                    "app": "imagegen",
                    "name": "本地生图",
                    "uptime_s": int(time.time() - STARTED_AT),
                    "comfy": comfy.health(),
                    "models": store.models_by_status(),
                    "outputs": store.output_stats(),
                })
                return

            if path == "/api/models":
                inv = do_inventory()
                self._json({
                    "models": inv["models"],
                    "summary": inv["summary"],
                    "missing": inv["missing"],
                    "orphan": inv["orphan"],
                    "model_root": inv["model_root"],
                    "model_root_exists": inv["model_root_exists"],
                    "comfy_api": inv["comfy_api"],
                    "checked_at": inv["checked_at"],
                })
                return

            if path == "/api/models/list":
                self._json({"models": store.list_models()})
                return

            if path == "/api/styles":
                self._json({"styles": store.list_styles()})
                return

            if path == "/api/characters":
                self._json({"characters": store.list_characters()})
                return

            if path == "/api/characters/detail":
                cid = q.get("id", [""])[0]
                ch = store.get_character(cid)
                if not ch:
                    self._json({"error": f"找不到角色：{cid}"}, 404)
                    return
                ch["refs"] = store.list_character_refs(cid)
                ch["runs"] = store.list_character_runs(cid)
                ch["impact"] = store.character_impact(cid)
                self._json({"character": ch})
                return

            if path == "/api/characters/impact":
                cid = q.get("id", [""])[0]
                try:
                    self._json(store.character_impact(cid))
                except ValueError as e:
                    self._json({"error": str(e)}, 404)
                return

            if path == "/api/characters/runs":
                cid = q.get("id", [""])[0]
                self._json({"runs": store.list_character_runs(cid)})
                return

            if path == "/api/workflows":
                self._json({"workflows": store.list_workflows()})
                return

            if path == "/api/outputs":
                limit = int(q.get("limit", ["60"])[0])
                mode = q.get("mode", [None])[0]
                cid = q.get("character_id", [None])[0]
                self._json({"outputs": store.list_outputs(limit, mode, cid)})
                return

            # ---- 异步任务进度 ----
            if path == "/api/job":
                jid = q.get("id", [""])[0]
                job = jobs.get(jid)
                if not job:
                    self._json({"error": "没有这个任务（可能已过期）"}, 404)
                    return
                self._json({"job": job})
                return

            if path == "/api/jobs":
                self._json({"jobs": jobs.recent(int(q.get("limit", ["12"])[0]))})
                return

            # ---- 修图：模式列表 + 历史 ----
            if path == "/api/inpaint/modes":
                self._json({
                    "modes": edit.sub_mode_info(),
                    "presets": edit.EXPAND_PRESETS,
                })
                return

            if path == "/api/inpaint/history":
                limit = int(q.get("limit", ["24"])[0])
                rows = store.list_outputs(limit, "inpaint")
                out = []
                for r in rows:
                    extra = r.get("extra") or {}
                    src = extra.get("source_image") or ""
                    out.append({
                        **r,
                        "sub_mode": extra.get("sub_mode") or "inpaint",
                        "denoise": extra.get("denoise"),
                        "before_url": (f"/media/uploads/{Path(src).name}"
                                       if src and Path(src).exists() else ""),
                        "params": extra,
                    })
                self._json({"history": out})
                return

            if path == "/api/stats":
                self._json({
                    "models": store.models_by_status(),
                    "outputs": store.output_stats(),
                    "styles": len(store.list_styles()),
                    "characters": len(store.list_characters()),
                    "workflows": len(store.list_workflows()),
                    "comfy": comfy.health(),
                })
                return

            if path == "/api/comfy":
                self._json({
                    "health": comfy.health(),
                    "queue": comfy.queue_status(),
                    "model_root": str(paths.MODEL_ROOT),
                    "model_root_exists": paths.MODEL_ROOT.exists(),
                })
                return

            if path == "/api/sizes":
                self._json({"sizes": workflows.SIZE_PRESETS})
                return

            # ---- 档位（时间 × 质量）----
            # 与本地漫剧共用同一份定义（hub/presets.py），两边表述一致。
            # 这里只**增加**接口，不改动生图模块原有的业务逻辑。
            if path == "/api/tiers":
                try:
                    from hub import presets
                    self._json(presets.all_payload())
                except Exception as e:      # noqa: BLE001
                    self._json({"error": f"档位定义不可用：{e}"}, 500)
                return

            # 媒体文件
            if path.startswith("/media/"):
                rel = urllib.parse.unquote(path[len("/media/"):])
                target = (paths.OUTPUT_DIR / rel).resolve()
                try:
                    target.relative_to(paths.OUTPUT_DIR.resolve())
                except ValueError:
                    self._json({"error": "路径越界"}, 403)
                    return
                if not target.exists() or not target.is_file():
                    self._json({"error": "文件不存在"}, 404)
                    return
                ctype = comfy.content_type_for(target)
                self._send(200, target.read_bytes(), ctype)
                return

            # 上传暂存
            if path.startswith("/api/upload/"):
                self._json({"error": "请用 POST /api/upload"}, 405)
                return

            self._json({"error": f"没有这个接口：{path}"}, 404)
        except Exception as e:      # noqa: BLE001
            self._json({"error": str(e), "trace": traceback.format_exc()[-1200:]}, 500)

    # ---- POST ----

    def do_POST(self) -> None:     # noqa: N802
        p = urllib.parse.urlparse(self.path)
        path = p.path
        try:
            if path == "/api/generate":
                body = self._body()
                res = generate(body)
                self._json(res)
                return

            # ---- 在文件管理器中显示（★ 2026-12-07 · 跨平台）----
            if path == "/api/reveal":
                body = self._body()
                raw = str(body.get("path") or "").strip()
                if not raw:
                    self._json({"error": "缺少 path"}, 400)
                    return
                try:
                    from hub import platform_info as PI
                    target = Path(raw).expanduser().resolve()
                    out_root = Path(paths.OUTPUT_DIR).resolve()
                    # ★ ★ 只允许打开本模块输出目录下的文件
                    try:
                        target.relative_to(out_root)
                    except ValueError:
                        self._json({"error": "只能打开本模块输出目录下的文件"}, 403)
                        return
                    r = PI.reveal_action(str(target))
                    if not r.get("ok"):
                        self._json({"error": str(r.get("message") or "打开失败")}, 400)
                        return
                    self._json({"ok": True,
                                "message": str(r.get("message") or "已打开"),
                                "command": r.get("command") or [],
                                "path": str(target)})
                except Exception as e:      # noqa: BLE001
                    self._json({"error": f"打开失败：{type(e).__name__}: {e}"}, 500)
                return

            # ---- 异步出图：立刻回 job_id，前端轮询 /api/job 看进度 ----
            if path == "/api/generate/job":
                body = self._body()
                if body.get("mode") == "inpaint" and not body.get("image_path"):
                    self._json({"error": "缺少原图"}, 400)
                    return
                if not body.get("prompt") and body.get("mode") == "t2i":
                    self._json({"error": "提示词不能为空"}, 400)
                    return
                jid = jobs.submit(body, generate)
                self._json({"ok": True, "job_id": jid})
                return

            if path == "/api/job/cancel":
                body = self._body()
                self._json(jobs.cancel(str(body.get("id") or "")))
                return

            if path == "/api/output/delete":
                body = self._body()
                try:
                    res = store.delete_output(int(body.get("id") or 0))
                except ValueError as e:
                    self._json({"error": str(e)}, 404)
                    return
                self._json(res)
                return

            if path == "/api/output/regenerate":
                body = self._body()
                rec = store.get_output(int(body.get("id") or 0))
                if not rec:
                    self._json({"error": "找不到出图记录"}, 404)
                    return
                req = _req_from_output(rec)
                if not req:
                    self._json({"error": "这条记录缺少重新生成需要的信息"}, 400)
                    return
                if isinstance(body.get("patch"), dict):
                    req.update({k: v for k, v in body["patch"].items() if v is not None})
                jid = jobs.submit(req, generate)
                self._json({"ok": True, "job_id": jid})
                return

            if path == "/api/character/create":
                body = self._body()
                try:
                    res = characters.create_character(body)
                except ValueError as e:
                    self._json({"error": str(e)}, 400)
                    return
                db.log_event(
                    f"本地生图：新增角色「{res['name']}」（参考图 {res['refs']} 张）",
                    category="imagegen",
                )
                self._json(res)
                return

            if path == "/api/character/update":
                body = self._body()
                cid = str(body.get("id") or "")
                try:
                    res = characters.update_character(cid, body)
                except ValueError as e:
                    self._json({"error": str(e)}, 404)
                    return
                self._json(res)
                return

            if path == "/api/character/delete":
                body = self._body()
                cid = str(body.get("id") or "")
                # 需要带 confirm 二次确认
                if not body.get("confirm"):
                    try:
                        impact = store.character_impact(cid)
                    except ValueError as e:
                        self._json({"error": str(e)}, 404)
                        return
                    self._json({
                        "ok": False,
                        "need_confirm": True,
                        "impact": impact,
                        "message": (
                            f"即将删除角色「{impact['name']}」及其 "
                            f"{impact['ref_count']} 张参考图、"
                            f"{impact['output_count']} 条出图记录。"
                        ),
                    })
                    return
                try:
                    res = store.delete_character(cid)
                except ValueError as e:
                    self._json({"error": str(e)}, 404)
                    return
                # 删掉磁盘上的参考图文件
                for p in res.pop("ref_paths", []):
                    try:
                        fp = Path(p)
                        if fp.exists() and fp.is_file():
                            fp.unlink()
                    except OSError:
                        pass
                db.log_event(
                    f"本地生图：删除角色「{res['name']}」"
                    f"（参考图 {res['removed_refs']} 张、出图记录 {res['removed_outputs']} 条）",
                    category="imagegen",
                )
                self._json(res)
                return

            if path == "/api/character/refs":
                body = self._body()
                cid = str(body.get("character_id") or "")
                if not store.get_character(cid):
                    self._json({"error": f"找不到角色：{cid}"}, 404)
                    return
                added = []
                for ref in body.get("refs") or []:
                    src_path = Path(str(ref.get("file_path") or ""))
                    if not src_path.exists():
                        continue
                    dest_dir = characters.character_dir(cid)
                    dest = dest_dir / src_path.name
                    try:
                        if src_path.resolve() != dest.resolve() and not dest.exists():
                            shutil.copy2(src_path, dest)
                    except OSError:
                        dest = src_path
                    rid = store.add_character_ref(cid, {
                        "name": str(ref.get("name") or src_path.stem),
                        "file_path": str(dest),
                        "preview_url": f"/media/characters/{cid}/{dest.name}",
                        "kind": str(ref.get("kind") or "master"),
                        "note": str(ref.get("note") or ""),
                        "is_primary": int(ref.get("is_primary", 0)),
                    })
                    added.append({"id": rid, "name": src_path.stem})
                # 第一张自动设主参考
                refs = store.list_character_refs(cid)
                if refs and not any(r["is_primary"] for r in refs):
                    store.set_primary_ref(cid, refs[0]["id"])
                self._json({"ok": True, "added": added,
                            "refs": store.list_character_refs(cid)})
                return

            if path == "/api/character/ref/primary":
                body = self._body()
                cid = str(body.get("character_id") or "")
                rid = int(body.get("ref_id") or 0)
                store.set_primary_ref(cid, rid)
                self._json({"ok": True, "refs": store.list_character_refs(cid)})
                return

            if path == "/api/character/ref/update":
                body = self._body()
                rid = int(body.get("ref_id") or 0)
                res = store.update_character_ref(rid, body)
                self._json({"ok": True, "ref": res})
                return

            if path == "/api/character/ref/delete":
                body = self._body()
                rid = int(body.get("ref_id") or 0)
                res = store.delete_character_ref(rid)
                # 顺带删磁盘文件
                p = Path(res.get("file_path") or "")
                try:
                    if p.exists() and p.is_file() and "uploads" not in p.parts:
                        p.unlink()
                except OSError:
                    pass
                self._json(res)
                return

            if path == "/api/inventory":
                self._json(do_inventory())
                return

            if path == "/api/sync":
                self._json(do_sync())
                return

            if path == "/api/expand":
                body = self._body()
                # ★ 用 async 版本：Handler 是同步的，但这里跑在 ThreadingHTTPServer
                #   的独立线程里，没有 running event loop，所以 asyncio.run 是安全的。
                #   （若将来迁到 FastAPI，必须改成 await expand_prompt_async）
                self._json(asyncio.run(expand_prompt_async(
                    str(body.get("prompt") or ""),
                    str(body.get("style") or ""),
                )))
                return

            if path == "/api/comfy/start":
                self._json(comfy.start_comfy())
                return

            if path == "/api/comfy/stop":
                self._json(comfy.stop_comfy())
                return

            if path == "/api/comfy/interrupt":
                self._json(comfy.interrupt())
                return

            if path == "/api/upload":
                # multipart 上传：落盘到 OUTPUT_DIR/uploads/
                ctype = self.headers.get("Content-Type") or ""
                if "multipart/form-data" not in ctype:
                    self._json({"error": "需要 multipart/form-data"}, 400)
                    return
                m = re_boundary(ctype)
                if not m:
                    self._json({"error": "解析不出 boundary"}, 400)
                    return
                raw = self.rfile.read(int(self.headers.get("Content-Length") or 0))
                fname, data = _parse_multipart(raw, m)
                if not fname and not data:
                    self._json({"error": "没收到文件"}, 400)
                    return
                dest = _save_upload(fname or "upload", data)
                self._json({
                    "ok": True,
                    "file_path": str(dest),
                    "file_name": dest.name,
                    "size_bytes": dest.stat().st_size,
                    "preview_url": f"/media/uploads/{dest.name}",
                })
                return

            self._json({"error": f"没有这个接口：{path}"}, 404)
        except Exception as e:      # noqa: BLE001
            self._json({"error": str(e), "trace": traceback.format_exc()[-1200:]}, 500)


def re_boundary(ctype: str) -> str | None:
    for part in ctype.split(";"):
        part = part.strip()
        if part.startswith("boundary="):
            return part[len("boundary="):].strip('"')
    return None


def _parse_multipart(raw: bytes, boundary: str) -> tuple[str, bytes]:
    """从 multipart 请求里取出**第一个文件**的原始文件名与内容。

    ⚠️ 踩过的坑：早先按 ``;`` 切 header 用 ``token.strip('"')`` 取 filename，
    结果把后面的 ``Content-Type`` 行也吞了 —— 文件名变成
    ``testface.png"\r\nContent-Type: image/png``，再用 ``Path(...).name``
    取最后一段就只剩 ``png``，于是磁盘上的图没有扩展名：
    预览 404、ComfyUI 的 LoadImage 也认不出格式。
    现在逐行解析 header，只在 Content-Disposition 行里找 filename。
    """
    sep = f"--{boundary}".encode()
    for chunk in raw.split(sep):
        if b"filename=" not in chunk:
            continue
        head, sep2, body = chunk.partition(b"\r\n\r\n")
        if not sep2:
            continue
        head_s = head.decode("utf-8", "replace")
        fn = ""
        for line in head_s.replace("\r\n", "\n").split("\n"):
            if "filename=" not in line:
                continue
            part = line.split("filename=", 1)[1].strip()
            if part.startswith('"'):
                end_q = part.find('"', 1)
                fn = part[1:end_q] if end_q > 0 else part[1:]
            else:
                fn = part.split(";")[0].strip()
            break
        # 结尾的 \r\n（以及损坏时的 --）不算文件内容
        body = body.rstrip(b"\r\n")
        if body.endswith(b"--"):
            body = body[:-2]
        return fn.strip(), body
    return "", b""


_IMG_EXT = {
    ".png": b"\x89PNG", ".jpg": b"\xff\xd8", ".jpeg": b"\xff\xd8",
    ".webp": b"RIFF", ".gif": b"GIF8", ".bmp": b"BM",
}


def _save_upload(fname: str, data: bytes) -> Path:
    """把上传的文件落到 uploads/，**保证有正确的扩展名**。"""
    safe = re.sub(r"[^0-9A-Za-z._\u4e00-\u9fff-]+", "-", Path(str(fname)).name).strip("-.")
    if not safe:
        safe = "upload"
    ext = Path(safe).suffix.lower()
    if ext not in _IMG_EXT:
        # 按文件头补扩展名，别让图变成无后缀文件
        ext = ""
        for e, magic in _IMG_EXT.items():
            if data.startswith(magic):
                ext = ".jpg" if e == ".jpeg" else e
                break
        ext = ext or ".png"
        safe = (Path(safe).stem or "upload") + ext
    up_dir = paths.OUTPUT_DIR / "uploads"
    up_dir.mkdir(parents=True, exist_ok=True)
    dest = up_dir / f"{int(time.time()*1000)}-{safe}"
    # 极端情况下同一毫秒撞名
    n = 1
    while dest.exists():
        dest = up_dir / f"{int(time.time()*1000)}-{n}-{safe}"
        n += 1
    dest.write_bytes(data)
    return dest


def _ensure_own_tables() -> None:
    """兜底：确保本模块的六张表存在（全局迁移失败时用）。"""
    sql_file = paths.HUB_ROOT / "hub" / "migrations" / "020_imagegen.sql"
    if not sql_file.exists():
        return
    try:
        db.execute(sql_file.read_text(encoding="utf-8"))
    except Exception as e:      # noqa: BLE001
        print(f"[imagegen] ⚠️ 建表失败：{e}")


def _ensure_columns() -> None:
    """给老库补新列（SQLite 没有 ADD COLUMN IF NOT EXISTS，只能先查再改）。"""
    try:
        cols = {r[1] for r in db.query("PRAGMA table_info(imagegen_outputs)")}
        if "extra" not in cols:
            db.execute(
                "ALTER TABLE imagegen_outputs "
                "ADD COLUMN extra TEXT NOT NULL DEFAULT '{}'"
            )
            print("[imagegen] 已给 imagegen_outputs 补 extra 列（修图参数存档）")
    except Exception as e:      # noqa: BLE001
        print(f"[imagegen] ⚠️ 补列失败（不影响老功能）：{e}")


def main() -> int:
    global PORT, HOST
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=PORT)
    ap.add_argument("--host", default=HOST)
    ap.add_argument("--sync", action="store_true", help="启动时先做一次全量同步")
    args = ap.parse_args()
    PORT, HOST = args.port, args.host

    paths.ensure_dirs()
    # 本模块自己的迁移必须成功；别的模块的迁移失败不该拖垮本服务。
    try:
        db.migrate(verbose=False)
    except Exception as e:      # noqa: BLE001
        print(f"[imagegen] ⚠️ 全量迁移有失败（不影响本模块）：{e}")
        _ensure_own_tables()
    _ensure_columns()

    # ★★ 2026-12-07：★ 清理「文件已丢失」的输出记录（★ 幂等）
    #   ★ 实测：★ 135 条记录里 17 条的文件已不在磁盘上 → ★ 前端显示破图 + 404
    try:
        pruned = store.prune_missing_outputs()
        if pruned:
            print(f"[imagegen] 清理了 {pruned} 条失效输出记录（★ 文件已丢失）")
    except Exception as e:      # noqa: BLE001
        print(f"[imagegen] ⚠️ 清理失效输出记录失败（不影响服务）：{e}")

    print(f"[imagegen] 本地生图 · 端口 {PORT}")
    print(f"[imagegen] ComfyUI: {paths.COMFY_API}")
    print(f"[imagegen] 模型库: {paths.MODEL_ROOT}")

    if args.sync:
        try:
            r = do_sync()
            print(f"[imagegen] 同步完成：{r}")
        except Exception as e:      # noqa: BLE001
            print(f"[imagegen] 同步失败：{e}")

    srv = ThreadingHTTPServer((HOST, PORT), Handler)
    srv.daemon_threads = True
    print(f"[imagegen] 已启动 → http://{HOST}:{PORT}")
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        print("\n[imagegen] 退出")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
