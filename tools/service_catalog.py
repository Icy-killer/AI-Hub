#!/usr/bin/env python3
"""贾虎 AI 工作台 · 服务清单（逐个对照用）。

列出**每一个实际在本机跑着的服务**，附带：
  - 端口、进程、启动时间
  - 它属于哪个应用
  - 代码量（说明是不是「真活」）
  - 最近产出
  - 和工作台的关系

用法：
    ~/AI-Hub/.venv/bin/python tools/service_catalog.py
"""
from __future__ import annotations

import json
import socket
import subprocess
import sys
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
REGISTRY = ROOT / "registry.yaml"

# 工作台自己 + 所有已知服务端口
HUB_PORTS = [8900, 8000, 8188, 1235, 8777, 8779, 8790, 8793, 8820, 8801, 8791]


def port_alive(port: int) -> bool:
    try:
        with socket.create_connection(("127.0.0.1", port), timeout=0.8):
            return True
    except OSError:
        return False


def who_listens(port: int) -> str:
    """这个端口是谁在监听。"""
    try:
        out = subprocess.run(
            ["lsof", "-nP", f"-iTCP:{port}", "-sTCP:LISTEN", "-t"],
            capture_output=True, text=True, timeout=6).stdout.strip()
        if not out:
            return ""
        pid = out.splitlines()[0].strip()
        cmd = subprocess.run(
            ["ps", "-p", pid, "-o", "command="],
            capture_output=True, text=True, timeout=6).stdout.strip()
        # 提取有辨识度的部分
        for marker in ("ai-image/ComfyUI", "main.py", "server.py", "serve.py",
                       "LM Studio", "lmstudio", "launcher", "app.py"):
            if marker in cmd:
                return f"{marker}  (pid {pid})"
        return f"pid {pid}"
    except Exception:
        return ""


def started_at(port: int) -> str:
    try:
        out = subprocess.run(
            ["lsof", "-nP", f"-iTCP:{port}", "-sTCP:LISTEN", "-t"],
            capture_output=True, text=True, timeout=6).stdout.strip()
        if not out:
            return "—"
        pid = out.splitlines()[0].strip()
        s = subprocess.run(["ps", "-p", pid, "-o", "lstart="],
                           capture_output=True, text=True, timeout=6).stdout.strip()
        return s.replace("  ", " ") if s else "—"
    except Exception:
        return "—"


def http_title(url: str) -> str:
    import urllib.error
    import urllib.request
    try:
        req = urllib.request.Request(url, headers={"User-Agent": "catalog"})
        with urllib.request.urlopen(req, timeout=4) as r:
            body = r.read(3000).decode("utf-8", "replace")
            import re
            m = re.search(r"<title[^>]*>([^<]{1,60})", body)
            return f"HTTP {r.status}" + (f" · {m.group(1).strip()}" if m else "")
    except urllib.error.HTTPError as e:
        return f"HTTP {e.code}"
    except Exception as e:
        return f"不可达 ({type(e).__name__})"


def code_size(path_str: str) -> str:
    p = Path(path_str)
    if not p.exists():
        return "—"
    py = len(list(p.rglob("*.py")))
    html = len(list(p.rglob("*.html")))
    js = len(list(p.rglob("*.js")))
    total = sum(f.stat().st_size for f in p.rglob("*")
                if f.is_file() and f.suffix in (".py", ".html", ".js"))
    return f"py {py} / html {html} / js {js} · {total//1024}KB"


def main() -> int:
    import yaml
    reg = yaml.safe_load(REGISTRY.read_text(encoding="utf-8"))
    apps = reg["apps"]

    print("=" * 78)
    print("  贾虎 AI 工作台 · 服务清单")
    print("=" * 78)

    rows = []
    for a in apps:
        kind = a.get("kind")
        port = a.get("port")
        entry = {
            "id": a["id"], "name": a["name"], "kind": kind,
            "category": a.get("category"), "port": port,
            "url": a.get("url"), "path": a.get("path"),
        }
        if kind == "service" and port:
            alive = port_alive(port)
            entry["alive"] = alive
            entry["listener"] = who_listens(port) if alive else ""
            entry["started"] = started_at(port) if alive else ""
            entry["http"] = http_title(a.get("url") or f"http://127.0.0.1:{port}") if alive else "未运行"
            entry["code"] = code_size(a["path"]) if a.get("path") else "—"
        elif kind in ("module", "native"):
            entry["alive"] = True
            entry["code"] = code_size(a["path"]) if a.get("path") else "—"
            entry["http"] = "本地模块/应用"
        else:
            entry["alive"] = True
            entry["code"] = "—"
            entry["http"] = http_title(a["url"]) if a.get("url") else "—"
        rows.append(entry)

    # ---- 分组输出 ----
    by_cat: dict[str, list] = {}
    for r in rows:
        by_cat.setdefault(r["category"] or "其他", []).append(r)

    cat_name = {"invest": "投资", "work": "工作", "life": "生活",
                "creation": "创作", "media": "影音", "system": "系统与引擎"}

    for cat in ("invest", "work", "life", "creation", "media", "system"):
        items = by_cat.get(cat)
        if not items:
            continue
        print(f"\n【{cat_name.get(cat, cat)}】")
        for r in items:
            tag = {"service": "服务", "module": "模块", "native": "应用", "page": "网页"}[r["kind"]]
            port_s = f":{r['port']}" if r["port"] else ""
            alive = "●" if r.get("alive") else "○"
            print(f"  {alive} {r['name']:<18s} {tag} {port_s:<7s} {r.get('http','')}")
            if r.get("listener"):
                print(f"       进程: {r['listener']}   启动: {r.get('started','')}")
            if r.get("code") and r["code"] != "—":
                print(f"       代码: {r['code']}")

    # ---- 汇总 ----
    print("\n" + "=" * 78)
    services = [r for r in rows if r["kind"] == "service"]
    alive_s = [r for r in services if r.get("alive")]
    print(f"  注册应用 {len(rows)} 个"
          f"（服务 {len(services)} · 其中在跑 {len(alive_s)}"
          f" · 模块/应用 {len([r for r in rows if r['kind'] in ('module','native')])}"
          f" · 网页 {len([r for r in rows if r['kind']=='page'])}）")

    # 端口占用全景
    print("\n  端口全景：")
    for p in HUB_PORTS:
        if port_alive(p):
            owner = ""
            for r in rows:
                if r.get("port") == p:
                    owner = r["name"]
                    break
            listener = who_listens(p) or ""
            print(f"    {p:<6d} ● {listener:<36s} {owner}")

    out = ROOT / "logs" / "service-catalog.json"
    out.write_text(json.dumps(rows, ensure_ascii=False, indent=2, default=str),
                   encoding="utf-8")
    print(f"\n  明细：{out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
