"""外部纪要导入 · API 实测脚本（验收用）。

用法：.venv/bin/python hub/scripts/_verify_recap_import.py
"""
import json
import os
import sys
import urllib.request

BASE = "http://127.0.0.1:8911"
URL = ("https://r.qq.com/wetype/voicerecorder?share_token="
       "shr-39fG2ndalMnCt7nbodRzJkrU1psJroBlkkJb4hIlH9FB4TW7G7WON92Thwca9b2zt"
       "UJBvKWbSrHA5AYz0A0GR7Ag1FASKb80W1DHlIhB0RRV")


def post(path, payload):
    req = urllib.request.Request(
        BASE + path,
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST")
    try:
        with urllib.request.urlopen(req, timeout=90) as r:
            return json.loads(r.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        return json.loads(e.read().decode("utf-8"))


def get(path):
    with urllib.request.urlopen(BASE + path, timeout=60) as r:
        return json.loads(r.read().decode("utf-8"))


def line(t):
    print("\n" + "=" * 68)
    print(t)
    print("=" * 68)


def main():
    line("A1 · POST /api/recap/import-preview （不落盘）")
    pv = post("/api/recap/import-preview", {"url": URL})
    print("ok       =", pv.get("ok"))
    print("title    =", pv.get("title"))
    print("subtitle =", pv.get("subtitle"))
    print("created  =", pv.get("created_at"))
    print("stats    =", json.dumps(pv.get("stats"), ensure_ascii=False))
    print("\n-- 待办 %d 条 --" % len(pv.get("todos") or []))
    for i, t in enumerate(pv.get("todos") or []):
        print("  %2d. %s" % (i, t.get("task", "")[:60]))
        print("      owner=%r due=%r  source=%r"
              % (t.get("owner"), t.get("due"), t.get("source")))
    print("\n-- 决策 %d 条 --" % len(pv.get("decisions") or []))
    for i, d in enumerate(pv.get("decisions") or []):
        print("  %2d. %s" % (i, d.get("content", "")[:60]))
        print("      owner=%r  source=%r" % (d.get("owner"), d.get("source")))
    print("\n-- 时间节点 %d 个 --" % len(pv.get("timeline") or []))
    for t in pv.get("timeline") or []:
        print("   %-12s %s" % (t.get("date"), t.get("label")))
    print("\n-- 责任人 --", pv.get("owners"))
    print("-- 指标 %d --" % len(pv.get("metrics") or []))
    for m in (pv.get("metrics") or []):
        print("   %s = %s" % (m.get("label"), m.get("value")))
    print("-- 章节 %d 个 --" % len(pv.get("sections") or []))
    for s in pv.get("sections") or []:
        print("   [%s] %s  (%d items)" % (s.get("group", ""), s.get("heading", ""),
                                         len(s.get("items") or [])))

    # 预览不落盘检查
    lst = get("/api/minutes")["minutes"]
    before = [m for m in lst if "Q1" in m["base"]]
    print("\n预览后纪要库里已有的 Q1 条数（应为导入测试留下的）:",
          len(before))

    line("A2 · GET /api/recap/import-preview （查询参数版）")
    import urllib.parse
    q = urllib.parse.quote(URL, safe="")
    gpv = get("/api/recap/import-preview?url=" + q)
    print("ok=", gpv.get("ok"), "title=", gpv.get("title"),
          "todos=", len(gpv.get("todos") or []))

    line("A3 · POST /api/recap/import （落盘）")
    im = post("/api/recap/import", {"url": URL, "style": "classic"})
    print(json.dumps({k: v for k, v in im.items() if k != "owners"},
                     ensure_ascii=False, indent=1))
    print("owners:", im.get("owners"))
    base = im.get("base")

    line("A4 · 导入后 /api/minutes 列表里能看到")
    lst = get("/api/minutes")["minutes"]
    hit = [m for m in lst if m["base"] == base]
    print("命中条数:", len(hit))
    if hit:
        print(json.dumps(hit[0], ensure_ascii=False, indent=1))

    line("A5 · 10 种风格重渲染（内容不变、HTML 变化）")
    import hashlib
    sigs = {}
    for st in get("/api/styles")["styles"]:
        k = st["id"]
        op = post("/api/minutes/open", {"base": base, "style": k})
        h = op.get("html", "")
        sigs[k] = hashlib.md5(h.encode()).hexdigest()[:8]
        print("  %-10s %-8s len=%-7d md5=%s  todo=%s dec=%s"
              % (k, st.get("label", ""), len(h), sigs[k],
                 "除菌率宣传受限" in h, "上调 50 元" in h))
    print("\n不同 HTML 版本数: %d / %d" % (len(set(sigs.values())), len(sigs)))

    line("A6 · 失效链接")
    for label, u in [
        ("失效 token",
         "https://r.qq.com/wetype/voicerecorder?share_token=shr-DEADBEEF00"),
        ("非微信链接",
         "https://example.feishu.cn/docx/abcdef123"),
        ("非微信链接(带token)",
         "https://example.com/note?share_token=shr-abc"),
        ("空链接", ""),
    ]:
        r = post("/api/recap/import-preview", {"url": u})
        print("  %-16s ok=%-5s error=%s" % (label, r.get("ok"),
                                            r.get("error")))
        r2 = post("/api/recap/import", {"url": u})
        print("  %-16s import ok=%-5s error=%s"
              % ("(import)", r2.get("ok"), r2.get("error")))

    line("A7 · 勾选导入（只导入前 2 条待办）")
    im2 = post("/api/recap/import",
               {"url": URL, "selected": {"todos": [0, 1], "decisions": [0]}})
    print("ok=", im2.get("ok"), "base=", im2.get("base"),
          "todos=", im2.get("todos"), "decisions=", im2.get("decisions"))

    print("\nDONE")


if __name__ == "__main__":
    main()
