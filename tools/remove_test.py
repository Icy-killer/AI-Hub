#!/usr/bin/env python3
"""贾虎 AI 工作台 · 「移除应用」流程自检。

用**测试用的假应用**跑完整的移除 → 撤销流程，**绝不动真实的 trading**。

流程：
  1. 备份 registry.yaml
  2. 往注册表塞一个假应用（指向一个临时目录）
  3. 刷新工作台
  4. 点卡片上的「✕ 移除」→ 断言确认框弹出
  5. 选「仅从工作台移除」→ 确认 → 断言卡片消失、撤销条出现
  6. 点「撤销」→ 断言卡片回来
  7. 选「同时删除磁盘文件」→ 断言二次确认条出现、按钮变危险措辞
  8. 取消 → 断言应用还在
  9. 收尾：还原注册表 + 删掉临时目录

用法：
    ~/AI-Hub/.venv/bin/python tools/remove_test.py
    ~/AI-Hub/.venv/bin/python tools/remove_test.py --headed
"""
from __future__ import annotations

import argparse
import json
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import yaml
from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parent.parent
BASE = "http://127.0.0.1:8900"
REGISTRY = ROOT / "registry.yaml"
SHOTS = ROOT / "logs" / "ui-shots"

TEST_ID = "test-remove-dummy"
TEST_NAME = "移除自检假应用"

errors: list[str] = []


def log(msg: str, ok: bool = True) -> None:
    print(f"  {'✅' if ok else '❌'} {msg}")
    if not ok:
        errors.append(msg)


def registry_ids() -> list[str]:
    raw = yaml.safe_load(REGISTRY.read_text(encoding="utf-8"))
    return [a["id"] for a in raw["apps"]]


def reload_registry() -> None:
    """通知工作台重载注册表。"""
    import urllib.request
    req = urllib.request.Request(
        f"{BASE}/api/registry/reload", method="POST", data=b"", headers={}
    )
    with urllib.request.urlopen(req, timeout=10) as r:
        r.read()


def add_dummy(tmpdir: Path) -> None:
    """把假应用加进注册表（text 追加，保留注释）。"""
    block = f"""
  - id: {TEST_ID}
    name: {TEST_NAME}
    category: system
    icon: 🧪
    purpose: 删除功能自检用的假应用
    desc: 临时加的，测完自动撤掉
    kind: native
    path: {tmpdir}
    url: ""
    managed: false
    version: v0.1
    dev_date: "2026-11-26"
"""
    txt = REGISTRY.read_text(encoding="utf-8").rstrip("\n")
    REGISTRY.write_text(txt + "\n" + block, encoding="utf-8")


def remove_dummy() -> None:
    """从注册表文本里摘掉假应用（兜底，正常走 API 移除）。"""
    lines = REGISTRY.read_text(encoding="utf-8").splitlines(keepends=True)
    out, skip = [], False
    for ln in lines:
        s = ln.strip()
        if s.startswith("- id:"):
            skip = (s[len("- id:"):].strip().strip("\"'") == TEST_ID)
        if not skip:
            out.append(ln)
    REGISTRY.write_text("".join(out), encoding="utf-8")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--headed", action="store_true")
    ap.add_argument("--slow", type=int, default=0)
    args = ap.parse_args()

    SHOTS.mkdir(parents=True, exist_ok=True)

    # ---- 备份注册表 ----
    backup = REGISTRY.with_suffix(".yaml.remove-test-backup")
    shutil.copy2(REGISTRY, backup)
    tmpdir = Path(tempfile.mkdtemp(prefix="hub-remove-test-"))

    console_errors: list[str] = []
    try:
        print("\n【准备】注册表 + 假应用")
        before_ids = registry_ids()
        # 只校验「原有应用都在」（数量不写死 —— 用户可能已经移除过别的）
        log(f"注册表原有 {len(before_ids)} 个应用", len(before_ids) >= 1)
        log("原有应用清单已记下（测完要一模一样）", True)

        add_dummy(tmpdir)
        reload_registry()
        after_ids = registry_ids()
        log(f"假应用已加入（{len(after_ids)} 个）", TEST_ID in after_ids)

        with sync_playwright() as pw:
            browser = pw.chromium.launch(
                headless=not args.headed,
                slow_mo=args.slow,
                executable_path=(
                    "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"
                ),
            )
            page = browser.new_page(viewport={"width": 1512, "height": 945})
            page.on("pageerror", lambda e: console_errors.append(f"JS 错误：{e}"))
            page.on("console", lambda m: (
                console_errors.append(f"控制台[{m.type}]：{m.text}")
                if m.type == "error" else None))

            page.route("**/*", lambda route: route.continue_(
                headers={**route.request.headers, "Cache-Control": "no-cache"}))
            page.goto(BASE, wait_until="networkidle")
            page.wait_for_timeout(1200)

            print("\n【1】卡片上有「移除」按钮")
            # 假应用是 native 且在 system 分类 → 切到「系统」看
            page.click('[data-nav="system"]')
            page.wait_for_timeout(700)
            card = page.locator(f'.app-card[data-app="{TEST_ID}"]')
            log("假应用卡片渲染出来", card.count() == 1)

            rm_btn = card.locator('[data-act="remove"]')
            log("卡片上有「✕ 移除」按钮", rm_btn.count() == 1)
            page.screenshot(path=str(SHOTS / "10-remove-btn.png"))

            print("\n【2】点「移除」弹确认框")
            rm_btn.click()
            page.wait_for_timeout(600)
            dlg = page.locator("#removeDialog")
            log("确认框弹出", dlg.count() == 1)
            if dlg.count():
                title = dlg.locator(".rm-dlg-title").inner_text()
                log(f"确认框标题含应用名：{title}", TEST_NAME in title)
                opts = dlg.locator(".rm-opt").count()
                log(f"有两个选项（保留 / 删文件）：{opts}", opts == 2)
                page.screenshot(path=str(SHOTS / "11-remove-dialog.png"))

            print("\n【3】选「仅从工作台移除」并确认")
            dlg.locator('.rm-opt input[value="keep"]').check()
            page.wait_for_timeout(300)
            warn_visible = dlg.locator(".rm-dlg-warn").is_visible()
            log("选「保留」时不显示危险二次确认条", not warn_visible)
            dlg.locator('[data-rm="ok"]').click()
            page.wait_for_timeout(1500)

            log("卡片消失了",
                page.locator(f'.app-card[data-app="{TEST_ID}"]').count() == 0)
            log("注册表里也没了", TEST_ID not in registry_ids())

            undo = page.locator("#undoBar")
            log("底部出现撤销条", undo.count() == 1)
            if undo.count():
                txt = undo.inner_text()
                log(f"撤销条写着应用名：{txt.strip()[:40]}", TEST_NAME in txt)
                page.screenshot(path=str(SHOTS / "12-undo-bar.png"))

            print("\n【4】点「撤销」把应用放回来")
            undo.locator('[data-undo="yes"]').click()
            page.wait_for_timeout(1500)
            log("卡片回来了",
                page.locator(f'.app-card[data-app="{TEST_ID}"]').count() == 1)
            log("注册表里也回来了", TEST_ID in registry_ids())

            print("\n【5】选「同时删除磁盘文件」要有二次确认")
            card2 = page.locator(f'.app-card[data-app="{TEST_ID}"]')
            card2.locator('[data-act="remove"]').click()
            page.wait_for_timeout(600)
            dlg2 = page.locator("#removeDialog")
            log("确认框再次弹出", dlg2.count() == 1)
            dlg2.locator('.rm-opt input[value="purge"]').check()
            page.wait_for_timeout(300)
            log("危险二次确认条出现", dlg2.locator(".rm-dlg-warn").is_visible())
            ok_txt = dlg2.locator('[data-rm="ok"]').inner_text()
            log(f"按钮改成危险措辞：{ok_txt}", "永久删除" in ok_txt)
            page.screenshot(path=str(SHOTS / "13-purge-confirm.png"))

            print("\n【6】取消 —— 应用必须还在")
            dlg2.locator('[data-rm="cancel"]').click()
            page.wait_for_timeout(700)
            log("确认框关了", page.locator("#removeDialog").count() == 0)
            log("应用还在（没误删）", TEST_ID in registry_ids())
            log("磁盘临时目录还在", tmpdir.exists())

            print("\n【7】控制台错误")
            if console_errors:
                for e in console_errors[:12]:
                    print(f"   ⚠️  {e}")
                log(f"有 {len(console_errors)} 条 JS/控制台错误", False)
            else:
                log("没有 JS 错误", True)

            browser.close()

    finally:
        # ---- 收尾：还原注册表、删临时目录 ----
        print("\n【收尾】还原现场")
        if backup.exists():
            shutil.copy2(backup, REGISTRY)
            backup.unlink()
            log("注册表已还原", True)
        remove_dummy()
        try:
            reload_registry()
        except Exception:
            pass
        if tmpdir.exists():
            shutil.rmtree(tmpdir, ignore_errors=True)
        log("临时目录已清理", not tmpdir.exists())

    final_ids = registry_ids()
    print("\n" + "=" * 50)
    print(f"最终注册表 {len(final_ids)} 个应用：{final_ids}")
    # 关键：测完之后原有应用必须一个不少、一个不多
    missing = [i for i in before_ids if i not in final_ids]
    log(f"原有 {len(before_ids)} 个应用一个没少", not missing)
    if missing:
        print(f"   丢了：{missing}")
    log("没留下测试假应用", TEST_ID not in final_ids)
    if errors:
        print(f"❌ {len(errors)} 项未通过：")
        for e in errors:
            print(f"   · {e}")
        return 1
    print("✅ 全部通过")
    return 0


if __name__ == "__main__":
    sys.exit(main())
