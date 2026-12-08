#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""备份页 UI 验收：进设置→备份还原页，验证服务勾选列表真的出现。

用 Playwright + Chrome（★ 必须指定 executable_path）。
"""
from __future__ import annotations

import sys
from pathlib import Path

from playwright.sync_api import sync_playwright

CHROME = "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"
URL = "http://127.0.0.1:8900"
SHOT = Path("/tmp/bk-ui-check.png")


def main() -> int:
    fails: list[str] = []
    with sync_playwright() as p:
        b = p.chromium.launch(executable_path=CHROME, headless=True)
        pg = b.new_page(viewport={"width": 1440, "height": 1000})
        errs: list[str] = []
        pg.on("pageerror", lambda e: errs.append(str(e)))
        pg.on("console", lambda m: errs.append("console.error: " + m.text)
              if m.type == "error" else None)

        pg.goto(URL, wait_until="networkidle")
        pg.wait_for_timeout(1500)

        # 进设置
        try:
            pg.click("#navSettings", timeout=8000)
        except Exception as e:  # noqa: BLE001
            print("❌ 点不到设置入口:", e)
            return 1
        pg.wait_for_timeout(1200)

        # 切到「备份还原」子标签
        found = False
        for sel in ['[data-settab="backup"]', 'text=备份还原',
                    'text=备份与还原', '[data-tab="backup"]']:
            try:
                el = pg.query_selector(sel)
                if el:
                    el.click()
                    found = True
                    print(f"✅ 点到子标签 {sel}")
                    break
            except Exception:
                continue
        if not found:
            print("❌ 找不到「备份还原」子标签")
            b.close()
            return 1

        pg.wait_for_timeout(2500)

        # ── 检查项 ──
        svcs = pg.query_selector_all(".bk-svc")
        print(f"服务勾选行数: {len(svcs)}")
        if len(svcs) < 10:
            fails.append(f"服务勾选行只有 {len(svcs)} 个（应 ≥10）")

        groups = pg.query_selector_all(".bk-svc-group")
        print(f"分组数: {len(groups)}")
        if len(groups) < 2:
            fails.append(f"分组只有 {len(groups)} 个")

        # 默认勾选：产物层应**不勾**
        nomig = pg.query_selector_all(".bk-svc.nomig")
        print(f"不可迁移项: {len(nomig)}")
        checked_nomig = [e for e in nomig
                         if e.query_selector("input") and e.query_selector("input").is_checked()]
        print(f"  其中被勾选的: {len(checked_nomig)}（应为 0）")
        if checked_nomig:
            fails.append("有不可迁移项被默认勾选了")

        # 体积估算
        est = pg.query_selector("#bkEst")
        est_txt = est.inner_text() if est else "(没有)"
        print(f"体积估算: {est_txt!r}")
        if "估算体积" not in est_txt or "—" == est_txt.strip()[-1:]:
            fails.append(f"体积估算没算出来: {est_txt!r}")

        # 体积数字是否合理
        import re
        m = re.search(r"估算体积\s+([\d.]+\s*[KMGB]?)", est_txt)
        if not m:
            fails.append(f"体积估算里没有大小: {est_txt!r}")
        else:
            print(f"  解析到大小: {m.group(1)}")

        # 每个服务行都该有体积
        no_size = [e for e in svcs if not e.query_selector(".bk-svc-size")]
        if no_size:
            fails.append(f"{len(no_size)} 个服务行没有体积")

        # 工具条按钮
        for act in ["bk-sel-all", "bk-sel-default", "bk-sel-none"]:
            if not pg.query_selector(f'[data-act="{act}"]'):
                fails.append(f"缺按钮 {act}")

        # 进度条容器
        if not pg.query_selector("#bkProgress"):
            fails.append("缺进度条容器")

        # 旧的「打包内容」开关应该已经没了
        for old_id in ["bkDb", "bkModules", "bkHubWeb", "bkModelManifest"]:
            if pg.query_selector(f"#{old_id}"):
                fails.append(f"旧开关还在: #{old_id}")

        # 密钥开关应该还在
        if not pg.query_selector("#bkSecrets"):
            fails.append("密钥开关丢了")

        # 点「全不选」→ 勾选数应归零
        pg.click('[data-act="bk-sel-none"]')
        pg.wait_for_timeout(700)
        n_on = len([e for e in pg.query_selector_all(".bk-svc")
                    if "on" in (e.get_attribute("class") or "")])
        print(f"全不选后勾选数: {n_on}（应为 0）")
        if n_on != 0:
            fails.append(f"全不选后还有 {n_on} 个勾着")

        # 点「只选推荐」→ 应有勾选
        pg.click('[data-act="bk-sel-default"]')
        pg.wait_for_timeout(900)
        n_on2 = len([e for e in pg.query_selector_all(".bk-svc")
                     if "on" in (e.get_attribute("class") or "")])
        print(f"只选推荐后勾选数: {n_on2}（应 > 0）")
        if n_on2 <= 0:
            fails.append("只选推荐后一个都没勾")

        # 切一个勾 → 体积应变化
        est2 = pg.query_selector("#bkEst")
        print(f"最终体积估算: {est2.inner_text() if est2 else '(没有)'}")

        # 截图
        pg.screenshot(path=str(SHOT), full_page=False)
        print(f"截图: {SHOT}")

        if errs:
            print(f"\n页面错误 {len(errs)} 条:")
            for e in errs[:8]:
                print("  ", e)
            fails.append(f"页面有 {len(errs)} 条 JS 错误")

        b.close()

    print("\n" + "=" * 60)
    if fails:
        print(f"❌ 不通过 —— {len(fails)} 项：")
        for f in fails:
            print("   ·", f)
        return 1
    print("✅ 备份页 UI 全部通过")
    return 0


if __name__ == "__main__":
    sys.exit(main())
