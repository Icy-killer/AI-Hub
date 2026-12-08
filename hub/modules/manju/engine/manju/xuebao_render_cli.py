"""雪宝关键帧渲染 CLI。

用法：
    python -m manju.xuebao_render_cli render --project 雪宝图书馆 --ipadapter-weight 0.85
    python -m manju.xuebao_render_cli probe --project 雪宝图书馆   # 只测 3 张看效果
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from . import refs, schema
from .xuebao_render import XueBaoRenderer


def project_paths(project: str) -> dict[str, Path]:
    root = Path.home() / ".manju" / "projects" / project
    return {
        "root": root,
        "storyboard": root / "02_storyboard" / "storyboard.json",
        "assets": root / "03_assets",
        "references": root / "03_assets" / "references",
        "keyframes": root / "04_keyframes",
    }


def cmd_render(args: argparse.Namespace) -> int:
    p = project_paths(args.project)
    if not p["storyboard"].exists():
        print(f"❌ 缺少分镜表：{p['storyboard']}", file=sys.stderr)
        return 1

    # 参考图入库（自包含）
    staged = refs.stage_references(p["references"])
    print(f"参考图 {len(staged)} 张：{p['references']}", flush=True)

    r = XueBaoRenderer(ipadapter_weight=args.ipadapter_weight)
    if not args.no_ipadapter and not r.ipadapter_available():
        print("⚠️ IP-Adapter 未就绪（缺 CLIP Vision），退回纯文字锁", flush=True)

    res = r.render_all(p["storyboard"], p["keyframes"], p["references"],
                       only=args.only or None, force=args.force)
    print(json.dumps(res, ensure_ascii=False, indent=2))
    return 0 if res["ok"] else 1


def cmd_probe(args: argparse.Namespace) -> int:
    """只测 3 张不同景别，用来快速判断脸锁得够不够。"""
    p = project_paths(args.project)
    staged = refs.stage_references(p["references"])
    sb = schema.read_json(p["storyboard"])
    shots = {s["id"]: schema.Shot(s) for s in sb["shots"]}

    picks = args.only or ["S04", "S08", "S14"]
    r = XueBaoRenderer(ipadapter_weight=args.ipadapter_weight)
    out = Path(args.out) if args.out else Path("/tmp/xb_probe")
    out.mkdir(parents=True, exist_ok=True)
    made = []
    for sid in picks:
        if sid not in shots:
            continue
        try:
            r.render(shots[sid], out / f"{sid}.png", p["references"])
            made.append(str(out / f"{sid}.png"))
            print(f"  ✅ {sid}", flush=True)
        except Exception as e:  # noqa: BLE001
            print(f"  ❌ {sid}: {e}", file=sys.stderr)
    print(json.dumps({"made": made, "dir": str(out)}, ensure_ascii=False))
    return 0 if made else 1


def cmd_status(args: argparse.Namespace) -> int:
    p = project_paths(args.project)
    if p["storyboard"].exists():
        sb = schema.read_json(p["storyboard"])
        print(f"分镜: {len(sb['shots'])} 镜 / {sb['total_seconds']}s")
    kf = list(p["keyframes"].glob("S*.png"))
    print(f"关键帧: {len(kf)}/{len(schema.read_json(p['storyboard'])['shots']) if p['storyboard'].exists() else '?'}")
    cl = list((p["root"] / "05_clips").glob("*.mp4"))
    print(f"片段: {len(cl)}")
    ref_dir = p["references"]
    print(f"参考图: {len(list(ref_dir.glob('*.jpg'))) if ref_dir.exists() else 0}")
    r = XueBaoRenderer()
    print(f"IP-Adapter: {'✅ 就绪' if r.ipadapter_available() else '❌ 缺 CLIP Vision'}")
    return 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="xuebao")
    sub = ap.add_subparsers(dest="cmd", required=True)

    p = sub.add_parser("render")
    p.add_argument("--project", required=True)
    p.add_argument("--ipadapter-weight", type=float, default=0.85)
    p.add_argument("--only", nargs="*")
    p.add_argument("--force", action="store_true")
    p.add_argument("--no-ipadapter", action="store_true")
    p.set_defaults(func=cmd_render)

    p = sub.add_parser("probe")
    p.add_argument("--project", required=True)
    p.add_argument("--ipadapter-weight", type=float, default=0.85)
    p.add_argument("--only", nargs="*")
    p.add_argument("--out")
    p.set_defaults(func=cmd_probe)

    p = sub.add_parser("status")
    p.add_argument("--project", required=True)
    p.set_defaults(func=cmd_status)

    args = ap.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
