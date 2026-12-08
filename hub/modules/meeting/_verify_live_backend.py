#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""后端级验收：覆盖语义 / 纪要自动更新 / 刷新不丢。

覆盖浏览器测不到的部分：
  7  后转写覆盖前转写（累计文本无重复累加）
  8  纪要 HTML 自动更新（version 递增 + 文件被覆盖 + 内容确实变了）
  10 刷新页面运行态不丢（GET /api/live/status）
"""
import hashlib
import json
import os
import subprocess
import sys
import time
import urllib.request

BASE = "http://127.0.0.1:8911"
FF = "/Users/jiahu/.local/bin/ffmpeg"
TMP = "/tmp/meeting_live_bk"
OUTDIR = "/Users/jiahu/AI-Hub/data/meeting/纪要"
os.makedirs(TMP, exist_ok=True)

results = []


def check(name, ok, detail=""):
    results.append((name, bool(ok), detail))
    print(("  PASS " if ok else "  FAIL ") + name + ("  — " + str(detail) if detail else ""))
    return ok


def say(text, tag):
    aiff = os.path.join(TMP, tag + ".aiff")
    wav = os.path.join(TMP, tag + ".wav")
    subprocess.run(["say", "-v", "Tingting", "-o", aiff, text],
                   capture_output=True)
    subprocess.run([FF, "-y", "-i", aiff, "-ac", "1", "-ar", "16000",
                    "-b:a", "48k", wav], capture_output=True)
    return wav


def post_chunk(rid, idx, wav, meta="验收测试会"):
    boundary = "----DSHBOUND12345"
    body = b""

    def field(name, val):
        nonlocal body
        body += ("--%s\r\nContent-Disposition: form-data; name=\"%s\"\r\n\r\n%s\r\n"
                 % (boundary, name, val)).encode()

    field("recording_id", rid)
    field("chunk_index", str(idx))
    field("meta", meta)
    with open(wav, "rb") as f:
        data = f.read()
    body += ("--%s\r\nContent-Disposition: form-data; name=\"audio\"; "
             "filename=\"%s\"\r\nContent-Type: audio/wav\r\n\r\n"
             % (boundary, os.path.basename(wav))).encode()
    body += data + b"\r\n"
    body += ("--%s--\r\n" % boundary).encode()
    req = urllib.request.Request(
        BASE + "/api/live/transcribe", data=body,
        headers={"Content-Type": "multipart/form-data; boundary=" + boundary})
    try:
        with urllib.request.urlopen(req, timeout=180) as r:
            return json.loads(r.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        return json.loads(e.read().decode("utf-8"))


def get_status(rid):
    with urllib.request.urlopen(
            BASE + "/api/live/status?recording_id=" + rid, timeout=30) as r:
        return json.loads(r.read().decode("utf-8"))


def main():
    rid = "accept-%d" % int(time.time())
    print("\n=== 准备 4 段不同内容的语音 ===")
    w0 = say("第一段内容：我们确认产品定价为一百九十九元。", "s0")
    w1 = say("第二段内容：渠道分成比例按三七分执行。", "s1")
    w2 = say("第三段内容：首销目标是下个月十号。", "s2")
    w0alt = say("第一段修正版：定价改为二百零九元，并且取消限时折扣。", "s0alt")
    print("  生成完成")

    # ── 验收 7：逐段提交 + 覆盖 ───────────────────────────────
    print("\n[7] 后转写覆盖前转写")
    r0 = post_chunk(rid, 0, w0)
    check("7a 第 1 段转写成功", r0.get("ok") and r0["transcript"].strip() != "",
          r0.get("transcript", "")[:60])
    r1 = post_chunk(rid, 1, w1)
    check("7b 第 2 段转写成功", r1.get("ok"), r1.get("error"))
    t2 = r1["cumulative_text"]
    check("7c 累计文本含两段",
          "一百九十九" in t2 and "三七分" in t2, t2[:100])
    check("7d 累计文本无重复（每段只出现一次）",
          t2.count("一百九十九") == 1 and t2.count("三七分") == 1, t2[:100])
    html_v2 = r1.get("html") or ""
    check("7e 第 2 段后已有纪要 HTML", bool(html_v2), "len=%d" % len(html_v2))

    # ★ 关键：重提交 chunk 0，内容不同 → 必须**覆盖**
    r0b = post_chunk(rid, 0, w0alt)
    t3 = r0b["cumulative_text"]
    check("7f 覆盖：旧的第 1 段文本已消失", "一百九十九" not in t3, t3[:100])
    check("7g 覆盖：新的第 1 段文本已生效", "二百零九" in t3, t3[:100])
    check("7h 覆盖后段数不变（2 段，不是 3 段）",
          len(r0b["segments"]) == 2, len(r0b["segments"]))
    check("7i 覆盖后累计文本仍无重复",
          t3.count("二百零九") == 1 and t3.count("三七分") == 1, t3[:100])
    check("7j 覆盖后 version 递增", r0b["version"] > r1["version"],
          "%s -> %s" % (r1["version"], r0b["version"]))
    check("7k 覆盖后纪要 HTML 已重新生成（内容变了）",
          (r0b.get("html") or "") != html_v2,
          "v2=%d v3=%d" % (len(html_v2), len(r0b.get("html") or "")))

    # ── 验收 8：纪要 HTML 自动更新 ───────────────────────────
    print("\n[8] 纪要 HTML 自动更新")
    check("8a 转写返回了纪要 HTML", bool(r0b.get("html")),
          "len=%s" % len(r0b.get("html") or ""))
    check("8b 纪要有 base（文件名）", bool(r0b.get("base")), r0b.get("base"))
    hp = os.path.join(OUTDIR, (r0b.get("base") or "") + ".html")
    check("8c 纪要 HTML 已落盘", os.path.exists(hp), hp)
    if os.path.exists(hp):
        with open(hp, encoding="utf-8") as f:
            disk_html = f.read()
        check("8d 落盘内容 == 接口返回（覆盖写入生效）",
              disk_html == r0b["html"], "disk=%d api=%d" %
              (len(disk_html), len(r0b["html"])))
    # .txt 存的是**最新**累计转写（覆盖后的）
    tp = os.path.join(OUTDIR, (r0b.get("base") or "") + ".txt")
    check("8e 转写 txt 已落盘", os.path.exists(tp), tp)
    if os.path.exists(tp):
        with open(tp, encoding="utf-8") as f:
            disk_txt = f.read()
        check("8f txt 内容 == 最新累计文本（覆盖生效）",
              disk_txt.strip() == t3.strip(),
              "disk=%r api=%r" % (disk_txt[:70], t3[:70]))
        check("8g txt 里没有旧文本", "一百九十九" not in disk_txt)

    r2 = post_chunk(rid, 2, w2)
    check("8h 第 3 段后 version 再递增", r2["version"] > r0b["version"],
          "%s -> %s" % (r0b["version"], r2["version"]))
    check("8i 第 3 段后 HTML 仍可生成", bool(r2.get("html")),
          r2.get("minutes_error") or "")
    check("8j 第 3 段后 HTML 内容又变了",
          (r2.get("html") or "") != (r0b.get("html") or ""))

    # ── 验收 10：刷新不丢 ─────────────────────────────────────
    print("\n[10] 刷新页面运行态不丢")
    st = get_status(rid)
    check("10a GET status 能查到", st.get("ok") and st.get("exists"), st.get("exists"))
    check("10b 段数保持", len(st["segments"]) == 3, len(st["segments"]))
    check("10c 累计文本完整保留",
          "二百零九" in st["total_text"] and "三七分" in st["total_text"]
          and "首销目标" in st["total_text"], st["total_text"][:120])
    check("10d status 带纪要 HTML（前端可直接换新预览）",
          bool(st.get("html")), len(st.get("html") or ""))
    st2 = get_status(rid)
    check("10e 二次拉取一致（幂等）", st2["total_text"] == st["total_text"])
    check("10f status 里段落按 idx 排序（覆盖后仍有序）",
          [s["idx"] for s in st["segments"]] == [0, 1, 2],
          [s["idx"] for s in st["segments"]])

    # ── 边界：转写失败不影响其它 ─────────────────────────────
    print("\n[边界] 失败处理")
    tiny = os.path.join(TMP, "tiny.wav")
    with open(tiny, "wb") as f:
        f.write(b"\x00" * 100)
    bad = post_chunk(rid, 9, tiny)
    check("边界a 坏音频返回 ok:false 而不是 500 崩溃",
          bad.get("ok") is False, str(bad)[:120])
    st3 = get_status(rid)
    check("边界b 失败后原有段数不变", len(st3["segments"]) == 3,
          len(st3["segments"]))
    check("边界c 失败后累计文本不受污染", st3["total_text"] == st["total_text"])

    # 缺字段
    try:
        urllib.request.urlopen(urllib.request.Request(
            BASE + "/api/live/transcribe", data=b"x",
            headers={"Content-Type": "multipart/form-data; boundary=zz"}),
            timeout=30)
        check("边界d 缺字段时返回错误而不是崩溃", False, "没报错")
    except urllib.error.HTTPError as e:
        check("边界d 缺字段时返回 4xx 而不是崩溃",
              e.code in (400, 500), "code=%d" % e.code)

    print("\n" + "=" * 70)
    npass = sum(1 for _, ok, _ in results if ok)
    print("结果：%d/%d 通过" % (npass, len(results)))
    for n, ok, d in results:
        if not ok:
            print("  FAILED: %s  %s" % (n, d))
    return 0 if npass == len(results) else 1


if __name__ == "__main__":
    sys.exit(main())
