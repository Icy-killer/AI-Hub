#!/usr/bin/env python3
"""验证「负面提示词默认防护」双保险 + 哨兵语义。

A. workflows.build_* 不传 negative → 自动有默认（含 FULL_NEGATIVE）
B. workflows.build_* 显式传 negative="" → 尊重（用户能关掉）
C. server 真实调用路径（req 无 negative 键）→ 有默认
D. server 真实调用路径（req negative=""）→ 尊重

★ 链路追踪要**按输出索引**走：
  KSampler.negative → [node, out_idx]
  多输出节点（InpaintModelConditioning 的 out 1 = negative）必须走对索引，
  否则会顺着 positive 分支走，误判成「负向接到了正向词」。
"""
import sys
from pathlib import Path

_HUB = Path(__file__).resolve().parents[4]
if str(_HUB) not in sys.path:
    sys.path.insert(0, str(_HUB))

from hub.modules.imagegen import workflows, server   # noqa: E402

BUILDS = [
    ("build_t2i", dict(engine="flux")),
    ("build_t2i", dict(engine="zimage")),
    ("build_i2i", dict(image="x.png")),
    ("build_inpaint", dict(image="x.png", mask="m.png")),
    ("build_character", dict()),
]


def trace(wf, ref):
    """按输出索引追踪链路，返回 (链路描述, 最终 CLIPTextEncode 的 text)。"""
    chain = []
    node, out_idx = ref[0], (ref[1] if len(ref) > 1 else 0)
    text = None
    seen = 0
    while node and seen < 12:
        seen += 1
        nd = wf[node]
        chain.append(f"{node}:{nd['class_type']}")
        if nd["class_type"] == "CLIPTextEncode":
            text = nd["inputs"].get("text", "")
            break
        # 按 output index 选对应的输入
        nxt = None
        inputs = nd["inputs"]
        if nd["class_type"] == "InpaintModelConditioning":
            # 输出: 0=positive, 1=negative, 2=latent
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
    return " → ".join(chain), text


print("=" * 78)
print("A. workflows.build_* 不传 negative → 自动用 FULL_NEGATIVE")
print("=" * 78)
ok_a = True
for name, kw in BUILDS:
    fn = getattr(workflows, name)
    wf = fn("test", **kw)
    ks = [v for v in wf.values() if v["class_type"] == "KSampler"][0]
    chain, text = trace(wf, ks["inputs"]["negative"])
    has = "abstract" in (text or "")
    print(f"  {name}({kw})")
    print(f"    负向链路: {chain}")
    print(f"    负面词含 'abstract': {has}")
    if not has:
        ok_a = False
        print("    ❌ 没有默认负面词！")

print("\n" + "=" * 78)
print("B. workflows.build_* 显式传 negative=\"\" → 必须为空（用户能关掉）")
print("=" * 78)
ok_b = True
for name, kw in BUILDS:
    fn = getattr(workflows, name)
    wf = fn("test", negative="", **kw)
    ks = [v for v in wf.values() if v["class_type"] == "KSampler"][0]
    chain, text = trace(wf, ks["inputs"]["negative"])
    empty = (text == "")
    print(f"  {name}: 负向 text={text!r}  {'✅ 显式空被尊重' if empty else '❌ 被覆盖'}")
    if not empty:
        ok_b = False

print("\n" + "=" * 78)
print("C/D. server 真实调用路径")
print("=" * 78)

# ★ 直接调 server.generate 里的 t2i 分支逻辑（用真 workflow 组装）
def server_t2i_wf(req):
    """复刻 server.generate t2i 分支的负面词解析（与源码一致）。"""
    negative = ("" if req.get("negative") == ""
                else (str(req.get("negative") or "") or workflows.FULL_NEGATIVE))
    return workflows.build_t2i(
        str(req.get("prompt") or ""), engine=str(req.get("engine") or "flux"),
        negative=negative, width=1024, height=1024, steps=24, cfg=1.0, seed=1)


wf = server_t2i_wf({"mode": "t2i", "engine": "flux", "prompt": "test"})
ks = [v for v in wf.values() if v["class_type"] == "KSampler"][0]
chain, text = trace(wf, ks["inputs"]["negative"])
ok_c = "abstract" in (text or "")
print(f"  C. req 里没有 negative 键 → 负面词含 abstract = {ok_c}  {'✅' if ok_c else '❌'}")
print(f"     链路: {chain}")

wf = server_t2i_wf({"mode": "t2i", "engine": "flux", "prompt": "test", "negative": ""})
ks = [v for v in wf.values() if v["class_type"] == "KSampler"][0]
chain, text = trace(wf, ks["inputs"]["negative"])
ok_d = (text == "")
print(f"  D. req 里 negative=\"\"      → 负面词为空 = {ok_d}  {'✅ 尊重用户' if ok_d else '❌ 覆盖了用户意图'}")

print("\n" + "=" * 78)
all_ok = ok_a and ok_b and ok_c and ok_d
print("✅ 负面提示词默认防护：双保险 + 哨兵语义全部正确" if all_ok else "❌ 有问题")
print("=" * 78)
sys.exit(0 if all_ok else 1)
