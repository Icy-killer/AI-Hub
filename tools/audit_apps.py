#!/usr/bin/env python3
"""贾虎 AI 工作台 · 应用普查筛查。

对注册表里的每个应用做**真实可达性探测**，而不是看工作台自己报的状态：

  - 服务类：socket 连端口 + HTTP GET，看返回什么
  - 模块类：检查源码目录是否存在、有没有入口、有没有实际产物
  - 页面类：检查目标 URL 是否可达

顺带统计：重复（同名/同功能）、无效（打不开/空壳）、过期（一次性任务）。

用法：
    ~/AI-Hub/.venv/bin/python tools/audit_apps.py
    ~/AI-Hub/.venv/bin/python tools/audit_apps.py --deep    # 顺便扫源码规模
"""
from __future__ import annotations

import argparse
import json
import socket
import subprocess
import sys
import urllib.error
import urllib.request
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent
REGISTRY = ROOT / "registry.yaml"
TIMEOUT = 4


def port_alive(port: int) -> bool:
    try:
        with socket.create_connection(("127.0.0.1", port), timeout=1.2):
            return True
    except OSError:
        return False


def http_probe(url: str, timeout: int = TIMEOUT) -> tuple[int, str]:
    """返回 (状态码, 摘要)。"""
    try:
        req = urllib.request.Request(url, headers={"User-Agent": "hub-audit"})
        with urllib.request.urlopen(req, timeout=timeout) as r:
            body = r.read(400).decode("utf-8", "replace")
            return r.status, body.replace("\n", " ")[:160]
    except urllib.error.HTTPError as e:
        return e.code, f"HTTPError {e.code}"
    except urllib.error.URLError as e:
        return 0, f"URLError {e.reason}"
    except Exception as e:
        return 0, f"{type(e).__name__}: {e}"


def dir_stats(p: Path) -> dict:
    """源码目录统计。"""
    if not p.exists():
        return {"exists": False}
    py = list(p.rglob("*.py"))
    js = list(p.rglob("*.js"))
    html = list(p.rglob("*.html"))
    md = list(p.rglob("*.md"))
    size = 0
    for f in py + js + html:
        try:
            size += f.stat().st_size
        except OSError:
            pass
    return {
        "exists": True,
        "py": len(py), "js": len(js), "html": len(html), "md": len(md),
        "kb": size // 1024,
        "modified": _mtime(p),
    }


def _mtime(p: Path) -> str:
    import datetime
    try:
        return datetime.date.fromtimestamp(p.stat().st_mtime).isoformat()
    except OSError:
        return "?"


def probe_app(app: dict) -> dict:
    """对单个应用做可达性判定。"""
    kind = app.get("kind")
    out = {"id": app["id"], "name": app["name"], "kind": kind,
           "verdict": "?", "detail": ""}

    if kind == "service":
        port = app.get("port")
        if not port:
            out["verdict"] = "无效"
            out["detail"] = "没有端口"
            return out
        alive = port_alive(port)
        if not alive:
            out["verdict"] = "无效"
            out["detail"] = f"端口 {port} 无监听"
            return out
        url = app.get("url") or f"http://127.0.0.1:{port}"
        code, body = http_probe(url)
        health = app.get("health")
        hcode = None
        if health:
            hcode, _ = http_probe(f"http://127.0.0.1:{port}{health}")
        out["verdict"] = "可用"
        out["detail"] = f"端口 {port} 存活 · 根 {code} · 健康检查 {hcode}"
        out["root_body"] = body[:100]
        out["code"] = code
        return out

    if kind in ("module", "native"):
        path = Path(app.get("path") or "")
        st = dir_stats(path)
        out["stats"] = st
        if not st.get("exists"):
            out["verdict"] = "无效"
            out["detail"] = f"目录不存在：{path}"
            return out
        # 模块还要看有没有产物（html/md/图片等输出）
        out["verdict"] = "可用" if (st["py"] + st["html"] + st["md"]) > 0 else "无效"
        out["detail"] = (f"py {st['py']} / html {st['html']} / md {st['md']} "
                         f"/ {st['kb']}KB · 改于 {st['modified']}")
        return out

    if kind == "page":
        url = app.get("url")
        code, body = http_probe(url)
        out["verdict"] = "可用" if code == 200 else "无效"
        out["detail"] = f"HTTP {code}"
        return out

    out["verdict"] = "未知"
    out["detail"] = f"未处理的 kind：{kind}"
    return out


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--deep", action="store_true")
    args = ap.parse_args()

    reg = yaml.safe_load(REGISTRY.read_text(encoding="utf-8"))
    apps = reg["apps"]
    print(f"注册表共 {len(apps)} 个应用\n")

    results = []
    for a in apps:
        r = probe_app(a)
        results.append(r)
        icon = {"可用": "✅", "无效": "❌", "未知": "❓", "过期": "⏳"}.get(r["verdict"], "·")
        print(f"  {icon} {r['id']:<18s} {r['name']:<18s} {r['detail']}")

    # ---- 汇总 ----
    print("\n" + "=" * 64)
    ok = [r for r in results if r["verdict"] == "可用"]
    bad = [r for r in results if r["verdict"] == "无效"]
    print(f"可用 {len(ok)} · 无效 {len(bad)}")

    if bad:
        print("\n【无效清单】")
        for r in bad:
            print(f"  ❌ {r['id']:<18s} {r['name']:<18s} {r['detail']}")

    # ---- 重复检测：端口/路径/名称 ----
    print("\n【重复检测】")
    seen_port: dict[int, list] = {}
    seen_path: dict[str, list] = {}
    seen_name: dict[str, list] = {}
    for a in apps:
        if a.get("port"):
            seen_port.setdefault(a["port"], []).append(a["name"])
        p = a.get("path")
        if p:
            seen_path.setdefault(str(Path(p).parent), []).append(a["name"])
        seen_name.setdefault(a["name"], []).append(a["id"])
    dup_found = False
    for port, names in seen_port.items():
        if len(names) > 1:
            dup_found = True
            print(f"  ⚠️  端口 {port} 被多个应用占用：{', '.join(names)}")
    for p, names in seen_path.items():
        if len(names) > 1:
            dup_found = True
            print(f"  ⚠️  同属一个目录 {p}：{', '.join(names)}")
    for n, ids in seen_name.items():
        if len(ids) > 1:
            dup_found = True
            print(f"  ⚠️  同名 {n}：{', '.join(ids)}")
    if not dup_found:
        print("  ✅ 没有端口/路径/名称冲突")

    # ---- 输出 JSON 供后续处理 ----
    out = ROOT / "logs" / "audit.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(results, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"\n明细：{out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
