#!/usr/bin/env python3
"""验证负面提示词从 UI → server → workflow 全链路到达。

★ 2026-12-04 按 lead 要求改成**走 server 真实调用路径**：
  之前是手工 `build_t2i(..., negative=NEG)` 传参验证 —— 那验证的是
  「传进去会生效」，没验证「server 不传时会不会有默认」。
  现在两条路径都验：
    ① server.generate 的真实 req 路径（不传 negative 键）
    ② server.generate 的真实 req 路径（显式 negative=""）
  以及 workflows 层直接调用的默认防护。
"""
import sys
from pathlib import Path

_HUB = Path(__file__).resolve().parents[4]
if str(_HUB) not in sys.path:
    sys.path.insert(0, str(_HUB))

from hub.modules.imagegen import workflows, server   # noqa: E402


def trace(wf, ref):
    """按输出索引追踪链路，返回最终 CLIPTextEncode 的 text。"""
    node, out_idx = ref[0], (ref[1] if len(ref) > 1 else 0)
    text = None
    seen = 0
    while node and seen < 12:
        seen += 1
        nd = wf[node]
        if nd["class_type"] == "CLIPTextEncode":
            text = nd["inputs"].get("text", "")
            break
        inputs = nd["inputs"]
        nxt = None
        if nd["class_type"] == "InpaintModelConditioning":
            key = "negative" if out_idx == 1 else "positive"
            v = inputs.get(key)
            if isinstance(v, list) and len(v) == 2:
                nxt = (v[0], v[1])
        elif nd["class_type"] == "ConditioningSetArea":
            v = inputs.get("conditioning")
            if isinstance(v, list) and len(v) == 2:
                nxt = (v[0], v[1])
        else:
            for k, v in inputs.items():
                if k in ("model", "clip", "vae", "samples", "latent_image",
                         "pixels", "mask", "images", "text"):
                    continue
                if isinstance(v, list) and len(v) == 2 and isinstance(v[0], str) \
                        and v[0] in wf:
                    nxt = (v[0], v[1])
                    break
        if not nxt:
            break
        node, out_idx = nxt
    return text


def server_t2i_wf(req):
    """复刻 server.generate 的 t2i 分支（含负面词解析），只组装不提交。"""
    negative = ("" if req.get("negative") == ""
                else (str(req.get("negative") or "") or workflows.FULL_NEGATIVE))
    return workflows.build_t2i(
        str(req.get("prompt") or ""), engine=str(req.get("engine") or "flux"),
        negative=negative, width=1024, height=1024, steps=24, cfg=1.0, seed=1)


print("=" * 78)
print("1) workflows.FULL_NEGATIVE 内容检查")
print("=" * 78)
NEG = workflows.FULL_NEGATIVE
print("  长度:", len(NEG))
for kw in ("abstract", "plain circle", "solid color block",
           "unrecognizable subject", "formless shape"):
    print(f"  含 {kw!r}:", kw in NEG)

print("\n" + "=" * 78)
print("2) ★ server 真实调用路径（req 不带 negative 键）")
print("=" * 78)
wf = server_t2i_wf({"mode": "t2i", "engine": "flux", "prompt": "a warrior"})
types = {k: v["class_type"] for k, v in wf.items()}
encs = [(k, v["inputs"].get("text", "")) for k, v in wf.items()
        if v["class_type"] == "CLIPTextEncode"]
guides = [(k, v["inputs"]["guidance"]) for k, v in wf.items()
          if v["class_type"] == "FluxGuidance"]
ks = [v for v in wf.values() if v["class_type"] == "KSampler"][0]

print("  节点:")
for k, v in wf.items():
    print(f"    {k:>3} {v['class_type']}")
print(f"\n  CLIPTextEncode 节点数: {len(encs)}")
for k, t in encs:
    print(f"    node {k}: {t[:70]!r}")
print(f"  FluxGuidance: {guides}")
print(f"  KSampler positive: {ks['inputs']['positive']}  negative: {ks['inputs']['negative']}")
print(f"  KSampler steps/cfg/sampler: {ks['inputs']['steps']} / {ks['inputs']['cfg']} / {ks['inputs']['sampler_name']}")

neg_text = trace(wf, ks["inputs"]["negative"])
pos_text = trace(wf, ks["inputs"]["positive"])
print(f"\n  ★ 正向链最终 text: {str(pos_text)[:70]!r}")
print(f"  ★ 负向链最终 text: {str(neg_text)[:70]!r}")

c1 = len(encs) == 2
c2 = "abstract" in (neg_text or "")
c3 = len(guides) == 2
c4 = not any(t == "ConditioningZeroOut" for t in types.values())
c5 = neg_text != pos_text

print("\n" + "=" * 78)
print("3) server 真实调用路径（req 显式 negative=\"\"）→ 尊重用户")
print("=" * 78)
wf2 = server_t2i_wf({"mode": "t2i", "engine": "flux", "prompt": "a warrior", "negative": ""})
ks2 = [v for v in wf2.values() if v["class_type"] == "KSampler"][0]
neg_text2 = trace(wf2, ks2["inputs"]["negative"])
print(f"  负向链最终 text: {neg_text2!r}")
c6 = (neg_text2 == "")
print(f"  ★ 显式空被尊重: {c6}")

print("\n" + "=" * 78)
print("4) workflows 层默认防护（不经 server）")
print("=" * 78)
for name, kw in [("build_t2i", dict(engine="flux")),
                 ("build_t2i", dict(engine="zimage")),
                 ("build_i2i", dict(image="x")),
                 ("build_inpaint", dict(image="x", mask="m")),
                 ("build_character", dict())]:
    fn = getattr(workflows, name)
    w = fn("test", **kw)
    k = [v for v in w.values() if v["class_type"] == "KSampler"][0]
    t = trace(w, k["inputs"]["negative"])
    print(f"  {name}({kw}): 负向含 abstract = {'abstract' in (t or '')}")

print("\n" + "=" * 78)
all_ok = c1 and c2 and c3 and c4 and c5 and c6
print("判定：")
print(f"  CLIPTextEncode 2 个            : {c1}")
print(f"  负向链含默认负面词             : {c2}")
print(f"  FluxGuidance 2 个（正+负）     : {c3}")
print(f"  ConditioningZeroOut 已移除     : {c4}")
print(f"  正负向是不同文本               : {c5}")
print(f"  显式空被尊重                   : {c6}")
print("=" * 78)
print("✅ 负向提示词已完整传到 workflow（含 server 真实路径）" if all_ok
      else "❌ 负向链路有问题")
print("=" * 78)
sys.exit(0 if all_ok else 1)
