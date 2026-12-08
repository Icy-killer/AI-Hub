#!/usr/bin/env python3
"""给 app.js 打「登录中心」页签的补丁。

★ 用精确字符串替换，**绝不整文件重写**（app.js 有 2800+ 行，
  write 工具整文件覆盖会毁掉并发编辑）。

改动点：
  1. State 里加登录中心相关字段
  2. renderSettings() 的 tabs 数组里加 'login' 页签（通用和备份还原之间）
  3. renderSettings() 里加 login 分支 → 调 renderLoginCenter()
  4. 动作分发里加 lg-* 系列 → 调 loginCenterAction()
  5. 设置页副标题加上「登录中心」
"""
from __future__ import annotations

import io
import sys
from pathlib import Path

APP = Path(__file__).resolve().parents[1] / "web" / "app.js"


def patch(text: str) -> str:
    n = 0

    # ── 1. State 字段 ─────────────────────────────────────────
    old = """  profileTab: 'basic',
};"""
    new = """  profileTab: 'basic',
  // ★ 登录中心（设置页新页签）
  settingsTab: 'ai',        /* 设置页当前页签 */
};"""
    assert old in text, "State 锚点没找到"
    text = text.replace(old, new, 1)
    n += 1

    # ── 2. tabs 数组加「登录中心」 ─────────────────────────────
    old = """  const tabs = [['ai', 'AI 引擎'], ['profile', '我的档案'], ['paths', '资料位置'],
                ['general', '通用'], ['backup', '备份还原'], ['registry', '注册表'],
                ['about', '关于']];"""
    new = """  const tabs = [['ai', 'AI 引擎'], ['profile', '我的档案'], ['paths', '资料位置'],
                ['general', '通用'], ['login', '登录中心'], ['backup', '备份还原'],
                ['registry', '注册表'], ['about', '关于']];"""
    assert old in text, "tabs 数组锚点没找到"
    text = text.replace(old, new, 1)
    n += 1

    # ── 3. renderSettings() 里加 login 分支 ────────────────────
    old = """  if (tab === 'general') {
    html += `<div class="section">"""
    new = """  /* ★ 2026-12-04：登录中心（扫码登录各网站 → cookie 存 data/.env） */
  if (tab === 'login') {
    return html + (typeof renderLoginCenter === 'function'
      ? renderLoginCenter(tab)
      : '<div class="card"><div class="empty">加载中…</div></div>');
  }

  if (tab === 'general') {
    html += `<div class="section">"""
    assert old in text, "general 分支锚点没找到"
    text = text.replace(old, new, 1)
    n += 1

    # ── 4. 动作分发 ────────────────────────────────────────────
    old = """        case 'ai-send': aiTestChat(); break;
      }"""
    new = """        case 'ai-send': aiTestChat(); break;
        /* ★ 2026-12-04：登录中心 */
        default:
          if (typeof loginCenterAction === 'function'
              && loginCenterAction(act, el)) break;
      }"""
    assert old in text, "动作分发锚点没找到"
    text = text.replace(old, new, 1)
    n += 1

    # ── 5. 设置页副标题 ────────────────────────────────────────
    old = """    $('#viewDesc').textContent = 'AI 引擎 · 资料位置 · 备份 · 注册表';"""
    new = """    $('#viewDesc').textContent = 'AI 引擎 · 资料位置 · 登录中心 · 备份 · 注册表';"""
    assert old in text, "副标题锚点没找到"
    text = text.replace(old, new, 1)
    n += 1

    return text


def main() -> int:
    src = APP.read_text(encoding="utf-8")
    if "登录中心" in src and "renderLoginCenter" in src:
        print("⚠️  已经打过补丁了，跳过")
        return 0
    out = patch(src)
    APP.write_text(out, encoding="utf-8")
    print(f"✅ 打完补丁：{APP}（{len(src)} → {len(out)} 字符）")
    return 0


if __name__ == "__main__":
    sys.exit(main())
