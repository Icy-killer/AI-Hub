#!/usr/bin/env python3
"""用 ComfyUI 的 /prompt 接口**只做校验不真出图**（validate 前端）。

ComfyUI 的 /prompt 接受 {"prompt": {...}, "client_id": ...}，
返回 400 + 校验错误说明工作流有问题；返回 prompt_id 说明工作流合法。
★ 用 validate 模式避免真的排队跑 5 分钟。
"""
import json
import sys
import uuid
from pathlib import Path

_HUB = Path(__file__).resolve().parents[4]
if str(_HUB) not in sys.path:
    sys.path.insert(0, str(_HUB))

from hub.modules.imagegen import workflows   # noqa: E402

API = "http://127.0.0.1:8188"


def validate(wf, tag):
    payload = json.dumps({"prompt": wf, "client_id": str(uuid.uuid4())}).encode()
    import urllib.request
    req = urllib.request.Request(f"{API}/prompt", data=payload,
                                 headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            d = json.loads(r.read().decode())
            print(f"  ✅ {tag}: 合法（prompt_id={d.get('prompt_id')}）")
            return True
    except urllib.error.HTTPError as e:
        body = e.read().decode()[:400]
        print(f"  ❌ {tag}: HTTP {e.code} — {body}")
        return False
    except Exception as e:
        print(f"  ⚠️  {tag}: {type(e).__name__} {e}")
        return False


import os
IN = "/Users/jiahu/WorkBuddy/2026-10-26-08-36-38/ai-image/ComfyUI/input"
_files = sorted(os.listdir(IN))
REAL_IMG = next(f for f in _files if f.endswith(".png") and "mask" not in f)
REAL_MASK = next(f for f in _files if "mask" in f and f.endswith(".png"))
print(f"用真实已上传图: {REAL_IMG} / {REAL_MASK}")

print("=" * 78)
print("ComfyUI 工作流合法性校验（不真出图）")
print("=" * 78)

CASES = [
    ("build_t2i(flux)", workflows.build_t2i("a warrior", engine="flux")),
    ("build_t2i(zimage)", workflows.build_t2i("a warrior", engine="zimage")),
    ("build_i2i", workflows.build_i2i("a warrior", image=REAL_IMG)),
    ("build_inpaint", workflows.build_inpaint("a warrior", image=REAL_IMG, mask=REAL_MASK)),
    ("build_character", workflows.build_character("a warrior")),
]

ok = True
for tag, wf in CASES:
    ok = validate(wf, tag) and ok

print("\n" + "=" * 78)
print("✅ 全部工作流合法" if ok else "❌ 有工作流不合法")
print("=" * 78)
sys.exit(0 if ok else 1)
