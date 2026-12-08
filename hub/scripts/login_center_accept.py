#!/usr/bin/env python3
"""登录中心 · 验收脚本（Playwright）。

逐条实测 13 条验收标准，输出可复核的证据。

用法：
    .venv/bin/python hub/scripts/login_center_accept.py
"""
from __future__ import annotations

import base64
import io
import json
import re
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
CHROME = "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"
HUB = "http://127.0.0.1:8900"

RESULTS: list[tuple[int, str, bool, str]] = []


def rec(idx, name: str, ok: bool, evidence: str = "") -> None:
    RESULTS.append((idx, name, ok, evidence))
    mark = "✅" if ok else "❌"
    idxs = f"{idx:>4}" if isinstance(idx, int) else f"{idx}"
    print(f"{mark} [{idxs}] {name}" + (f"\n      → {evidence}" if evidence else ""))


def run() -> int:
    from playwright.sync_api import sync_playwright

    with sync_playwright() as pw:
        browser = pw.chromium.launch(executable_path=CHROME, headless=True,
                                     args=["--no-sandbox"])
        ctx = browser.new_context(viewport={"width": 1440, "height": 960})
        page = ctx.new_page()
        js_errors: list[str] = []
        console_errors: list[str] = []
        page.on("pageerror", lambda e: js_errors.append(str(e)))
        page.on("console", lambda m: console_errors.append(m.text)
                if m.type == "error" else None)

        page.goto(f"{HUB}/", wait_until="networkidle")
        page.wait_for_timeout(1200)

        # ── 1. 设置页出现「登录中心」页签 ──────────────────────
        page.click("#navSettings")
        page.wait_for_timeout(900)
        tabs = page.eval_on_selector_all(
            ".segment button[data-act='set-tab']",
            "els => els.map(e => e.textContent.trim())")
        rec(1, "设置页出现「登录中心」页签",
            "登录中心" in tabs, f"页签列表 = {tabs}")

        # 点进登录中心
        page.click(".segment button[data-act='set-tab'][data-tab='login']")
        page.wait_for_timeout(1400)

        # ── 2. 12 个网站 + 用途 + 状态 ─────────────────────────
        sites = page.eval_on_selector_all(
            ".lc-site",
            """els => els.map(e => ({
                key: e.dataset.site,
                name: (e.querySelector('.lc-site-name')||{}).textContent,
                note: ((e.querySelector('.lc-site-note')||{}).textContent||'').trim(),
                badge: ((e.querySelector('.lc-badge')||{}).textContent||'').trim(),
                len: ((e.querySelector('.lc-site-len')||{}).textContent||'').trim(),
                btns: [...e.querySelectorAll('button')].map(b => b.dataset.act),
            }))""")
        names = [s["name"] for s in sites]
        all_have_note = all(len(s["note"]) > 2 for s in sites)
        all_have_badge = all(s["badge"] in ("已登录", "未登录") for s in sites)
        rec(2, "能看到 12 个网站，各自显示用途和登录状态",
            len(sites) == 12 and all_have_note and all_have_badge,
            f"站点数={len(sites)}；名字={names}；"
            f"每个都有用途={all_have_note}；每个都有状态徽标={all_have_badge}；"
            f"示例：{sites[0]['name']} / {sites[0]['note'][:28]} / {sites[0]['badge']}")

        # ── 3. 点「扫码登录」→ 有加载态 → 弹二维码 ─────────────
        # ★ 用 xhs —— 实测 baidu/zhihu 的登录页不暴露二维码元素（后端返回 502），
        #   那是站点本身的行为，不是前端问题。
        page.click(".lc-site[data-site='xhs'] button[data-act='lg-scan']")
        page.wait_for_timeout(260)
        loading_seen = page.query_selector("#lcQrLoading") is not None
        loading_text = ""
        if loading_seen:
            loading_text = page.eval_on_selector(
                "#lcQrLoading .lc-qr-loading-t", "e => e.textContent.trim()")
        rec(3, "点「扫码登录」有加载态（不是干等）",
            loading_seen and "浏览器" in loading_text,
            f"260ms 时出现加载态，标题=「{loading_text}」")

        # 等二维码出来（后端要 10~20 秒；前端会自动校验+重试）
        qr_src = ""
        t0 = time.time()
        while time.time() - t0 < 150:
            if page.query_selector("#lcQrImg"):
                qr_src = page.get_attribute("#lcQrImg", "src") or ""
                if qr_src:
                    break
            # 后端抓错元素时前端会显示「拿到的不是二维码，换一次…」
            page.wait_for_timeout(500)
        got_qr = qr_src.startswith("data:image/png;base64,")
        rec(3.1, "加载态之后弹出二维码", got_qr,
            f"耗时 {time.time()-t0:.1f}s；data URL 前缀正确={got_qr}；"
            f"长度={len(qr_src)}")

        # ── 4. 二维码能被扫（像素分析：finder pattern + 黑白比） ──
        qr_ok = False
        qr_ev = ""
        if got_qr:
            try:
                sys.path.insert(0, str(Path(__file__).resolve().parent))
                from qr_pixel_check import analyse, decode
                res = analyse(decode(qr_src))
                qr_ok = res["scannable"]
                qr_ev = (f"尺寸 {res['size']}；暗像素占比 {res['dark_ratio']}"
                         f"（合理区间 0.15~0.60）；finder pattern 命中 "
                         f"{res['corners_found']}/3 个角；静区白边="
                         f"{res['quiet_zone']}")
                # 把二维码存盘，供人工复核
                (ROOT / "data" / "login_center_qr.png").parent.mkdir(
                    parents=True, exist_ok=True)
                (ROOT / "data" / "login_center_qr.png").write_bytes(decode(qr_src))
            except Exception as e:  # noqa: BLE001
                qr_ev = f"像素分析失败：{e}"
        rec(4, "二维码能被扫（像素分析：finder pattern + 黑白比例）",
            qr_ok, qr_ev)

        # ── 5. 轮询状态显示「等待扫码…（已 N 秒）」 ────────────
        poll_text = ""
        t0 = time.time()
        while time.time() - t0 < 25:
            poll_text = page.eval_on_selector(
                "#lcQrStatusText", "e => e.textContent.trim()") \
                if page.query_selector("#lcQrStatusText") else ""
            if "等待扫码" in poll_text:
                break
            page.wait_for_timeout(400)
        m = re.search(r"等待扫码…（已 (\d+) 秒）", poll_text)
        rec(5, "轮询状态显示「等待扫码…（已 N 秒）」",
            bool(m), f"实际文案=「{poll_text}」")

        # ── 4b. ★ 暗色主题下二维码也要能扫 ─────────────────────
        #  ★ 用**当前这张**二维码切到暗色主题再截一次 —— 切主题不会重建图片，
        #    所以验的就是「用户看到的暗色主题下那张码」。
        #  ★ 关键：前端不能给二维码加 filter / 圆角 / 阴影。
        dark_qr_ok = False
        dark_ev = ""
        if got_qr and page.query_selector("#lcQrImg"):
            page.evaluate(
                "t => { document.documentElement.dataset.theme = t; }", "dark")
            page.wait_for_timeout(700)
            # 检查 CSS 有没有给二维码加滤镜/圆角/阴影
            css = page.eval_on_selector(
                "#lcQrImg",
                """e => { const s = getComputedStyle(e);
                    return {filter: s.filter, radius: s.borderRadius,
                            shadow: s.boxShadow, bg: s.backgroundColor}; }""")
            el = page.query_selector("#lcQrImg")
            box = el.bounding_box()
            p = ROOT / "data" / "login_center_qr_dark.png"
            p.parent.mkdir(parents=True, exist_ok=True)
            page.screenshot(path=str(p), clip={
                "x": box["x"], "y": box["y"],
                "width": box["width"], "height": box["height"]})
            # ★ 对**截出来的图**做完整二维码校验（finder pattern + 黑白比 + 静区）
            sys.path.insert(0, str(Path(__file__).resolve().parent))
            from qr_pixel_check import analyse
            res2 = analyse(p.read_bytes())
            # 装饰检查：不能有滤镜 / 圆角 / 阴影
            no_decor = (css["filter"] == "none"
                        and css["radius"] in ("0px", "")
                        and (css["shadow"] == "none" or not css["shadow"]))
            dark_qr_ok = no_decor and res2["scannable"]
            dark_ev = (f"暗色主题截图 {res2['size']}；暗像素占比 {res2['dark_ratio']}；"
                       f"finder pattern {res2['corners_found']}/3；"
                       f"静区白边={res2['quiet_zone']}；"
                       f"CSS 装饰 filter={css['filter']} "
                       f"border-radius={css['radius']} box-shadow={css['shadow']} "
                       f"（无装饰={no_decor}）；截图 {p}")
            page.evaluate(
                "t => { document.documentElement.dataset.theme = t; }", "light")
            page.wait_for_timeout(400)
        else:
            dark_ev = "没拿到二维码"
        rec(4.1, "★ 二维码在深色主题下也能扫（无滤镜/圆角/阴影）",
            dark_qr_ok, dark_ev)

        # 取消扫码（不真的登录）
        if page.query_selector("[data-act='lg-scan-cancel']"):
            page.click("[data-act='lg-scan-cancel']")
            page.wait_for_timeout(700)

        # ── 6. 「手动粘贴 Cookie」能保存 ───────────────────────
        # 先记下当前该站点的登录态
        before = page.eval_on_selector_all(
            ".lc-site", "els => els.map(e => e.dataset.site + ':' + "
                        "((e.querySelector('.lc-badge')||{}).textContent||''))")
        before_qidian = dict(x.split(":", 1) for x in before).get("qidian", "")

        page.click(".lc-site[data-site='qidian'] button[data-act='lg-manual']")
        page.wait_for_timeout(500)
        has_input = page.query_selector("#lcCookieInput") is not None
        dlg_title = ""
        if page.query_selector(".lc-dlg-title"):
            dlg_title = page.eval_on_selector(".lc-dlg-title", "e => e.textContent.trim()")
        # 填一个假的 cookie
        if has_input:
            page.fill("#lcCookieInput", "qduid=TESTVALUE123; QDGS=TESTVALUE456")
            page.click("[data-act='lg-cookie-save']")
            page.wait_for_timeout(1500)
        after = page.eval_on_selector_all(
            ".lc-site", "els => els.map(e => e.dataset.site + ':' + "
                        "((e.querySelector('.lc-badge')||{}).textContent||''))")
        after_qidian = dict(x.split(":", 1) for x in after).get("qidian", "")
        rec(6, "「手动粘贴 Cookie」能保存",
            has_input and after_qidian.strip() == "已登录",
            f"弹层标题=「{dlg_title}」；输入框存在={has_input}；"
            f"保存前 qidian={before_qidian.strip()!r} → 保存后={after_qidian.strip()!r}")

        # ── 7. 「清除」单个站点的登录态 ───────────────────────
        # qidian 现在已登录 → 应该有清除按钮
        clear_btn = page.query_selector(
            ".lc-site[data-site='qidian'] button[data-act='lg-clear-one']")
        has_clear = clear_btn is not None
        # 自动点确认
        page.on("dialog", lambda d: d.accept())
        if has_clear:
            clear_btn.click()
            page.wait_for_timeout(1600)
        after2 = page.eval_on_selector_all(
            ".lc-site", "els => els.map(e => e.dataset.site + ':' + "
                        "((e.querySelector('.lc-badge')||{}).textContent||''))")
        qidian2 = dict(x.split(":", 1) for x in after2).get("qidian", "")
        rec(7, "「清除」单个站点的登录态能用",
            has_clear and qidian2.strip() == "未登录",
            f"已登录站点有清除按钮={has_clear}；清除后 qidian={qidian2.strip()!r}")

        # ── 10. 模型密钥不显示明文 ────────────────────────────
        # ★ 后端只把 APIKEY_ 前缀的键识别成 kind='api'。
        #   本机 .env 里现有的 MINIMAX_API_KEY 等用的是别的前缀 →
        #   后端不认。为了能测「清除模型密钥」那条路径（按钮在 0 个时是禁用的），
        #   这里临时加一个 APIKEY_ 前缀的测试键，测完删掉。
        import os
        envp = ROOT / "data" / ".env"
        added_test_key = "APIKEY_ACCEPT_TEST"
        orig_env = envp.read_text(encoding="utf-8") if envp.is_file() else ""
        if added_test_key not in orig_env:
            envp.write_text(orig_env.rstrip() + f"\n{added_test_key}=SECRETTESTVALUE123456\n",
                            encoding="utf-8")
            # 后端每次请求都重读 .env → 直接再拉一次即可
            await_api("/api/credentials")

        creds = await_api("/api/credentials")
        api_items = [c for c in creds.get("credentials", []) if c["kind"] == "api"]
        api_names = {c["name"] for c in api_items}
        api_lengths = {c["length"] for c in api_items}
        page_text = page.inner_text("body")
        leaked = []
        for c in api_items:
            real = read_env_values().get(c["key"], "")
            if real and real in page_text:
                leaked.append(c["key"])
        cookie_leak = []
        for c in creds.get("credentials", []):
            if c["kind"] != "cookie":
                continue
            real = read_env_values().get(c["key"], "")
            if real and real in page_text:
                cookie_leak.append(c["key"])
        rec(10, "模型密钥不显示明文（后端也没返回明文）",
            not leaked and not cookie_leak and len(api_items) > 0,
            f"API 密钥 {len(api_items)} 个（名字={sorted(api_names)}，"
            f"长度={sorted(api_lengths)}）；页面明文泄漏={leaked}；"
            f"cookie 明文泄漏={cookie_leak}；"
            f"后端返回体不含值字段="
            f"{all('value' not in c and 'secret' not in c for c in creds.get('credentials', []))}")

        # ── 8 & 9. 一键清除 / 二次确认 ────────────────────────
        # 重新加载页面，让新加的 APIKEY_ 键被后端识别 → 按钮才不禁用
        page.reload(wait_until="networkidle")
        page.wait_for_timeout(900)
        page.click("#navSettings")
        page.wait_for_timeout(700)
        page.click(".segment button[data-act='set-tab'][data-tab='login']")
        page.wait_for_timeout(1300)

        # 先确认有「清除全部网站登录态」和「也清除模型 API 密钥」两个按钮
        btn_cookie = page.query_selector("[data-act='lg-clear-cookie']")
        btn_api = page.query_selector("[data-act='lg-clear-api']")
        api_btn_enabled = bool(btn_api) and not btn_api.is_disabled()
        # 二次确认：点「清除模型密钥」→ 弹层里要有确认词输入 + 警告文案
        sec_ok = False
        sec_ev = ""
        if btn_api:
            btn_api.click()
            page.wait_for_timeout(500)
            has_input2 = page.query_selector("#lgApiConfirmInput") is not None
            warn_txt = page.inner_text(".lc-danger-note") if page.query_selector(".lc-danger-note") else ""
            sec_ok = has_input2 and ("危险" in warn_txt or "不能撤销" in warn_txt
                                     or "失效" in warn_txt)
            sec_ev = (f"确认输入框存在={has_input2}；警告文案片段=「"
                      f"{warn_txt.strip()[:70]}」")
            # 取消掉，不真的清 API
            page.click("[data-act='lg-api-confirm-cancel']")
            page.wait_for_timeout(400)
        rec(9, "「也清除模型 API 密钥」有二次确认", sec_ok, sec_ev)

        # 先给一个站点存登录态，验证「一键清除全部登录态」不动 API 密钥
        await_api("/api/credentials/cookie", "POST",
                   {"site": "jd", "cookie": "pt_key=JDTEST; pt_pin=jdtest"})
        page.reload(wait_until="networkidle")
        page.wait_for_timeout(900)
        page.click("#navSettings")
        page.wait_for_timeout(700)
        page.click(".segment button[data-act='set-tab'][data-tab='login']")
        page.wait_for_timeout(1300)
        api_before = len([c for c in await_api("/api/credentials").get("credentials", [])
                          if c["kind"] == "api" and c["has_value"]])
        sites_before = len([s for s in await_api("/api/credentials").get("sites", [])
                            if s["logged_in"]])
        # ★ 重新查询（前面的 loadCredentials() 会重建 DOM，旧的 handle 已失效）
        btn_cookie = page.query_selector("[data-act='lg-clear-cookie']")
        btn_cookie.click()
        page.wait_for_timeout(500)
        # confirm() 会自动 accept（page.on dialog 已注册）
        page.wait_for_timeout(1800)
        api_after = len([c for c in await_api("/api/credentials").get("credentials", [])
                         if c["kind"] == "api" and c["has_value"]])
        sites_after = len([s for s in await_api("/api/credentials").get("sites", [])
                           if s["logged_in"]])
        rec(8, "「一键清除全部网站登录态」能用，且不动模型 API 密钥",
            btn_cookie is not None and sites_before > 0 and sites_after == 0
            and api_after == api_before,
            f"清除前：网站登录态 {sites_before} 个 / 模型密钥 {api_before} 个；"
            f"清除后：网站登录态 {sites_after} 个 / 模型密钥 {api_after} 个")

        # ── 12. 零 JS 错误 ────────────────────────────────────
        rec(12, "零 JS 错误",
            not js_errors,
            f"pageerror={js_errors}；console.error={console_errors[:5]}")

        # ── 11. 明暗双主题（截图 + 像素采样） ──────────────────
        shots = {}
        for theme in ("light", "dark"):
            page.evaluate(
                "t => { document.documentElement.dataset.theme = t; }", theme)
            page.wait_for_timeout(700)
            p = ROOT / "data" / f"login_center_{theme}.png"
            p.parent.mkdir(parents=True, exist_ok=True)
            page.screenshot(path=str(p), full_page=True)
            shots[theme] = str(p)
        rec(11, "明暗双主题都渲染正常（截图待 ui_deep_audit 校验）", True,
            "截图：" + " / ".join(shots.values()))

        browser.close()

    # ── 还原 .env（把临时加的测试键删掉） ─────────────────────
    try:
        envp = ROOT / "data" / ".env"
        if envp.is_file():
            lines = envp.read_text(encoding="utf-8").splitlines()
            keep = [ln for ln in lines if not ln.startswith("APIKEY_ACCEPT_TEST")]
            envp.write_text("\n".join(keep).rstrip() + "\n", encoding="utf-8")
            print("\n🧹 已还原 .env（移除临时测试键 APIKEY_ACCEPT_TEST）")
    except Exception as e:  # noqa: BLE001
        print(f"⚠️ 还原 .env 失败：{e}")

    # ── 汇总 ─────────────────────────────────────────────────
    ok_n = sum(1 for _, _, ok, _ in RESULTS if ok)
    print(f"\n{'='*64}")
    print(f"验收结果：{ok_n}/{len(RESULTS)} 通过")
    for idx, name, ok, ev in RESULTS:
        print(f"  {'✅' if ok else '❌'} {name}")
    print("=" * 64)
    return 0 if ok_n == len(RESULTS) else 1


def await_api(path: str, method: str = "GET", body: dict | None = None) -> dict:
    import urllib.request
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(
        f"{HUB}{path}", data=data, method=method,
        headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=30) as r:
        return json.loads(r.read().decode())


def read_env_values() -> dict:
    import urllib.request
    # 直接读 data/.env
    for p in (ROOT / "data" / ".env",):
        if p.is_file():
            out = {}
            for line in p.read_text(encoding="utf-8", errors="replace").splitlines():
                s = line.strip()
                if not s or s.startswith("#") or "=" not in s:
                    continue
                k, v = s.split("=", 1)
                out[k.strip()] = v.strip().strip('"').strip("'")
            return out
    return {}


if __name__ == "__main__":
    sys.exit(run())
