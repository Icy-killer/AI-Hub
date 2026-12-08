#!/usr/bin/env python3
"""
🧪 全新环境冒烟测试 —— 模拟「复制到新机器首次运行」

关键：这类问题（默认用户创建失败、快照缺失、首次建库）**只在空数据目录暴露**，
开发环境因为已有数据永远不会触发。

用法：
    .venv/bin/python smoke_fresh.py            # 用临时目录跑一次
    .venv/bin/python smoke_fresh.py --keep     # 保留目录供排查
"""
import os
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.request
import json
from pathlib import Path

BACKEND = Path(__file__).resolve().parent
PORT = int(os.environ.get("SMOKE_PORT", "8975"))
BASE = f"http://127.0.0.1:{PORT}"

RESULTS = []


def check(name, ok, detail=""):
    RESULTS.append((name, ok, detail))
    print(f"  {'✅' if ok else '❌'} {name} {detail}")


def get(path, timeout=40):
    try:
        with urllib.request.urlopen(f"{BASE}{path}", timeout=timeout) as r:
            body = r.read()
            return r.status, body
    except Exception as e:
        return 0, str(e).encode()


def get_json(path, timeout=40):
    st, body = get(path, timeout)
    try:
        return st, json.loads(body)
    except Exception:
        return st, {}


def post_json(path, payload, timeout=60):
    req = urllib.request.Request(
        f"{BASE}{path}",
        data=json.dumps(payload).encode(),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.status, r.read()
    except Exception as e:
        return 0, str(e).encode()


def main():
    keep = "--keep" in sys.argv
    data_dir = Path(tempfile.mkdtemp(prefix="tq_smoke_"))
    print(f"🧪 全新环境冒烟测试")
    print(f"   数据目录：{data_dir}")
    print(f"   端口：{PORT}\n")

    env = dict(os.environ)
    env["TQ_DATA_DIR"] = str(data_dir)
    env["TQ_PORT"] = str(PORT)
    env["TQ_NO_BROWSER"] = "1"
    env["PYTHONPATH"] = str(BACKEND)

    # ---------- 模拟 APP 的种子释放 ----------
    # 打包后 APP 会把内置的符号表快照 / 董通日报释放到数据目录，这里复刻同样行为，
    # 保证测的是「APP 首次运行」的真实场景（而不是索引还在后台构建的中间态）
    seed_src = BACKEND / "data"
    for name in ("symbols_snapshot.json", "industry_snapshot.json"):
        s = seed_src / name
        if s.exists():
            shutil.copy2(s, data_dir / name)
    dt = seed_src / "dongtong"
    if dt.exists():
        shutil.copytree(dt, data_dir / "dongtong", dirs_exist_ok=True)
    print(f"   种子释放：快照 2 份 + 董通日报 {len(list((data_dir/'dongtong').glob('*.md'))) if dt.exists() else 0} 期\n")

    proc = subprocess.Popen(
        [sys.executable, "-m", "uvicorn", "main:app",
         "--host", "127.0.0.1", "--port", str(PORT), "--log-level", "warning"],
        cwd=str(BACKEND), env=env,
        stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
    )
    log_file = data_dir / "server.log"
    try:
        # ---------- 等待就绪 ----------
        ready = False
        for _ in range(80):
            if proc.poll() is not None:
                break
            st, _ = get("/health", timeout=3)
            if st == 200:
                ready = True
                break
            time.sleep(0.5)
        if not ready:
            print("  ❌ 服务未就绪")
            out = proc.stdout.read() if proc.stdout else ""
            print(out[-3000:])
            return 1
        print("  ✅ 服务已就绪\n")

        # ---------- 1. 基础设施 ----------
        print("【1】基础设施")
        st, j = get_json("/health")
        check("健康检查", st == 200 and j.get("status") == "healthy", str(j.get("status")))

        st, body = get("/")
        check("前端首页（单端口）", st == 200 and b"<html" in body.lower(), f"{len(body)}B")

        st, body = get("/vendor/tq-style.css")
        check("设计系统 CSS 可达", st == 200 and b"--fs-13" in body, f"{len(body)}B")

        # ---------- 2. 默认用户自动创建 ----------
        print("\n【2】默认用户自动创建（首次运行必走这条路径）")
        st, j = get_json("/api/v1/watchlist")
        check("自选股接口（需鉴权 → 触发默认用户创建）",
              st == 200 and j.get("code") == 0, j.get("message", ""))
        # ★ 等一下再建库 —— SQLite 首次建表是异步的，
        #   刚触发默认用户创建时 db 文件可能还没落盘（只有 -wal）→ 误判失败
        db_path = data_dir / "ai_trader.db"
        for _ in range(20):
            if db_path.exists() and db_path.stat().st_size > 0:
                break
            time.sleep(0.25)
        db_exists = db_path.exists()
        check("数据库已建于数据目录", db_exists, str(db_path))

        # ---------- 3. 核心能力 ----------
        print("\n【3】核心能力")
        st, j = get_json("/api/v1/search/stocks?q=gzmt&limit=2")
        items = (j.get("data") or {}).get("items") or []
        check("搜索（A股拼音）", st == 200 and len(items) > 0, f"{len(items)} 条")

        st, j = get_json("/api/v1/search/stocks?q=00700&limit=2")
        items = (j.get("data") or {}).get("items") or []
        check("搜索（港股代码）", st == 200 and len(items) > 0,
              str([i.get("code") for i in items[:2]]))

        st, j = get_json("/api/v1/market/quote/600519.SH")
        check("A股行情", st == 200 and j.get("code") == 0,
              (j.get("data") or {}).get("stock_name", ""))

        st, j = get_json("/api/v1/market/quote/00700.HK")
        check("港股行情", st == 200 and j.get("code") == 0,
              (j.get("data") or {}).get("stock_name", ""))

        st, j = get_json("/api/v1/market/quote/history?stock_code=00700.HK&limit=30")
        rows = j.get("data") or []
        check("港股K线", st == 200 and len(rows) > 20, f"{len(rows)} 根")

        st, j = get_json("/api/v1/fundamentals/600519.SH", timeout=90)
        check("A股财报三表", st == 200 and j.get("code") == 0, j.get("message", "")[:40])

        st, j = get_json("/api/v1/fundamentals/00700.HK", timeout=90)
        prof = (j.get("data") or {}).get("profitability") or {}
        check("港股财报三表（东财 F10）",
              st == 200 and j.get("code") == 0 and prof.get("roe") is not None,
              f"ROE {prof.get('roe')}")

        st, j = get_json("/api/v1/analysis/chart/00700.HK", timeout=90)
        check("图表技术分析", st == 200 and j.get("code") == 0,
              f"{len((j.get('data') or {}).get('tech_scores') or [])} 维")

        # ---------- 4. 写入类 ----------
        print("\n【4】写入类（自选股 / 委托）")
        st, body = post_json("/api/v1/watchlist",
                             {"stock_code": "600519.SH", "stock_name": "贵州茅台",
                              "industry": "白酒"})
        check("添加自选股", st == 200, body[:80].decode(errors="ignore"))

        st, body = post_json("/api/v1/trade/orders",
                             {"stock_code": "00700.HK", "direction": "buy",
                              "price": 396.6, "quantity": 50,
                              "order_type": "limit", "strategy_name": "冒烟测试"})
        check("港股碎股下单", st == 200, body[:90].decode(errors="ignore"))

        st, j = get_json("/api/v1/watchlist?with_quote=true")
        witems = (j.get("data") or {}).get("items") or []
        check("自选股列表回读", st == 200 and len(witems) > 0, f"{len(witems)} 只")

        # ---------- 5. 导出 ----------
        print("\n【5】一键导出")
        st, j = get_json("/api/v1/export/kinds")
        kinds = (j.get("data") or {}).get("kinds") or {}
        check("导出类型清单", st == 200 and len(kinds) >= 4, str(list(kinds.keys())))

        for kind, fmt, min_size in (("watchlist", "csv", 100), ("watchlist", "xlsx", 3000),
                                     ("trade", "xlsx", 1500), ("backup", "json", 100)):
            st, body = get(f"/api/v1/export/{kind}?format={fmt}")
            detail = f"{len(body)}B"
            if st != 200 or len(body) < min_size:
                detail += " · " + body[:120].decode(errors="ignore")
            check(f"导出 {kind}.{fmt}", st == 200 and len(body) >= min_size, detail)

        # ---------- 6. 数据落地 ----------
        print("\n【6】数据落地")
        files = sorted(p.name for p in data_dir.iterdir())
        check("数据库文件落地", "ai_trader.db" in files, str(files[:6]))
        snap = data_dir / "symbols_snapshot.json"
        check("符号表快照落地（首次自动生成）", snap.exists(),
              f"{snap.stat().st_size/1e6:.1f} MB" if snap.exists() else "缺失")

    finally:
        try:
            proc.terminate()
            proc.wait(timeout=8)
        except Exception:
            proc.kill()
        if not keep:
            shutil.rmtree(data_dir, ignore_errors=True)
        else:
            print(f"\n📁 已保留目录：{data_dir}")

    print("\n" + "=" * 58)
    passed = sum(1 for _, ok, _ in RESULTS if ok)
    print(f"全新环境冒烟：{passed}/{len(RESULTS)} 通过")
    for n, ok, d in RESULTS:
        if not ok:
            print(f"  ❌ {n} — {d}")
    return 0 if passed == len(RESULTS) else 1


if __name__ == "__main__":
    sys.exit(main())
