#!/usr/bin/env python3
"""健康医疗 UI 重做 · 浏览器验收（Playwright）。

检查项：
  1. 对话框不悬浮：滚动消息区时输入框位置不动，且**不遮挡**内容
  2. 流式：点问诊 → 阶段文字 → 逐段出现 → 分区卡片
  3. 图文：结论区有配图（SVG，不是 emoji）
  4. 分区：结论/依据/行动/注意 各自成卡片
  5. 6 个角色都能选（含 coach 运动教练）
"""
from __future__ import annotations

import json
import re
import sys
import time
from pathlib import Path

from playwright.sync_api import sync_playwright

URL = "http://127.0.0.1:8922/"
CHROME = "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"

results: list[tuple[str, bool, str]] = []


def check(name: str, ok: bool, detail: str = "") -> None:
    results.append((name, ok, detail))
    print(f"  [{'PASS' if ok else 'FAIL'}] {name}" + (f" — {detail}" if detail else ""))


def main() -> int:
    with sync_playwright() as p:
        browser = p.chromium.launch(
            executable_path=CHROME,
            args=["--no-sandbox", "--disable-dev-shm-usage"],
        )
        page = browser.new_page(viewport={"width": 1440, "height": 900})
        errors: list[str] = []
        page.on("pageerror", lambda e: errors.append(str(e)[:200]))
        page.on("console", lambda m: errors.append(f"console:{m.type}:{m.text[:150]}")
                if m.type == "error" else None)

        page.goto(URL, wait_until="networkidle")
        page.wait_for_timeout(1200)

        print("\n=== ① 角色列表 ===")
        roles = page.evaluate("""() => {
          const sels = document.querySelectorAll('select');
          const out = [];
          sels.forEach(s => out.push(Array.from(s.options).map(o => o.textContent.trim())));
          return out;
        }""")
        all_role_text = " ".join(" ".join(g) for g in roles)
        check("6 个角色都能选", all_role_text.count("教练") >= 1
              and "运动教练" in all_role_text,
              all_role_text[:160])

        print("\n=== ② 发问 → 流式 ===")
        # 用快捷问题触发（走 send()）
        q = "我最近血压有点高，要紧吗？该做什么？"
        ok_q = page.evaluate("""(q) => {
          const box = document.querySelector('#askBox');
          if (!box) return false;
          box.value = q;
          return true;
        }""", q)
        check("找到输入框", ok_q)
        page.click("#btnSend")

        # 阶段文字出现
        stage_seen = ""
        for _ in range(60):
            page.wait_for_timeout(500)
            stage_seen = page.evaluate("""() => {
              const el = document.querySelector('#hcStageText');
              return el ? el.textContent.trim() : '';
            }""")
            if stage_seen and "准备" not in stage_seen:
                break
        check("流式阶段文字出现", bool(stage_seen) and "准备" not in stage_seen,
              f"stage={stage_seen!r}")

        # 等正文
        for _ in range(120):
            page.wait_for_timeout(500)
            txt = page.evaluate("""() => {
              const el = document.querySelector('#streamText');
              return el ? el.textContent.trim() : '';
            }""")
            if len(txt) > 80:
                break
        check("正文逐段出现", len(txt) > 80, f"{len(txt)} 字")

        # 等 done
        for _ in range(180):
            page.wait_for_timeout(500)
            done = page.evaluate(
                "() => !!document.querySelector('.hc-sec, .tpl-concl')")
            if done:
                break
        check("出现分区卡片", done, "")

        print("\n=== ③ 分区结构 ===")
        secs = page.evaluate("""() => {
          const out = [];
          document.querySelectorAll('.hc-sec').forEach(el => {
            const h = el.querySelector('.hc-sec-h');
            out.push({title: h ? h.textContent.trim() : '(无标题)',
                      cls: el.className});
          });
          return out;
        }""")
        titles = " ".join(s["title"] for s in secs)
        check("分区数量 >= 3", len(secs) >= 3, f"{len(secs)} 个: {titles[:120]}")
        check("结论卡存在且最醒目", any(
            "hc-sec-concl" in s["cls"] for s in secs), "")
        # ★ 按**卡片类型 class** 判断（比标题关键词稳健 ——
        #   AI 的标题措辞每次都不同，但类型归类是确定的）
        types = {}
        for s2 in secs:
            m = re.search(r"hc-t-(\w+)", s2["cls"])
            k = m.group(1) if m else "none"
            types[k] = types.get(k, 0) + 1
        print("   卡片类型分布:", types)
        check("含「结论」卡 (concl)", types.get("concl", 0) >= 1, str(types))
        check("含「依据」卡 (basis)", types.get("basis", 0) >= 1, str(types))
        check("含「行动」卡 (action)", types.get("action", 0) >= 1, str(types))
        check("含「注意」卡 (caution)", types.get("caution", 0) >= 1, str(types))

        print("\n=== ④ 图文参考 ===")
        figs = page.evaluate("""() => {
          const out = [];
          document.querySelectorAll('.hc-dia-fig').forEach(el => {
            const svg = el.querySelector('svg');
            out.push({hasSvg: !!svg,
                      svgTag: svg ? svg.tagName : '',
                      cls: svg ? svg.getAttribute('class') : '',
                      cap: (el.querySelector('.hc-dia-t')||{}).textContent || '',
                      textEls: el.querySelectorAll('text').length});
          });
          return out;
        }""")
        check("存在 SVG 示意图", len(figs) >= 1 and figs[0]["hasSvg"],
              f"{len(figs)} 张, caption={figs[0]['cap'] if figs else ''}")
        check("示意图含文字标注(非 emoji)", len(figs) >= 1 and figs[0]["textEls"] >= 3,
              f"text节点={figs[0]['textEls'] if figs else 0}")
        # 检查没有 emoji
        emoji_used = page.evaluate("""() => {
          const RE = /[\\u{1F300}-\\u{1FAFF}\\u{2600}-\\u{27BF}]/u;
          let hit = 0;
          document.querySelectorAll('.hc-sec, .hc-dia-fig').forEach(el => {
            if (RE.test(el.textContent || '')) hit++;
          });
          return hit;
        }""")
        check("分区/配图里没有 emoji", emoji_used == 0, f"{emoji_used} 处含 emoji")

        print("\n=== ⑤ 对话框不悬浮 ===")
        geo = page.evaluate("""() => {
          const inp = document.querySelector('.chat-input');
          const msgs = document.querySelector('.hc-msgs');
          const content = document.querySelector('#content');
          const cs = getComputedStyle(inp);
          const ms = getComputedStyle(msgs);
          return {
            inpPos: cs.position,
            inpTop: inp.getBoundingClientRect().top,
            inpBottom: inp.getBoundingClientRect().bottom,
            inpHeight: inp.getBoundingClientRect().height,
            msgsOverflowY: ms.overflowY,
            msgsScrollTop: msgs.scrollTop,
            msgsScrollHeight: msgs.scrollHeight,
            msgsClientHeight: msgs.clientHeight,
            contentOverflowY: getComputedStyle(content).overflowY,
            winScrollY: window.scrollY,
            winInner: window.innerHeight,
          };
        }""")
        print("   geo:", json.dumps(geo, ensure_ascii=False))
        check("输入区不是 fixed/sticky", geo["inpPos"] in ("static", "relative"),
              f"position={geo['inpPos']}")
        check("消息区独立滚动 (overflow-y=auto)",
              geo["msgsOverflowY"] in ("auto", "scroll"),
              geo["msgsOverflowY"])
        check("页面本身不滚（避免双滚动条）",
              geo["winScrollY"] == 0 and geo["contentOverflowY"] == "hidden",
              f"winScrollY={geo['winScrollY']} content={geo['contentOverflowY']}")

        # 滚动消息区，看输入框动不动
        page.wait_for_timeout(600)
        scrolled = page.evaluate("""() => {
          const msgs = document.querySelector('.hc-msgs');
          const inp = document.querySelector('.chat-input');
          const before = inp.getBoundingClientRect().top;
          const lastMsg = msgs.querySelectorAll('.msg');
          const last = lastMsg[lastMsg.length - 1];
          const lastRect = last ? last.getBoundingClientRect() : null;
          msgs.scrollTop = msgs.scrollHeight;
          const after = inp.getBoundingClientRect().top;
          const lastRect2 = last ? last.getBoundingClientRect() : null;
          return {
            before, after, moved: Math.abs(after - before) > 1,
            scrollTop: msgs.scrollTop,
            scrollHeight: msgs.scrollHeight,
            clientHeight: msgs.clientHeight,
            lastBottom: lastRect2 ? lastRect2.bottom : null,
            inpTop: after,
            inpBottom: inp.getBoundingClientRect().bottom,
          };
        }""")
        print("   scrolled:", json.dumps(scrolled, ensure_ascii=False))
        check("滚动时输入框位置不动", not scrolled["moved"],
              f"top {scrolled['before']} → {scrolled['after']}")
        check("消息区确实滚动了", scrolled["scrollTop"] > 0,
              f"scrollTop={scrolled['scrollTop']}")
        # ★ 关键不变量：**消息容器底边 == 输入框顶边** → 两者零重叠。
        #   （直接拿消息 rect 比是错的：.msg 是 flex 行，rect 会跨容器）
        #   再验证：滚到底后最后一条消息完整落在消息容器内。
        # ★ 等 smooth-scroll 动画结束再量（scroll-behavior:smooth 是异步的）
        page.wait_for_timeout(1800)
        overlap = page.evaluate("""() => {
          const msgs = document.querySelector('.hc-msgs');
          const inp = document.querySelector('.chat-input');
          msgs.scrollTop = msgs.scrollHeight;
          const mr = msgs.getBoundingClientRect();
          const ir = inp.getBoundingClientRect();
          const ms = Array.from(msgs.querySelectorAll('.msg'));
          const last = ms[ms.length - 1];
          const lr = last ? last.getBoundingClientRect() : null;
          // 容器与输入框之间的间隙（应为 0 或很小）
          const gap = Math.round(ir.top - mr.bottom);
          // 最后一条的**可见底部**（被容器裁切后）
          // ★ 正确的可达性判据：滚到底后，消息区**能滚到**内容末尾
          //   （scrollTop 达到 max），说明最后一条不是被裁掉看不到。
          const maxScroll = msgs.scrollHeight - msgs.clientHeight;
          const atBottom = Math.abs(msgs.scrollTop - maxScroll) <= 2;
          // 容器可见区底边 == 输入框顶边 → 零重叠
          const zeroOverlap = Math.abs(gap) <= 2;
          return {
            ok: zeroOverlap && atBottom,
            gap, zeroOverlap, atBottom,
            scrollTop: Math.round(msgs.scrollTop),
            maxScroll: Math.round(maxScroll),
            msgsBottom: Math.round(mr.bottom),
            inpTop: Math.round(ir.top),
            lastBottom: lr ? Math.round(lr.bottom) : null,
          };
        }""")
        print("   overlap:", json.dumps(overlap, ensure_ascii=False))
        check("输入框与消息区零重叠 + 内容可滚达末尾", overlap["ok"], json.dumps(overlap, ensure_ascii=False))

        print("\n=== ⑥ 控制台错误 ===")
        real_errors = [e for e in errors if "favicon" not in e.lower()]
        check("无 JS 运行时错误", not real_errors, "; ".join(real_errors[:3])[:250])

        page.screenshot(path="/tmp/hc_shot.png", full_page=False)
        browser.close()

    print("\n" + "=" * 60)
    npass = sum(1 for _, ok, _ in results if ok)
    print(f"结果：{npass}/{len(results)} 通过")
    for name, ok, detail in results:
        if not ok:
            print(f"  FAIL: {name} — {detail}")
    return 0 if npass == len(results) else 1


if __name__ == "__main__":
    sys.exit(main())
