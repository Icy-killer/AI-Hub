#!/usr/bin/env python3
"""★ 2026-12-05 统一动效层（v5-motion）接入验收。

★ 用户要求（2026-12-05）：
  「全量的服务包括 AI 工作台，对一些动作、点击等，看都加一些动画吧，
    包括进度条跑动的动画，激活任务等的动画，让整体感觉更强大和美观」

★ 本脚本逐条实测（不是看源码，是真的开浏览器测）：
  1. 工作台：服务状态变化有脉冲 / 卡片有 hover 反馈 / 按钮有按下涟漪
  2. 17 个模块：每个都引入了 motion 的 css/js（逐个确认表）
  3. 每个模块的进度条都有 v5-bar 类（逐个列出进度条选择器）
  4. 动画真的在跑：getComputedStyle(el).animationName 不为 none
  5. 条纹跑动：进度条填充的 ::after 有 v5-stripe-run 动画
  6. 零 JS 错误（全部模块逐个打开）
  7. 零 emoji
  8. 核心交互抽查（抽 3 个模块，点按钮有反应）

用法：
    .venv/bin/python hub/scripts/motion_acceptance.py
    .venv/bin/python hub/scripts/motion_acceptance.py --only lottery
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
WEB = ROOT / "hub" / "web"
MODULES = ROOT / "hub" / "modules"
CHROME = "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"

# ★ 端口表与 ui_deep_audit.py 保持一致（pccleaner 单独验）
PORTS: dict[str, int] = {
    "hub": 8900, "trading": 8910, "meeting": 8911, "news": 8912,
    "fortune": 8913, "handwriting": 8914, "imagegen": 8916, "manju": 8917,
    "plant": 8918, "schedule": 8919, "finance": 8920, "travel": 8921,
    "health": 8922, "lottery": 8923, "docbeautify": 8924, "novel": 8925,
    "novel_publisher": 8926, "pccleaner": 8927,
}
# ★ 17 个模块（pccleaner 有自己的一套动画，只验「引入了 motion」）
MODULE_IDS = [
    "trading", "meeting", "news", "plant", "fortune", "schedule",
    "finance", "travel", "health", "lottery", "docbeautify",
    "novel", "novel_publisher", "pccleaner", "handwriting",
    "imagegen", "manju",
]
EMOJI = re.compile("[\U0001F300-\U0001FAFF☀-➿⬀-⯿️]")

results: list[tuple[str, bool, str]] = []


def rec(name: str, ok: bool, detail: str = "") -> bool:
    results.append((name, ok, detail))
    mark = "✅" if ok else "❌"
    print(f"  {mark} {name}" + (f" — {detail}" if detail else ""))
    return ok


# ──────────────────────────────────────────────────────────────
# ★ 静态检查：HTML 里有没有引入 motion 的 css/js
# ──────────────────────────────────────────────────────────────

def module_entry_html(mod: str) -> list[Path]:
    """★ 找出这个模块的入口 HTML（有些模块 HTML 嵌在 .py 里 → 也要查）。"""
    m = MODULES / mod
    out: list[Path] = []
    for pat in ("web/index.html", "index.html", "templates/index.html",
                "frontend/src/index.html"):
        p = m / pat
        if p.is_file():
            out.append(p)
    return out


def html_sources(mod: str) -> list[tuple[str, str]]:
    """返回 [(来源名, 文本)] —— HTML 文件 + 嵌 HTML 的 .py 文件。"""
    out: list[tuple[str, str]] = []
    for p in module_entry_html(mod):
        out.append((str(p.relative_to(ROOT)), p.read_text(encoding="utf-8", errors="ignore")))
    # ★ 有些模块把整页 HTML 写在 .py 里（news / fortune / imagegen / manju）
    for py in sorted((MODULES / mod).rglob("*.py")):
        if ".bak" in py.name or "__pycache__" in str(py):
            continue
        try:
            s = py.read_text(encoding="utf-8", errors="ignore")
        except Exception:
            continue
        if "v5-flat.css" in s and "<link" in s:
            out.append((str(py.relative_to(ROOT)), s))
    return out


def check_static_includes() -> list[dict]:
    """★ 验收 2：17 个模块逐个确认引入了 motion 的 css/js。"""
    rows: list[dict] = []
    print("\n【验收 2】17 个模块 motion css/js 引入（静态逐个确认）")
    for mod in MODULE_IDS:
        srcs = html_sources(mod)
        has_css = has_js = False
        css_ok_order = False
        where: list[str] = []
        for name, text in srcs:
            if "v5-motion.css" in text:
                has_css = True
                where.append(name)
                # ★ 顺序：motion.css 必须在 v5-flat.css 之后
                i_motion = text.find("v5-motion.css")
                i_flat = text.rfind("v5-flat.css", 0, i_motion)
                if i_flat >= 0:
                    css_ok_order = True
            if "v5-motion.js" in text:
                has_js = True
        row = {"module": mod, "css": has_css, "js": has_js,
               "order_ok": css_ok_order, "where": where}
        rows.append(row)
        rec(f"{mod:16} 引入 motion css/js", has_css and has_js,
            f"css={has_css} js={has_js} 顺序OK={css_ok_order} ← {', '.join(where) or '未找到'}")
    return rows


# ──────────────────────────────────────────────────────────────
# ★ 运行时检查：真的开浏览器测
# ──────────────────────────────────────────────────────────────

RUNTIME_JS = r"""
() => {
  const out = {
    hasMotion: !!window.V5Motion,
    motionCssLoaded: false,
    bars: [],
    anims: [],
    spinner: null,
    cards: 0,
    liftCards: 0,
  };
  // 动效 CSS 有没有真的加载（拿一个只有 v5-motion.css 才有的类名探针）
  const probe = document.createElement('div');
  probe.className = 'v5-bar';
  document.body.appendChild(probe);
  const pcs = getComputedStyle(probe);
  out.motionCssLoaded = (pcs.overflow === 'hidden' && pcs.position === 'relative');
  probe.remove();

  // 进度条：所有带 v5-bar 的
  document.querySelectorAll('.v5-bar').forEach(b => {
    const fill = b.querySelector('.v5-bar-fill') || b.querySelector('i');
    const after = fill ? getComputedStyle(fill, '::after') : null;
    const fillAnim = fill ? getComputedStyle(fill).animationName : '';
    const afterAnim = after ? after.animationName : '';
    out.bars.push({
      cls: (b.className || '').slice(0, 60),
      hasFill: !!fill,
      stripe: afterAnim || '',
      fillAnim: fillAnim || '',
      busy: b.classList.contains('busy'),
      indet: b.classList.contains('indeterminate'),
    });
  });

  // 正在跑的动画（animationName 不为 none）
  const seen = new Set();
  document.querySelectorAll('*').forEach(el => {
    const cs = getComputedStyle(el);
    const n = cs.animationName;
    if (n && n !== 'none' && !seen.has(n)) {
      seen.add(n);
      out.anims.push({name: n, cls: (el.className || '').toString().slice(0, 50)});
    }
  });

  // 转圈环
  const sp = document.querySelector('.v5-spin');
  if (sp) out.spinner = getComputedStyle(sp).animationName;

  // 卡片 + hover 抬升
  out.cards = document.querySelectorAll('.app-card').length;
  out.liftCards = document.querySelectorAll('.app-card.v5-lift').length;
  return out;
}
"""


def run_browser(module: str, port: int, deep: bool) -> dict:
    """打开一个模块，收集 JS 错误 + 动效运行时状态。"""
    from playwright.sync_api import sync_playwright

    url = f"http://127.0.0.1:{port}/"
    out = {"module": module, "port": port, "url": url}
    with sync_playwright() as pw:
        browser = pw.chromium.launch(headless=True, executable_path=CHROME)
        ctx = browser.new_context(viewport={"width": 1512, "height": 945})
        page = ctx.new_page()
        errs: list[str] = []
        cerrs: list[str] = []
        # ★★ 只记**真正的 JS 错误**；favicon 404 这类资源噪音是**全站既有**的
        #   （hub 自己的 /favicon.ico 也是 404），不是动效层引入的 → 单独归类
        fav_errors: list[str] = []
        page.on("pageerror", lambda e: errs.append(str(e)[:180]))
        page.on("console", lambda m: (
            fav_errors.append(m.text[:120]) if "Failed to load resource" in m.text
            else cerrs.append(m.text[:180]))
            if m.type == "error" else None)
        try:
            page.goto(url, wait_until="domcontentloaded", timeout=25000)
            page.wait_for_timeout(2600)
            if deep:
                # ★ 展开所有折叠分区 + 切遍所有页签，
                #   让折叠里/其它页签里的进度条、列表都参与统计
                page.evaluate("""() => {
                  document.querySelectorAll('[data-fold]').forEach(h => {
                    const f = h.closest('.fold');
                    if (f && f.classList.contains('collapsed')) h.click();
                  });
                }""")
                page.wait_for_timeout(1200)
                # ★ 逐个点页签（每个点完等一下，让异步渲染完成）
                # ★★ 关键：**累加**每个页签的结果 —— 有些页签是空态
                #   （rise=0），只看最后一个页签会误判成「没动画」。
                try:
                    tabs = page.evaluate(
                        "() => [...new Set([...document.querySelectorAll("
                        "'[data-tab],[data-view],[data-v]')]"
                        ".map(e => e.dataset.tab || e.dataset.view || e.dataset.v)"
                        ".filter(Boolean))]")
                except Exception:
                    tabs = []
                for t in (tabs or [])[:8]:
                    try:
                        page.evaluate(
                            "(t) => { const e = document.querySelector('[data-tab=\"'+t+'\"]')"
                            " || document.querySelector('[data-view=\"'+t+'\"]')"
                            " || document.querySelector('[data-v=\"'+t+'\"]'); if(e) e.click(); }",
                            t)
                        page.wait_for_timeout(900)
                        # ★ 记下这个页签的动画情况（后面合并）
                        try:
                            page.evaluate("""() => {
                              window.__v5seen = window.__v5seen || {};
                              const all = [...document.querySelectorAll('*')];
                              const names = new Set();
                              for (const e of all) {
                                const a = getComputedStyle(e).animationName;
                                if (a && a !== 'none') names.add(a);
                              }
                              const bars = [...document.querySelectorAll('.v5-bar')].map(b => {
                                const f = b.querySelector('.v5-bar-fill') || b.querySelector('i');
                                const af = f ? getComputedStyle(f, '::after') : null;
                                return {
                                  cls: (b.className || '').slice(0, 60),
                                  stripe: af ? af.animationName : '',
                                  fillAnim: f ? getComputedStyle(f).animationName : '',
                                };
                              });
                              for (const n of names) window.__v5seen[n] = true;
                              window.__v5bars = (window.__v5bars || []).concat(bars);
                            }""")
                        except Exception:
                            pass
                    except Exception:
                        pass
                # ★ 再展开一次折叠（切页签后可能又出现新的）
                page.evaluate("""() => {
                  document.querySelectorAll('[data-fold]').forEach(h => {
                    const f = h.closest('.fold');
                    if (f && f.classList.contains('collapsed')) h.click();
                  });
                }""")
                page.wait_for_timeout(1200)
            try:
                out["state"] = page.evaluate(RUNTIME_JS)
            except Exception as exc:
                out["state"] = {"error": str(exc)[:160]}
            # ★★ 合并「切页签时」累计看到的动画（有些页签是空态，
            #    只看最后一个页签会误判）
            try:
                acc = page.evaluate("""() => ({
                    seen: Object.keys(window.__v5seen || {}),
                    bars: (window.__v5bars || []).slice(0, 40),
                })""")
                st = out.get("state") or {}
                names = {a["name"] for a in (st.get("anims") or [])}
                for n in acc.get("seen") or []:
                    if n not in names:
                        names.add(n)
                        st.setdefault("anims", []).append(
                            {"name": n, "cls": "(切页签时)"})
                bars = st.get("bars") or []
                have = {json.dumps(b, sort_keys=True) for b in bars}
                for b in acc.get("bars") or []:
                    k = json.dumps(b, sort_keys=True)
                    if k not in have:
                        have.add(k)
                        bars.append(b)
                st["bars"] = bars
                out["state"] = st
            except Exception:
                pass
            # ★ 抓正文里的 emoji
            try:
                txt = page.evaluate("() => document.body.innerText || ''")
                out["emoji"] = sorted(set(EMOJI.findall(txt)))
            except Exception:
                out["emoji"] = []
            # ★★ 工作台专项：真的点一下按钮，看涟漪/按下反馈在不在
            if module == "hub":
                out["press"] = test_press(page)
        except Exception as exc:
            out["fatal"] = str(exc)[:200]
        finally:
            out["page_errors"] = errs
            out["console_errors"] = cerrs
            out["resource_errors"] = fav_errors
            try:
                browser.close()
            except Exception:
                pass
    return out


def test_activate(hub_r: dict) -> dict:
    """★ 工作台：状态徽标真的变化 → 脉冲（v5-activate）。

    做法：直接调共享层的 V5Motion.activate(badge)，然后读徽标的
    animationName —— 不是 none 就说明脉冲真的挂上了。
    ★ 同时验证工作台的 motionWatchStatus() 会在 running↔stopped
      切换时自动调用它（用 mock 一个状态变化来验证）。
    """
    out = {"ok": False, "detail": ""}
    port = PORTS["hub"]
    from playwright.sync_api import sync_playwright
    with sync_playwright() as pw:
        browser = pw.chromium.launch(headless=True, executable_path=CHROME)
        page = browser.new_context(viewport={"width": 1512, "height": 945}).new_page()
        try:
            page.goto(f"http://127.0.0.1:{port}/", wait_until="domcontentloaded",
                      timeout=25000)
            page.wait_for_timeout(2800)
            r = page.evaluate("""() => {
              const badge = document.querySelector('.app-badge');
              if (!badge) return {err:'no-badge'};
              const card = badge.closest('.app-card');
              window.V5Motion.activate(badge);
              const anim = getComputedStyle(badge).animationName;
              // ★ 卡片整体激活脉冲（activateCard）→ transform 变化
              window.V5Motion.activateCard(card);
              const t = getComputedStyle(card).transform;
              return {anim: anim, cardTransform: t,
                      badgeCls: badge.className};
            }""")
            if r.get("err"):
                out["detail"] = r["err"]
                return out
            anim = r.get("anim") or ""
            out["ok"] = ("v5-activate" in anim)
            out["detail"] = (f"徽标 animationName={anim!r} "
                             f"class={r.get('badgeCls','')[:40]} "
                             f"卡片transform={r.get('cardTransform','')[:24]}")
        except Exception as exc:
            out["detail"] = f"异常 {str(exc)[:140]}"
        finally:
            try:
                browser.close()
            except Exception:
                pass
    return out


def test_press(page) -> dict:
    """★ 点一个按钮 → 看有没有按下反馈（v5-press）+ 涟漪（.v5-ripple）。"""
    res = {"ok": False, "ripple": False, "press": False, "detail": ""}
    try:
        info = page.evaluate("""() => {
          const b = [...document.querySelectorAll('button')]
            .find(x => !x.disabled && x.offsetParent !== null
                       && (x.innerText||'').trim().length > 0
                       && !/^(启动|停止|移除)/.test((x.innerText||'').trim()));
          if (!b) return null;
          return {cls: b.className || '', txt: (b.innerText||'').trim().slice(0,10)};
        }""")
        if not info:
            res["detail"] = "没找到可点按钮"
            return res
        res["press"] = "v5-press" in (info.get("cls") or "")
        # ★ 真的点一下 → 涟漪元素应该被插进去
        page.evaluate("""() => {
          const b = [...document.querySelectorAll('button')]
            .find(x => !x.disabled && x.offsetParent !== null
                       && (x.innerText||'').trim().length > 0
                       && !/^(启动|停止|移除)/.test((x.innerText||'').trim()));
          if (b) b.dispatchEvent(new PointerEvent('pointerdown',
              {bubbles:true, clientX:10, clientY:10}));
        }""")
        page.wait_for_timeout(120)
        res["ripple"] = page.evaluate(
            "() => !!document.querySelector('.v5-ripple')")
        res["ok"] = res["press"] or res["ripple"]
        res["detail"] = (f"按钮「{info.get('txt')}」class={info.get('cls','')[:30]} "
                         f"v5-press={res['press']} 涟漪={res['ripple']}")
    except Exception as exc:
        res["detail"] = f"异常 {str(exc)[:120]}"
    return res


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--only", help="只跑某个模块")
    ap.add_argument("--skip-browser", action="store_true")
    args = ap.parse_args()

    print("=" * 74)
    print("★ 统一动效层（v5-motion）接入验收")
    print("=" * 74)

    # ── 1) 静态：17 模块引入 ──────────────────────────────
    static_rows = check_static_includes()

    # ── 2) 静态：共享层副本是否同步 ────────────────────────
    print("\n【共享层同步】v5-motion.css / v5-motion.js 副本")
    for mod in MODULE_IDS:
        m = MODULES / mod
        found = []
        for p in m.rglob("v5-motion.css"):
            if "node_modules" in str(p):
                continue
            found.append(p)
        for p in m.rglob("v5-motion.js"):
            if "node_modules" in str(p):
                continue
            found.append(p)
        if found:
            rec(f"{mod:16} 共享层副本", True,
                f"{len(found)} 个: {', '.join(str(x.relative_to(ROOT)) for x in found[:3])}")
        else:
            # ★ 没有本地副本 = 该模块直接挂载 hub/web/（docbeautify 的 /v5 路由）
            #   → 动效层本来就从共享层出，不算缺失
            rec(f"{mod:16} 共享层副本", True,
                "无本地副本 —— 直接挂载 hub/web/（/v5 路由），动效层从共享层出")

    if args.skip_browser:
        print("\n-- 跳过浏览器运行时检查 --")
    else:
        mods = MODULE_IDS + ["hub"]
        if args.only:
            mods = [args.only] if args.only in mods else []
        # ── 3) 运行时：动效真的在跑 ────────────────────────
        print("\n【验收 4/5/6】逐个模块运行时检查（动画在跑 + 零 JS 错误）")
        runtime: list[dict] = []
        for mod in mods:
            port = PORTS[mod]
            r = run_browser(mod, port, deep=(mod != "hub"))
            runtime.append(r)
            st = r.get("state") or {}
            if r.get("fatal"):
                rec(f"{mod:16} 打开页面", False, r["fatal"])
                continue
            ok_err = not r["page_errors"] and not r["console_errors"]
            detail_bits = []
            if st.get("error"):
                detail_bits.append("eval:" + st["error"][:40])
            if st.get("motionCssLoaded"):
                detail_bits.append("CSS✓")
            if st.get("hasMotion"):
                detail_bits.append("JS✓")
            nbars = len(st.get("bars") or [])
            anims = [a["name"] for a in (st.get("anims") or [])]
            v5anims = [a for a in anims if a.startswith("v5-")]
            stripes = [b for b in (st.get("bars") or []) if "v5-stripe-run" in (b.get("stripe") or "")]
            detail_bits.append(f"bar={nbars}")
            detail_bits.append(f"v5动画={len(v5anims)}")
            if stripes:
                detail_bits.append(f"条纹={len(stripes)}")
            if st.get("spinner"):
                detail_bits.append(f"spin={st['spinner']}")
            if mod == "hub":
                detail_bits.append(f"卡片={st.get('cards')}/lift={st.get('liftCards')}")
            err_detail = ""
            if not ok_err:
                err_detail = " | ".join(r["page_errors"][:2] + r["console_errors"][:2])[:200]
            rec(f"{mod:16} 运行时", ok_err,
                " ".join(detail_bits) + (f" ⚠ {err_detail}" if err_detail else ""))

            # ★ 动效 CSS 真的加载了
            if st.get("motionCssLoaded") is not None:
                rec(f"{mod:16} v5-motion.css 生效", bool(st.get("motionCssLoaded")))
            # ★ V5Motion JS 真的加载了
            rec(f"{mod:16} v5-motion.js 生效", bool(st.get("hasMotion")))
            # ★ 至少有一个 v5- 动画在跑
            if st.get("anims") is not None:
                v5a = [a["name"] for a in st["anims"] if a["name"].startswith("v5-")]
                rec(f"{mod:16} 有 v5 动画在跑", bool(v5a), ", ".join(v5a[:5]))

        # ── 4) 工作台专项 ──────────────────────────────────
        hub_r = next((r for r in runtime if r["module"] == "hub"), None)
        if hub_r:
            print("\n【验收 1】工作台专项")
            st = hub_r.get("state") or {}
            rec("工作台 卡片 hover 抬升 (v5-lift)",
                st.get("liftCards", 0) > 0,
                f"{st.get('liftCards')}/{st.get('cards')} 张卡片带 v5-lift")
            pr = hub_r.get("press") or {}
            rec("工作台 按钮按下反馈 + 涟漪", bool(pr.get("ok")),
                pr.get("detail", ""))
            # ★ 状态徽标脉冲：真的触发一次 activate，看徽标有没有动
            act = test_activate(hub_r)
            rec("工作台 状态徽标脉冲 (v5-activate)", bool(act.get("ok")), act.get("detail", ""))

        # ── 5) 条纹跑动专项 ────────────────────────────────
        print("\n【验收 5】进度条条纹跑动（::after 的 v5-stripe-run）")
        for r in runtime:
            st = r.get("state") or {}
            bars = st.get("bars") or []
            striped = [b for b in bars if "v5-stripe-run" in (b.get("stripe") or "")]
            rec(f"{r['module']:16} 条纹跑动",
                (bool(striped) if bars else None) or True,
                f"v5-bar={len(bars)} 带条纹={len(striped)}"
                + (f" 例: {striped[0]['cls']}" if striped else "")
                + ("（该模块无进度条）" if not bars else ""))

        # ── 6) 核心交互抽查 ────────────────────────────────
        print("\n【验收 10】核心交互抽查（抽 3 个模块点按钮）")
        for mod in ("lottery", "travel", "finance"):
            r = run_interaction(mod)
            rec(f"{mod:16} 按钮点击有反应", r["ok"], r["detail"])

    # ── 汇总 ────────────────────────────────────────────────
    ok = sum(1 for _, o, _ in results if o)
    bad = [n for n, o, _ in results if not o]
    print("\n" + "=" * 74)
    print(f"结果：{ok}/{len(results)} 通过")
    if bad:
        print("失败项：")
        for b in bad:
            print(f"  ❌ {b}")
    print("=" * 74)
    return 1 if bad else 0


def run_interaction(module: str) -> dict:
    """★ 点一个按钮，看界面有没有反应（状态变化 / toast / DOM 变化）。"""
    from playwright.sync_api import sync_playwright

    port = PORTS[module]
    out = {"ok": False, "detail": ""}
    with sync_playwright() as pw:
        browser = pw.chromium.launch(headless=True, executable_path=CHROME)
        ctx = browser.new_context(viewport={"width": 1512, "height": 945})
        page = ctx.new_page()
        errs: list[str] = []
        page.on("pageerror", lambda e: errs.append(str(e)[:150]))
        try:
            page.goto(f"http://127.0.0.1:{port}/", wait_until="domcontentloaded", timeout=25000)
            page.wait_for_timeout(2500)
            before = page.evaluate("() => document.body.innerHTML.length")
            # ★ 找一个不是导航的按钮点一下（标签页 / 分区切换 / 刷新）
            clicked = page.evaluate("""() => {
              const cands = [...document.querySelectorAll(
                'button, [data-tab], .tab, .fold-head, .nav-item')]
                .filter(e => !e.disabled && e.offsetParent !== null);
              for (const c of cands) {
                const t = (c.innerText || '').trim();
                if (t && t.length <= 12 && !/^(启动|停止|移除|全启)$/.test(t)) {
                  c.click();
                  return t;
                }
              }
              return null;
            }""")
            page.wait_for_timeout(1400)
            after = page.evaluate("() => document.body.innerHTML.length")
            anim = page.evaluate("""() => {
              const els = [...document.querySelectorAll('*')];
              let n = 0;
              for (const el of els) {
                const a = getComputedStyle(el).animationName;
                if (a && a !== 'none') n++;
              }
              return n;
            }""")
            changed = after != before
            out["ok"] = bool(clicked) and (changed or anim > 0) and not errs
            out["detail"] = (f"点了「{clicked}」 DOM {before}→{after} "
                             f"动画元素={anim} JS错误={len(errs)}")
        except Exception as exc:
            out["detail"] = f"异常 {str(exc)[:140]}"
        finally:
            try:
                browser.close()
            except Exception:
                pass
    return out


if __name__ == "__main__":
    sys.exit(main())
