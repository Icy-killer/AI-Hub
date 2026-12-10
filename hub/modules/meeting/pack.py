#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""打一个「复制到别的电脑就能跑」的部署包。

打包原则（安全第一）
--------------------
* **绝不把 config.json 打进去** —— 里面有 MiniMax Key 和本机绝对路径。
  新机器第一次跑会走「首次启动向导」，各人填自己的 Key。
* 不打 _work / __pycache__ / _meta / output 这些运行时产物。
* geo_cn.py（300KB 省界数据）必须带上 —— 真地图要用。

用法：
    python3 pack.py                    # 出包（不含 Python 运行时）
    python3 pack.py --with-runtime     # 连自带的 Python 运行时一起打（+~50MB）
    python3 pack.py --out ~/Desktop    # 指定输出目录
"""
import os
import shutil
import sys
import zipfile
import time

BASE = os.path.dirname(os.path.abspath(__file__))
PKG_NAME = "会议录音纪要"

# 必须带上的文件
# ★ ★ ★ 2026-12-10 补：★ ★ ★
#   —— render_enterprise.py：★ 企业版式模板（★ 少一个就渲染不出来 ★）
#   —— store.py：★ 工作台统一库读写（★ 少一个就存不了纪要 ★）
#   —— projects.py / beautify.py：★ 项目页（关键事项 / 同步日历 / 美化导出）★★ ★ ★
INCLUDE_FILES = [
    "server.py", "render.py", "render_enterprise.py", "blocks.py",
    "styles.py", "style_css.py", "style_enterprise.py",
    "dictionary.py", "templates.py", "voiceprint.py", "speaker_track.py",
    "spk_embed.py", "store.py", "mpaths.py",
    "ima_client.py", "chat.py", "insight.py", "config.py", "doctor.py",
    "geo_cn.py", "pack.py", "index.html",
    "projects.py", "beautify.py",
    "launch.command", "launch.bat", "run.sh",
]

# 运行时产物，不进包
EXCLUDE_DIRS = {"_work", "__pycache__", "_meta", "output", ".git",
                "_archived", "_trash", "audio", "models"}
EXCLUDE_FILES = {"config.json", ".DS_Store"}


def _readme_text():
    return """会议录音纪要 · 部署说明
================================

一、怎么用
----------
macOS ：双击  launch.command
Windows：双击 launch.bat

第一次运行会自动做三件事：
  ① 找一个能用的 Python（自带 runtime/ 目录的话连这一步都省了）
  ② 缺什么依赖就装什么（numpy / imageio-ffmpeg / pillow，一次性的）
  ③ 跑一遍「引擎体检」，告诉你这台机器能跑哪些方案

浏览器会自动打开 http://127.0.0.1:8790

二、第一次用要做什么
------------------
体检完会弹出「首次启动向导」，三选一：
  · 全部云端：只填一个 MiniMax Key。语音识别和纪要生成都在云上跑，
              这台电脑不需要装任何模型，最快最稳。（推荐）
  · 全本地  ：本机已装好 faster-whisper 和本地大模型时可选，完全离线可用。
  · 混合    ：语音本地 + 纪要云端，或反过来。

没有 Key 也能用，但要先把 Key 填上（或装好本地模型）—— 这不是限制，
是 MiniMax 和本地模型各自的账号/模型前提。

三、Key 是你自己的
------------------
打包时**不会**带上任何 Key（config.json 被排除在外）。
每台电脑第一次启动时各填各的，纪要不会串。

四、常见问题
------------
· 双击没反应 / 提示「无法打开，因为无法验证开发者」
  → 右键 → 打开 → 确认打开。（这是 macOS 对未签名脚本的保护）

· 提示端口被占用
  → 说明已经有一个在跑了，直接开浏览器即可；
    或换个端口：RECORDER_PORT=8890 launch.command

· 想用本地语音识别（faster-whisper）
  → 在「设置 → 语音识别引擎」里装模型，medium 约 1.5GB。

· 想用本地大模型
  → 装 LM Studio 或 vLLM，起在 127.0.0.1:1235，
    在「设置 → 本地模型」里选模型即可。
"""


def build(out_dir=None, with_runtime=False):
    out_dir = os.path.expanduser(out_dir or os.path.join(BASE, "_dist"))
    os.makedirs(out_dir, exist_ok=True)
    stamp = time.strftime("%Y%m%d")
    zip_path = os.path.join(out_dir, "%s-%s.zip" % (PKG_NAME, stamp))

    # 临时目录：把要打的文件先归拢
    stage = os.path.join(out_dir, "_stage_%s" % stamp)
    if os.path.exists(stage):
        shutil.rmtree(stage)
    pkg_dir = os.path.join(stage, PKG_NAME)
    os.makedirs(pkg_dir, exist_ok=True)

    missing = []
    for fn in INCLUDE_FILES:
        src = os.path.join(BASE, fn)
        if os.path.exists(src):
            shutil.copy2(src, os.path.join(pkg_dir, fn))
        else:
            missing.append(fn)

    # 使用说明
    with open(os.path.join(pkg_dir, "使用说明.txt"), "w", encoding="utf-8") as f:
        f.write(_readme_text())

    # 依赖清单
    with open(os.path.join(pkg_dir, "requirements.txt"), "w", encoding="utf-8") as f:
        f.write("numpy>=1.24\nimageio-ffmpeg>=0.4.9\npillow>=10.0\n"
                "# 声纹识别（说话人嵌入模型，推荐）：装完设置页可下载 25MB 模型\n"
                "onnxruntime>=1.16\n"
                "# 可选：本地语音识别（要另外下模型，约 1.5GB）\n"
                "# faster-whisper>=1.0.0\n")

    # 可选：自带 Python 运行时
    runtime_src = os.path.join(BASE, "runtime")
    if with_runtime and os.path.isdir(runtime_src):
        shutil.copytree(runtime_src, os.path.join(pkg_dir, "runtime"),
                        symlinks=False, ignore=shutil.ignore_patterns("__pycache__"))
    elif with_runtime:
        print("  ⚠ 没有 runtime/ 目录，跳过运行时打包。")
        print("    下载自重定位 Python：https://github.com/astral-sh/python-build-standalone")
        print("    解压后把目录命名为 runtime/ 放到项目根目录，再执行本脚本。")

    # 打包
    n = 0
    with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED) as z:
        for root, dirs, files in os.walk(stage):
            dirs[:] = [d for d in dirs if d not in EXCLUDE_DIRS]
            for fn in files:
                if fn in EXCLUDE_FILES or fn.endswith(".pyc"):
                    continue
                p = os.path.join(root, fn)
                z.write(p, os.path.relpath(p, stage))
                n += 1

    shutil.rmtree(stage, ignore_errors=True)

    size = os.path.getsize(zip_path)
    print("  ✓ 打包完成：%s" % zip_path)
    print("    文件 %d 个，体积 %.1f MB" % (n, size / 1024 / 1024))
    if missing:
        print("  ⚠ 源文件缺失（未打进包）：%s" % ", ".join(missing))
    print("")
    print("  拷到另一台 Mac 解压 → 双击 launch.command 即可。")
    print("  包内不含任何 Key，各机器首次启动时各填各的。")
    return zip_path


if __name__ == "__main__":
    args = sys.argv[1:]
    out = None
    rt = "--with-runtime" in args
    if "--out" in args:
        i = args.index("--out")
        if i + 1 < len(args):
            out = args[i + 1]
    print("")
    print("  会议录音纪要 · 打包")
    print("  ─────────────────────────────────────────")
    build(out_dir=out, with_runtime=rt)
