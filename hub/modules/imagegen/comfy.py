"""贾虎 AI 工作台 · 本地生图 · ComfyUI 管控 + 模型盘点。

三块职责：
  1. **管控**：启停、探活、状态（ComfyUI 本体不搬进工作台，只管它）
  2. **盘点**：扫真实模型目录 + 调 ComfyUI ``/object_info`` 拿权威枚举，
     两边对比，找出「目录里有但 ComfyUI 认不出」和「工作流要但实际没有」
  3. **出图底座**：提交工作流、等结果、下载产物

盘点口径：
  - **磁盘**是「实际有什么」
  - **/object_info** 是「ComfyUI 认得出什么」——这是权威
  - 两者都有的 → 可用（ok）
  - 只有磁盘有的 → 未验证（unverified）：ComfyUI 没把它挂到对应节点上
  - 只有 object_info 有的 → 缺失（missing）：ComfyUI 认得出但磁盘上找不到
    （典型是软链断了，或模型在别的根目录）
"""
from __future__ import annotations

import json
import mimetypes
import os
import random
import shutil
import subprocess
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
from pathlib import Path
from typing import Any

from . import paths

MODEL_EXTS = {".safetensors", ".gguf", ".pt", ".pth", ".bin", ".ckpt", ".sft", ".onnx", ".bin"}

# ComfyUI 的**内建**伪模型：不是磁盘文件，枚举里天生有。
# 遇到它们不能报「缺失」——那是误报。
BUILTIN_PSEUDO_MODELS = {
    "pixel_space",          # VAELoader 的内建像素空间 VAE
}


# ---------------------------------------------------------------- 基础通信

def _timeout() -> float:
    return float(os.environ.get("IMAGEGEN_COMFY_TIMEOUT", "30"))


def api_get(path: str, timeout: float | None = None) -> Any:
    url = paths.comfy_url(path)
    req = urllib.request.Request(url, method="GET")
    with urllib.request.urlopen(req, timeout=timeout or _timeout()) as r:
        body = r.read().decode("utf-8")
    try:
        return json.loads(body)
    except json.JSONDecodeError:
        return body


def api_post(path: str, payload: dict, timeout: float | None = None) -> Any:
    url = paths.comfy_url(path)
    data = json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(
        url, data=data, headers={"Content-Type": "application/json"}
    )
    with urllib.request.urlopen(req, timeout=timeout or _timeout()) as r:
        body = r.read().decode("utf-8")
    return json.loads(body) if body else {}


def upload_image(file_path: str | Path, overwrite: bool = True) -> str:
    """把本地图片传到 ComfyUI 的 input 目录，返回可用名。"""
    p = Path(file_path)
    name = p.name
    boundary = "----DSHBOUND" + str(random.randint(10**8, 10**9))
    body = b"".join([
        f"--{boundary}\r\n".encode(),
        f'Content-Disposition: form-data; name="image"; filename="{name}"\r\n'.encode(),
        b"Content-Type: application/octet-stream\r\n\r\n",
        p.read_bytes(),
        f"\r\n--{boundary}--\r\n".encode(),
    ])
    req = urllib.request.Request(
        paths.comfy_url("/upload/image"),
        data=body,
        headers={"Content-Type": f"multipart/form-data; boundary={boundary}"},
    )
    with urllib.request.urlopen(req, timeout=180) as r:
        out = json.loads(r.read().decode("utf-8"))
    return out.get("name") or f"{out.get('subfolder', '')}/{name}"


# ---------------------------------------------------------------- 管控

def health() -> dict[str, Any]:
    """ComfyUI 探活。返回带细节的状态字典。"""
    t0 = time.perf_counter()
    try:
        stats = api_get("/system_stats", timeout=6)
    except Exception as e:      # noqa: BLE001
        return {
            "alive": False,
            "url": paths.COMFY_API,
            "message": f"连不上：{e}",
            "latency_ms": round((time.perf_counter() - t0) * 1000, 1),
        }
    system = stats.get("system", {}) if isinstance(stats, dict) else {}
    devices = stats.get("devices", []) if isinstance(stats, dict) else []
    return {
        "alive": True,
        "url": paths.COMFY_API,
        "version": system.get("comfyui_version", ""),
        "os": system.get("os", ""),
        "python": system.get("python_version", ""),
        "ram_total": system.get("ram_total", 0),
        "ram_free": system.get("ram_free", 0),
        "devices": [
            {"name": d.get("name", ""), "type": d.get("type", ""),
             "vram_total": d.get("vram_total", 0), "vram_free": d.get("vram_free", 0)}
            for d in devices
        ],
        "message": "在线",
        "latency_ms": round((time.perf_counter() - t0) * 1000, 1),
    }


def start_comfy() -> dict[str, Any]:
    """启动 ComfyUI。

    ComfyUI 本体在原目录（397MB，不搬）。这里只负责把它拉起来。
    优先用工作台已有的启动脚本 `start_comfyui.sh`。
    """
    script = paths.COMFY_HOME.parent / "start_comfyui.sh"
    if not script.exists():
        return {"ok": False, "message": f"找不到启动脚本：{script}"}
    # 已经在跑就别重复起
    if health().get("alive"):
        return {"ok": True, "message": "ComfyUI 已在运行"}
    try:
        subprocess.Popen(
            ["/bin/bash", str(script)],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            start_new_session=True,
        )
    except OSError as e:
        return {"ok": False, "message": f"启动失败：{e}"}
    # 等它起来
    for _ in range(40):
        time.sleep(1.5)
        if health().get("alive"):
            return {"ok": True, "message": "ComfyUI 已启动"}
    return {"ok": False, "message": "启动了但 60 秒内没连上，看 logs/comfyui.log"}


def stop_comfy() -> dict[str, Any]:
    """停 ComfyUI。"""
    pid_file = Path("/tmp/comfyui.pid")
    killed = False
    if pid_file.exists():
        try:
            pid = int(pid_file.read_text().strip())
            os.kill(pid, 15)
            killed = True
        except (OSError, ValueError):
            pass
    # 兜底：按端口找
    try:
        out = subprocess.run(
            ["lsof", "-ti", ":8188"], capture_output=True, text=True, timeout=5
        )
        for line in out.stdout.split():
            try:
                os.kill(int(line), 15)
                killed = True
            except (OSError, ValueError):
                pass
    except (OSError, subprocess.SubprocessError):
        pass
    return {"ok": True, "message": "已停止" if killed else "没有在运行的 ComfyUI 进程"}


# ---------------------------------------------------------------- 模型盘点

def scan_disk() -> list[dict[str, Any]]:
    """扫真实模型目录，返回磁盘上实际有的模型文件。

    扫两处：
      1. 共享模型库 ``MODEL_ROOT``（绝大多数权重）
      2. ComfyUI 安装树自己的 ``models/``（xlabs ipadapters 等少数没进共享库的）
    """
    root = paths.MODEL_ROOT
    out: list[dict[str, Any]] = []
    seen: set[str] = set()

    def _collect(d: Path, kind: str, enum_prefix: str = "") -> None:
        if not d.exists():
            return
        for p in sorted(d.rglob("*")):
            if not p.is_file() or p.suffix.lower() not in MODEL_EXTS:
                continue
            if p.stat().st_size == 0:
                continue
            if str(p) in seen:
                continue
            seen.add(str(p))
            try:
                enum_rel = p.relative_to(d)
            except ValueError:
                enum_rel = Path(p.name)
            enum_name = str(enum_rel) if not enum_prefix else f"{enum_prefix}/{enum_rel}"
            out.append({
                "kind": kind,
                "filename": enum_name,
                "basename": p.name,
                "path": str(p),
                "size_bytes": p.stat().st_size,
                "enum_name": enum_name,
            })

    for kind_dir, kind in paths.DIR_KIND.items():
        _collect(root / kind_dir, kind)

    # ComfyUI 安装树自己的 models/（不在共享库里但 ComfyUI 认得的）
    comfy_models = paths.COMFY_HOME / "models"
    if comfy_models.exists():
        _collect(comfy_models / "xlabs" / "ipadapters", "ipadapter")
        _collect(comfy_models / "xlabs" / "loras", "lora", "xlabs")
        _collect(comfy_models / "unet", "unet")
        _collect(comfy_models / "checkpoints", "checkpoint")
    return out


def comfy_enums() -> dict[str, dict[str, Any]]:
    """从 /object_info 拿 ComfyUI 实际认得的模型名（权威）。"""
    try:
        oi = api_get("/object_info", timeout=60)
    except Exception:      # noqa: BLE001
        return {}
    if not isinstance(oi, dict):
        return {}
    out: dict[str, dict[str, Any]] = {}
    for node, (key, kind) in paths.COMFY_NODES.items():
        node_info = oi.get(node)
        if not isinstance(node_info, dict):
            continue
        req = node_info.get("input", {}).get("required", {})
        if key not in req:
            continue
        raw = req[key]
        values = raw[0] if isinstance(raw, (list, tuple)) else None
        # 组合枚举（COMBO）：真正的文件名在第二个元素的 options 里
        if values == "COMBO" and len(raw) > 1 and isinstance(raw[1], dict):
            options = raw[1].get("options") or []
            for v in options:
                if not isinstance(v, str):
                    continue
                out.setdefault(v, {"kind": kind, "nodes": []})
                out[v]["nodes"].append(node)
            continue
        if not isinstance(values, list):
            continue
        for v in values:
            if not isinstance(v, str):
                continue
            out.setdefault(v, {"kind": kind, "nodes": []})
            out[v]["nodes"].append(node)
    return out


def probe_ipadapter() -> dict[str, Any]:
    """检查 IP-Adapter 权重的**结构**是否与 LoadFluxIPAdapter 节点匹配。

    实测坑：ComfyUI 装树里曾放着一份 5.29GB 的 ip-adapter.safetensors，
    它的 proj 是 Sequential（`ip_adapter_proj_model.proj.0.weight`），
    而节点要的是单个 Linear（`ip_adapter_proj_model.proj.weight`），
    结果一跑就 KeyError —— 表面看「模型在」，实际用不了。

    这里按节点源码需要的键名去读一次头部，提前发现这类「结构不对」的模型。
    """
    target = paths.COMFY_HOME / "models" / "xlabs" / "ipadapters" / "ip-adapter.safetensors"
    if not target.exists():
        return {"ok": False, "message": f"找不到 IP-Adapter：{target}"}
    try:
        import json as _json

        with open(target, "rb") as f:
            n = int.from_bytes(f.read(8), "little")
            hdr = _json.loads(f.read(n).decode("utf-8"))
        keys = [k for k in hdr if k.startswith("ip_adapter_proj_model")]
        if not keys:
            return {"ok": False, "message": "权重里没有 ip_adapter_proj_model，结构不对"}
        if "ip_adapter_proj_model.proj.weight" in keys:
            return {"ok": True, "message": "结构正确（单个 Linear proj）",
                    "file": str(target), "size_bytes": target.stat().st_size}
        if "ip_adapter_proj_model.proj.0.weight" in keys:
            return {
                "ok": False,
                "message": ("结构不对：proj 是 Sequential（proj.0.weight），"
                            "而 LoadFluxIPAdapter 要单个 Linear（proj.weight）—— 一跑就 KeyError"),
                "file": str(target),
                "size_bytes": target.stat().st_size,
            }
        return {"ok": False, "message": f"proj 结构不认识：{keys[:4]}", "file": str(target)}
    except Exception as e:      # noqa: BLE001
        return {"ok": False, "message": f"读取失败：{e}", "file": str(target)}


def probe_ipadapter_pairing() -> dict[str, Any]:
    """检查 IP-Adapter 权重与 CLIP-Vision 的**维度配对**。

    实测坑：IP-Adapter 的 ``proj.weight`` 是 ``[16*4096, 768]``，要求视觉编码器
    输出 **768 维**（clip-vit-large-patch14 的 visual_projection）。
    换成 ViT-H-14（1280 维）就会在投影时炸：
    ``mat1 and mat2 shapes cannot be multiplied (1x1024 and 768x16384)``。
    """
    ipa = probe_ipadapter()
    if not ipa.get("ok"):
        return {"ok": False, "message": ipa.get("message", "")}
    # 读 IP-Adapter 的 proj.weight 形状，推算需要的输入维度
    try:
        import json as _json
        import struct

        target = Path(ipa["file"])
        with open(target, "rb") as f:
            n = int.from_bytes(f.read(8), "little")
            hdr = _json.loads(f.read(n).decode("utf-8"))
            need_dim = _tensor_shape(hdr, target, "ip_adapter_proj_model.proj.weight")
            if need_dim is None:
                return {"ok": True, "message": ipa.get("message", ""),
                        "note": "读不出 proj.weight 形状"}
            rows, cols = need_dim
            need_dim = cols          # nn.Linear: weight [out, in] → in = cols
            n_tokens = rows // 4096
    except Exception as e:      # noqa: BLE001
        return {"ok": True, "message": ipa.get("message", ""), "note": f"维度探测失败：{e}"}

    # 查各个 clip_vision 的 visual_projection 输出维度
    cv_root = paths.MODEL_ROOT / "clip_vision"
    candidates: list[dict[str, Any]] = []
    if cv_root.exists():
        for p in sorted(cv_root.rglob("*.safetensors")):
            if p.stat().st_size == 0:
                continue
            dim = _vision_out_dim(p)
            candidates.append({
                "file": str(p.relative_to(cv_root)),
                "out_dim": dim,
                "match": dim == need_dim,
            })
    good = [c for c in candidates if c["match"]]
    return {
        "ok": bool(good),
        "message": (
            f"IP-Adapter 需要 {need_dim} 维视觉输出，"
            + (f"匹配：{good[0]['file']}" if good else f"但没找到匹配的 clip_vision")
        ),
        "need_dim": need_dim,
        "num_tokens": n_tokens,
        "candidates": candidates,
        "recommended": good[0]["file"] if good else None,
    }


def _tensor_shape(hdr: dict, path: Path, key: str) -> tuple[int, int] | None:
    """从 safetensors 头部读一个张量的形状 (rows, cols)。

    safetensors 的 header 里直接带 ``shape``，不用读数据区。
    """
    info = hdr.get(key)
    if not isinstance(info, dict):
        return None
    shape = info.get("shape")
    if not isinstance(shape, list) or len(shape) < 2:
        return None
    return int(shape[-2]), int(shape[-1])


def _vision_out_dim(path: Path) -> int | None:
    """读 clip_vision 的视觉输出维度。"""
    try:
        import json as _json

        with open(path, "rb") as f:
            n = int.from_bytes(f.read(8), "little")
            hdr = _json.loads(f.read(n).decode("utf-8"))
        for key in ("visual_projection.weight", "vision_model.visual_projection.weight"):
            sh = _tensor_shape(hdr, path, key)
            if sh:
                return sh[0]
        # 没有 visual_projection 就用最后一层隐藏维度（近似）
        for key in hdr:
            if "encoder.layers" in key and key.endswith("output.dense.weight"):
                sh = _tensor_shape(hdr, path, key)
                if sh:
                    return sh[0]
    except Exception:      # noqa: BLE001
        return None
    return None


def inventory() -> dict[str, Any]:
    """做一次完整的模型盘点：磁盘 × ComfyUI 枚举 × 工作流需求。

    返回：
      models    规整后的模型清单
      summary   各状态计数
      missing   缺失告警（工作流要但实际没有 / ComfyUI 认得出但磁盘找不到）
      orphan    孤儿（磁盘有但 ComfyUI 认不出）
    """
    disk = scan_disk()
    enums = comfy_enums()

    # 磁盘 → 枚举名匹配
    models: list[dict[str, Any]] = []
    seen_ids: set[str] = set()

    def add_model(*, name: str, kind: str, filename: str, path: str,
                  size_bytes: int, supports: list[str], status: str,
                  note: str = "", nodes: list[str] | None = None) -> None:
        mid = f"{kind}:{filename}"
        if mid in seen_ids:
            return
        seen_ids.add(mid)
        models.append({
            "id": mid,
            "name": name,
            "kind": kind,
            "filename": filename,
            "path": path,
            "size_bytes": size_bytes,
            "supports": supports,
            "status": status,
            "note": note,
            "nodes": nodes or [],
            "last_checked": time.strftime("%Y-%m-%d %H:%M:%S"),
        })

    # 1) 磁盘有的
    disk_by_enum: dict[str, dict[str, Any]] = {}
    for d in disk:
        disk_by_enum.setdefault(d["enum_name"], d)

    for d in disk:
        enum = enums.get(d["enum_name"])
        if enum:
            status = "ok"
            note = "ComfyUI 已识别"
            nodes = enum["nodes"]
        else:
            # 磁盘有但 ComfyUI 枚举里没有 —— 多半是没挂到任何节点上
            status = "unverified"
            note = "磁盘有，但 ComfyUI 当前节点枚举里认不出"
            nodes = []
        add_model(
            name=Path(d["basename"]).stem.replace("_", " ").strip().title(),
            kind=d["kind"],
            filename=d["enum_name"],
            path=d["path"],
            size_bytes=d["size_bytes"],
            supports=_infer_supports(d["kind"], d["enum_name"], enums),
            status=status,
            note=note,
            nodes=nodes,
        )

    # 2) ComfyUI 认得出但磁盘扫不到的（软链断了 / 别的根目录）
    for enum_name, info in enums.items():
        if enum_name in disk_by_enum:
            continue
        if enum_name in seen_ids:
            continue
        # ComfyUI 的内建伪模型（pixel_space 之类）本来就不是磁盘文件
        if enum_name in BUILTIN_PSEUDO_MODELS:
            add_model(
                name=enum_name,
                kind=info["kind"],
                filename=enum_name,
                path="",
                size_bytes=0,
                supports=_infer_supports(info["kind"], enum_name, enums),
                status="ok",
                note="ComfyUI 内建伪模型（非磁盘文件），无需下载",
                nodes=info["nodes"],
            )
            continue
        add_model(
            name=Path(enum_name).stem.replace("_", " ").strip().title(),
            kind=info["kind"],
            filename=enum_name,
            path="",
            size_bytes=0,
            supports=[],
            status="missing",
            note="ComfyUI 认得出，但真实模型目录里找不到（软链断裂或不在 MODEL_ROOT）",
            nodes=info["nodes"],
        )

    # 3) 工作流需求核对
    missing: list[dict[str, Any]] = []
    for req in paths.REQUIRED_FOR_ENGINES:
        hit = next((m for m in models if m["filename"] == req["filename"]), None)
        if hit is None or hit["status"] == "missing":
            missing.append({
                "engine": req["engine"],
                "kind": req["kind"],
                "filename": req["filename"],
                "note": req["note"],
                "reason": "磁盘上找不到这个模型文件",
            })
        elif hit["status"] == "unverified":
            missing.append({
                "engine": req["engine"],
                "kind": req["kind"],
                "filename": req["filename"],
                "note": req["note"],
                "reason": "文件在，但 ComfyUI 节点枚举里认不出（可能没挂到对应节点）",
            })

    # 3.5) IP-Adapter 权重结构探针（在不在 ≠ 能不能用）
    ipa = probe_ipadapter()
    if not ipa.get("ok"):
        missing.append({
            "engine": "ipadapter",
            "kind": "ipadapter",
            "filename": "ip-adapter.safetensors",
            "note": "FLUX IP-Adapter 锁脸",
            "reason": ipa.get("message", "IP-Adapter 权重结构不对"),
        })
    else:
        pair = probe_ipadapter_pairing()
        if not pair.get("ok"):
            missing.append({
                "engine": "ipadapter",
                "kind": "clip_vision",
                "filename": pair.get("recommended") or "clip-vit-large-patch14/model.safetensors",
                "note": "IP-Adapter 的视觉编码器",
                "reason": pair.get("message", "IP-Adapter 与 clip_vision 维度不匹配"),
            })

    orphan = [m for m in models if m["status"] == "unverified"]

    summary = {
        "total": len(models),
        "ok": sum(1 for m in models if m["status"] == "ok"),
        "unverified": sum(1 for m in models if m["status"] == "unverified"),
        "missing": sum(1 for m in models if m["status"] == "missing"),
        "disk_files": len(disk),
        "comfy_enums": len(enums),
        "by_kind": {},
    }
    for m in models:
        k = m["kind"]
        summary["by_kind"][k] = summary["by_kind"].get(k, 0) + 1

    return {
        "models": sorted(models, key=lambda m: (m["kind"], m["filename"])),
        "summary": summary,
        "missing": missing,
        "orphan": orphan,
        "model_root": str(paths.MODEL_ROOT),
        "model_root_exists": paths.MODEL_ROOT.exists(),
        "comfy_api": paths.COMFY_API,
        "checked_at": time.strftime("%Y-%m-%d %H:%M:%S"),
    }


def _infer_supports(kind: str, filename: str, enums: dict) -> list[str]:
    """推断模型支持的能力。"""
    sup: list[str] = []
    low = filename.lower()
    if kind == "checkpoint":
        sup = ["t2i", "i2i"]
        if "flux" in low:
            sup.append("ipadapter")
    elif kind == "unet":
        sup = ["t2i"]
        if "wan" in low:
            sup = ["video"]
        if "z_image" in low:
            sup = ["t2i"]
    elif kind == "diffusion_model":
        sup = ["t2i"]
    elif kind in ("clip", "text_encoder"):
        sup = ["text_encode"]
    elif kind == "vae":
        sup = ["vae"]
    elif kind == "lora":
        sup = ["style"]
        if "xuebao" in low or "character" in low:
            sup.append("character")
        if "uso" in low:
            sup.append("character")
    elif kind == "ipadapter":
        sup = ["ipadapter", "character"]
    elif kind == "clip_vision":
        sup = ["ipadapter", "character"]
    elif kind == "model_patch":
        sup = ["character"]
    elif kind == "upscale":
        sup = ["upscale"]
    elif kind == "controlnet":
        sup = ["controlnet"]
    return sup


# ---------------------------------------------------------------- 出图底座

def queue_prompt(workflow: dict, client_id: str | None = None) -> str:
    """提交工作流，返回 prompt_id。

    ``client_id`` 由调用方给定时，可以用同一个 id 连 WebSocket 收进度事件。
    """
    try:
        out = api_post(
            "/prompt",
            {"prompt": workflow, "client_id": client_id or str(uuid.uuid4())},
        )
    except urllib.error.HTTPError as e:
        body = e.read().decode("utf-8", "replace")
        raise RuntimeError(f"提交失败 HTTP {e.code}：{body[:1500]}") from None
    if out.get("node_errors"):
        raise RuntimeError(
            "节点错误：" + json.dumps(out["node_errors"], ensure_ascii=False)[:1500]
        )
    pid = out.get("prompt_id")
    if not pid:
        raise RuntimeError(f"没拿到 prompt_id：{out}")
    return pid


def wait_history(prompt_id: str, timeout: float = 1800.0,
                 should_stop: Any = None) -> dict:
    """等出图完成，返回 history 条目。

    ComfyUI 执行失败时 history 里会带 ``status.status_str == "error"``，
    这里要把它翻译成可读的错误，而不是笼统的「没有输出图像」。

    ``should_stop`` 返回 True 时立刻抛「已取消」——用户点了取消不能干等半小时。
    """
    deadline = time.time() + timeout
    while time.time() < deadline:
        if should_stop and should_stop():
            raise RuntimeError("已取消")
        try:
            h = api_get(f"/history/{prompt_id}", timeout=30)
        except Exception:      # noqa: BLE001
            h = {}
        if isinstance(h, dict) and prompt_id in h:
            entry = h[prompt_id]
            err = _exec_error(entry)
            if err:
                raise RuntimeError(f"ComfyUI 执行失败：{err}")
            return entry
        time.sleep(1.2)
    raise TimeoutError(f"等待出图超时（{int(timeout)}s）")


def _exec_error(entry: dict) -> str | None:
    """从 history 条目里提取执行错误信息。"""
    status = entry.get("status") or {}
    if status.get("status_str") != "error":
        return None
    parts: list[str] = []
    for m in (status.get("messages") or []):
        # ComfyUI 的消息格式：["execution_error", {exc_type, exc_message, node_id, ...}]
        if isinstance(m, (list, tuple)) and len(m) >= 2 and isinstance(m[1], dict):
            info = m[1]
            exc = info.get("exc_message") or info.get("exc_type") or ""
            node = info.get("node_id") or info.get("node_type") or ""
            parts.append(f"{node}: {exc}".strip(" :"))
        elif isinstance(m, str):
            parts.append(m)
    return " | ".join(p for p in parts if p) or "未知错误"


def download_output(history: dict, out_path: str | Path) -> Path:
    """从 history 里把图片下载到本地。"""
    out = Path(out_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    for node_out in (history.get("outputs") or {}).values():
        for img in (node_out.get("images") or []):
            url = paths.comfy_url(
                "/view?filename={}&subfolder={}&type={}".format(
                    urllib.parse.quote(img.get("filename", "")),
                    urllib.parse.quote(img.get("subfolder", "")),
                    urllib.parse.quote(img.get("type", "output")),
                )
            )
            with urllib.request.urlopen(url, timeout=300) as r:
                out.write_bytes(r.read())
            return out
    raise RuntimeError(
        "没有输出图像：" + json.dumps(history.get("outputs", {}), ensure_ascii=False)[:600]
    )


def interrupt() -> dict[str, Any]:
    """中断当前排队/执行的任务。"""
    try:
        api_post("/interrupt", {})
        return {"ok": True, "message": "已请求中断"}
    except Exception as e:      # noqa: BLE001
        return {"ok": False, "message": str(e)}


def cancel_prompt(prompt_id: str) -> dict[str, Any]:
    """精确取消某一个 prompt：在跑就中断，在排队就从队列删掉。"""
    if not prompt_id:
        return {"ok": False, "message": "没有 prompt_id"}
    try:
        q = api_get("/queue", timeout=10)
    except Exception as e:      # noqa: BLE001
        return {"ok": False, "message": str(e)}
    running = [
        item for item in (q.get("queue_running") or [])
        if isinstance(item, (list, tuple)) and len(item) > 1 and item[1] == prompt_id
    ]
    pending = [
        item for item in (q.get("queue_pending") or [])
        if isinstance(item, (list, tuple)) and len(item) > 1 and item[1] == prompt_id
    ]
    try:
        if running:
            api_post("/interrupt", {})
            return {"ok": True, "message": "已中断正在执行的任务"}
        if pending:
            api_post("/queue", {"delete": [prompt_id]})
            return {"ok": True, "message": "已从队列移除"}
    except Exception as e:      # noqa: BLE001
        return {"ok": False, "message": str(e)}
    return {"ok": False, "message": "任务已经不在队列里"}


def queue_status() -> dict[str, Any]:
    """队列状态。"""
    try:
        q = api_get("/queue", timeout=10)
    except Exception as e:      # noqa: BLE001
        return {"running": 0, "pending": 0, "error": str(e)}
    return {
        "running": len(q.get("queue_running") or []),
        "pending": len(q.get("queue_pending") or []),
    }


def content_type_for(path: Path) -> str:
    """按扩展名猜 MIME；没扩展名时嗅探文件头（上传的图可能没有后缀）。"""
    ctype = mimetypes.guess_type(str(path))[0]
    if ctype and ctype != "application/octet-stream":
        return ctype
    try:
        head = Path(path).read_bytes()[:16]
    except OSError:
        return ctype or "application/octet-stream"
    if head.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    if head.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    if head[:4] == b"RIFF" and head[8:12] == b"WEBP":
        return "image/webp"
    if head[:6] in (b"GIF87a", b"GIF89a"):
        return "image/gif"
    if head.startswith(b"BM"):
        return "image/bmp"
    return ctype or "application/octet-stream"


# ---------------------------------------------------------------- 进度事件

# 节点 class_type → 给用户看的中文阶段名
NODE_STAGE = {
    "CheckpointLoaderSimple": "加载主模型",
    "UNETLoader": "加载主模型",
    "UnetLoaderGGUF": "加载主模型",
    "DualCLIPLoader": "加载文本编码器",
    "DualCLIPLoaderGGUF": "加载文本编码器",
    "CLIPLoader": "加载文本编码器",
    "VAELoader": "加载 VAE",
    "CLIPTextEncode": "编码提示词",
    "ConditioningZeroOut": "编码提示词",
    "ModelSamplingFlux": "配置采样器",
    "LoraLoaderModelOnly": "加载 LoRA",
    "LoraLoader": "加载 LoRA",
    "LoadImage": "读取图片",
    "LoadFluxIPAdapter": "锁脸：注入参考图",
    "IPAdapterModelLoader": "锁脸：加载 IP-Adapter",
    "CLIPVisionLoader": "锁脸：加载视觉编码器",
    "ImageToMask": "准备蒙版",
    "InpaintModelConditioning": "准备蒙版",
    "ConditioningSetArea": "准备画布",
    "VAEEncodeForInpaint": "准备蒙版",
    "KSampler": "采样出图",
    "VAEDecode": "解码图像",
    "SaveImage": "保存成品",
}


def watch_progress(
    prompt_id: str,
    client_id: str,
    workflow: dict,
    on_event,
) -> Any:
    """开一个后台线程听 ComfyUI 的 WebSocket 进度事件。

    ``on_event`` 收到 ``{"stage": str, "value": int, "max": int, "node": str}``。
    返回 ``stop()``；ComfyUI 没开 WebSocket 或库缺失时静默降级（不影响出图）。
    """
    import threading

    stop_flag = threading.Event()
    node_stage = {
        str(nid): NODE_STAGE.get(str(node.get("class_type")), str(node.get("class_type")))
        for nid, node in (workflow or {}).items()
        if isinstance(node, dict)
    }

    def _run() -> None:
        try:
            from websockets.sync.client import connect as ws_connect
        except Exception:      # noqa: BLE001
            return
        url = paths.COMFY_API.replace("http://", "ws://").replace("https://", "wss://")
        url = f"{url}/ws?clientId={urllib.parse.quote(client_id)}"
        try:
            with ws_connect(url, open_timeout=4, close_timeout=1,
                            max_size=None) as ws:
                ws.recv(timeout=6)      # 第一条是 status，丢掉
                while not stop_flag.is_set():
                    try:
                        raw = ws.recv(timeout=1.0)
                    except TimeoutError:
                        continue
                    except Exception:   # noqa: BLE001
                        return
                    try:
                        msg = json.loads(raw) if isinstance(raw, (str, bytes)) else {}
                    except (json.JSONDecodeError, TypeError):
                        continue
                    kind = msg.get("type") or ""
                    data = msg.get("data") or {}
                    if data.get("prompt_id") and data.get("prompt_id") != prompt_id:
                        continue
                    if kind == "progress":
                        node = str(data.get("node") or "")
                        on_event({
                            "stage": ("采样出图" if node_stage.get(node) == "采样出图"
                                      else node_stage.get(node, "采样出图")),
                            "value": int(data.get("value") or 0),
                            "max": int(data.get("max") or 0),
                            "node": node,
                        })
                    elif kind in ("executing", "execution_start"):
                        node = str(data.get("node") or "")
                        stage = node_stage.get(node)
                        if stage:
                            on_event({"stage": stage, "value": 0, "max": 0, "node": node})
                    elif kind in ("executed", "execution_success", "done"):
                        on_event({"stage": "整理输出", "value": 0, "max": 0, "node": ""})
        except Exception:          # noqa: BLE001
            return

    threading.Thread(target=_run, name=f"comfy-ws-{prompt_id}", daemon=True).start()

    def stop() -> None:
        stop_flag.set()

    return stop
