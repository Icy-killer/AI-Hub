"""AI 漫剧引擎 · 命令行入口。

DSH 插件通过子进程调用本 CLI（`python -m manju.cli <子命令> --参数`）。
所有输出都是 JSON（`--json`）或人类可读文本，便于插件解析。
"""
from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path
from typing import Any

from . import agents, assemble, config, images, media, schema, validate, video
from .comfy import ComfyClient
from .llm import LocalLLM, make_llm


def _out(obj: Any, as_json: bool) -> None:
    if as_json:
        print(json.dumps(obj, ensure_ascii=False, indent=2))
    else:
        if isinstance(obj, str):
            print(obj)
        else:
            print(json.dumps(obj, ensure_ascii=False, indent=2))


def _project_paths(project: str) -> dict[str, Path]:
    p = config.project_dir(project)
    return {
        "root": p,
        "script": p / "01_script",
        "storyboard": p / "02_storyboard",
        "assets": p / "03_assets",
        "keyframes": p / "04_keyframes",
        "clips": p / "05_clips",
        "audio": p / "06_audio",
        "assembly": p / "07_assembly",
    }


# ---------------------------------------------------------------- doctor

def cmd_doctor(args: argparse.Namespace) -> int:
    comfy = ComfyClient()
    llm = make_llm()
    ch = comfy.health()
    lh = llm.health()
    ffmpeg_ok = media.FFMPEG and Path(media.FFMPEG).exists()
    report = {
        "comfyui": ch,
        "llm": lh,
        "ffmpeg": {"ok": ffmpeg_ok, "path": media.FFMPEG},
        "root": str(config.ROOT),
        "projects": [p.name for p in sorted(config.DIRS["projects"].iterdir())]
        if config.DIRS["projects"].exists() else [],
        "swap": _swap_usage(),
    }
    if args.json:
        _out(report, True)
    else:
        print(f"项目根      : {report['root']}")
        print(f"ComfyUI     : {'✅ ' + str(ch.get('comfyui_version')) if ch['ok'] else '❌ ' + str(ch.get('error'))}")
        print(f"LLM         : {'✅ ' + str(config.LLM_MODEL) if lh['ok'] else '❌ ' + str(lh.get('error'))}")
        print(f"ffmpeg      : {'✅ ' + media.FFMPEG if ffmpeg_ok else '❌ 未找到'}")
        print(f"swap        : {report['swap']}")
        print(f"已有项目    : {report['projects'] or '（无）'}")
    return 0


def _swap_usage() -> str:
    import subprocess
    try:
        out = subprocess.run(["sysctl", "vm.swapusage"], capture_output=True,
                             text=True, timeout=10).stdout.strip()
        return out
    except Exception:  # noqa: BLE001
        return "unknown"


# ---------------------------------------------------------------- script

def cmd_script(args: argparse.Namespace) -> int:
    ag = agents.Agents()
    data = ag.write_script(
        args.theme, genre=args.genre, tone=args.tone,
        total_seconds=args.seconds, characters_hint=args.characters,
        conflict=args.conflict)
    paths = _project_paths(args.project)
    schema.write_json(paths["script"] / "script.json", data)
    md = _script_to_markdown(data)
    (paths["script"] / "script.md").write_text(md, encoding="utf-8")
    _out({"ok": True, "project": args.project,
          "title": data.get("title"),
          "characters": [c.get("name") for c in data.get("characters", [])],
          "beats": len(data.get("beats", [])),
          "path": str(paths["script"] / "script.json")}, True)
    return 0


def _script_to_markdown(data: dict[str, Any]) -> str:
    L = [f"# {data.get('title','')}", ""]
    if data.get("logline"):
        L += [f"> {data['logline']}", ""]
    L += ["## 人物", ""]
    for c in data.get("characters", []):
        L += [f"### {c.get('name')}（{c.get('id')}）",
              f"- 定位：{c.get('role','')}",
              f"- 外貌：{c.get('appearance','')}",
              f"- 气质：{c.get('personality','')}",
              f"- 音色：{c.get('voice_tone','')}",
              f"- **连续性锁**：`{c.get('continuity_lock','')}`", ""]
    L += ["## 场景", ""]
    for s in data.get("scenes", []):
        L += [f"- **{s.get('id')}** {s.get('location','')}"
              f"（{s.get('time_of_day','')}，{s.get('lighting','')}）",
              f"  - 场景锁：`{s.get('scene_lock','')}`"]
    L += ["", "## 道具", ""]
    for p in data.get("props", []):
        L += [f"- **{p.get('id')}** {p.get('name','')}：`{p.get('prop_lock','')}`"]
    L += ["", "## 节拍", ""]
    for b in data.get("beats", []):
        L += [f"### {b.get('id')}（{b.get('duration_estimate','')}s，{b.get('beat_type','')}）",
              b.get("action", "")]
        for d in b.get("dialogue") or []:
            L += [f"> {d.get('character','')}：{d.get('line','')}"]
        L += [""]
    return "\n".join(L)


# ---------------------------------------------------------------- storyboard

def cmd_storyboard(args: argparse.Namespace) -> int:
    paths = _project_paths(args.project)
    script_file = paths["script"] / "script.json"
    if not script_file.exists():
        print(f"❌ 缺少剧本：{script_file}", file=sys.stderr)
        return 1
    script = schema.read_json(script_file)

    ag = agents.Agents()
    sb = ag.make_storyboard(script, project=args.project, aspect=args.aspect)

    # 归一化：角色/场景/道具引用从名字改成 id
    renames = validate.normalize_ids(sb, script)
    # ★★ 2026-12-06 真 bug 修复：台词塞不下 → 整阶段被判失败。
    #   LLM 写的分镜里，偶尔有一两句台词比镜头时长长 1 秒左右
    #   （实测 17 镜里有 3 镜），validate 就把它记成 problem →
    #   CLI 返回退出码 2 → 阶段被判「失败」→ 还白白重试 3 次
    #   （每次都要重跑一遍 LLM 分镜，非常慢），界面显示「重试 3 次仍失败」，
    #   但 storyboard.json 其实**已经写好了**。
    #   → 这里先把镜头时长**自动撑到能装下台词**（总时长随之更新），
    #     再做严格校验。这样是「修好」而不是「糊过去」。
    fitted = _fit_shot_durations(sb)
    problems = validate.validate_storyboard(sb, script)
    schema.write_json(paths["storyboard"] / "storyboard.json", sb)
    (paths["storyboard"] / "storyboard.md").write_text(
        _storyboard_to_markdown(sb), encoding="utf-8")
    _out({"ok": not problems, "project": args.project,
          "summary": validate.summary(sb), "renames": renames,
          "problems": problems, "duration_fits": fitted,
          "path": str(paths["storyboard"] / "storyboard.json")}, True)
    return 0 if not problems else 2


def _fit_shot_durations(sb: dict[str, Any]) -> list[dict[str, Any]]:
    """把每镜的时长撑到刚好装得下它的台词。

    ★ 2026-12-06：LLM 给的镜头时长偶尔短于台词朗读时间。
    直接判失败会让整个分镜阶段白跑 3 次；自动把镜头拉长更符合「镜头要装得下话」。
    改动会被记录在 duration_fits 里，界面上能看见是哪几镜被拉长了。
    """
    out: list[dict[str, Any]] = []
    shots = sb.get("shots") or []
    for s in shots:
        dur = float(s.get("duration_seconds") or 0)
        need = 0.0
        for dlg in s.get("dialogue") or []:
            need = max(need, len(str(dlg.get("line") or "")) / validate.CHARS_PER_SECOND)
        if need <= 0:
            continue
        want = round(need + 0.5, 1)      # 台词读完 + 0.5s 缓冲
        if want > dur + 0.01:
            s["duration_seconds"] = want
            out.append({"shot": s.get("id"), "from": dur, "to": want})
    if out:
        # 总时长跟着更新，否则会和 declared_seconds 对不上（校验器会报）
        sb["total_seconds"] = round(
            sum(float(s.get("duration_seconds") or 0) for s in shots), 1)
    return out


def _storyboard_to_markdown(sb: dict[str, Any]) -> str:
    L = [f"# 分镜表 · {sb.get('project','')}", "",
         f"画幅：{sb.get('aspect','')} ｜ 总时长：{sb.get('total_seconds','')}s", "",
         "| 镜头 | 时长 | 景别 | 机位 | 运镜 | 动作 | 衔接 |",
         "|---|---|---|---|---|---|---|"]
    for s in sb.get("shots", []):
        acts = (s.get("action", "") or "").replace("|", "/")[:40]
        L.append(f"| {s.get('id')} | {s.get('duration_seconds')}s | {s.get('shot_size')} | "
                 f"{s.get('camera_angle','')} | {s.get('camera_move')} | {acts} | "
                 f"{s.get('continuity_from') or '—'} |")
    L += ["", "## 逐镜提示词", ""]
    for s in sb.get("shots", []):
        L += [f"### {s.get('id')} · {s.get('duration_seconds')}s"
              f"{'  ⭐关键' if s.get('is_key_moment') else ''}", "",
              f"- 画面：`{s.get('image_prompt','')}`",
              f"- 运动：`{s.get('video_prompt','')}`",
              f"- 服装锁：`{s.get('costume_lock','')}`", ""]
        for d in s.get("dialogue") or []:
            L.append(f"  > {d.get('character','')}：{d.get('line','')}")
    return "\n".join(L)


# ---------------------------------------------------------------- assets

def cmd_assets(args: argparse.Namespace) -> int:
    paths = _project_paths(args.project)
    script = schema.read_json(paths["script"] / "script.json")
    ag = agents.Agents()

    # ★★ 2026-12-06 真 bug 修复（实测踩到）：
    #   这一阶段要跑 3 次 LLM（风格圣经 / 资产层 / 造型表），实测耗时 **34 分钟**。
    #   之前任何一步返回的形状不对（比如模型只回了个列表
    #   ["都市悬疑","现实主义剧情"]），都会在后面崩掉 → **34 分钟全白跑**。
    #   现在：
    #     ① 每个 Agent 的返回都过 agents.ensure_dict() 校正成 dict；
    #     ② **每一步跑完立刻落盘**（不要等三步全跑完才写），
    #        这样第三步挂了，前两步的结果还在，重跑能续上；
    #     ③ 三个环节互相独立，一个失败不影响其它两个的产物。
    made: dict[str, list[str]] = {"characters": [], "scenes": [], "props": []}
    errors: list[str] = []

    # ---- 1. 风格圣经 ----
    try:
        style = ag.make_style_bible(script)
    except Exception as e:  # noqa: BLE001
        style = {}
        errors.append(f"风格圣经失败：{e}")
    schema.write_json(paths["assets"] / "style_guide.json", style)
    (paths["assets"] / "style_guide.md").write_text(
        _style_to_markdown(style), encoding="utf-8")

    # ---- 2. 资产层 ----
    try:
        assets = ag.make_assets(script, style_bible=json.dumps(style, ensure_ascii=False))
    except Exception as e:  # noqa: BLE001
        assets = {}
        errors.append(f"资产层失败：{e}")
    schema.write_json(paths["assets"] / "assets.json", assets)

    # ---- 3. 造型表 ----
    try:
        costumes = ag.make_costumes(script, assets)
    except Exception as e:  # noqa: BLE001
        costumes = {}
        errors.append(f"造型表失败：{e}")
    schema.write_json(paths["assets"] / "costumes.json", costumes)

    gen = images.ImageGenerator(backend=args.backend)
    ss = gen.style_suffix(style)
    neg = gen.negative(style)

    if args.with_images:
        # ★ 2026-12-06：美术总监返回的角色字段名实测有三种
        #   （characters / character_anchors / character_reference_sheets），
        #   只认 "characters" 的话 → 角色锚点图一张都不出，
        #   跨镜一致性直接失效（而且不报错）。
        #   → 统一用一个取法。
        char_list: list[dict[str, Any]] = []
        for key in ("characters", "character_anchors", "character_reference_sheets"):
            v = assets.get(key)
            if isinstance(v, list) and v:
                char_list = [c for c in v if isinstance(c, dict)]
                break
        for c in char_list:
            try:
                cid = str(c.get("id") or c.get("character_id") or c.get("char_id") or "")
                if not cid:
                    continue
                p = gen.character_anchor(c, ss, neg)
                dest = paths["assets"] / "characters" / f"{cid}.png"
                dest.write_bytes(p.read_bytes())
                made["characters"].append(str(dest))
            except Exception as e:  # noqa: BLE001
                made["characters"].append(f"失败: {e}")

    _out({"ok": not errors, "project": args.project,
          "style": style, "made": made, "errors": errors}, True)
    return 0 if not errors else 2


def _style_to_markdown(style: dict[str, Any]) -> str:
    L = ["# 视觉风格圣经", ""]
    if not isinstance(style, dict):
        return L[0] + "\n\n（风格圣经格式异常，已跳过）\n"
    for k, v in style.items():
        L.append(f"- **{k}**：{v}")
    return "\n".join(L)


# ---------------------------------------------------------------- keyframes

def cmd_keyframes(args: argparse.Namespace) -> int:
    paths = _project_paths(args.project)
    sb = schema.read_json(paths["storyboard"] / "storyboard.json")
    script = schema.read_json(paths["script"] / "script.json")
    shots = [schema.Shot(s) for s in sb.get("shots", [])]

    style = {}
    sg = paths["assets"] / "style_guide.json"
    if sg.exists():
        style = schema.read_json(sg)
    assets = {}
    af = paths["assets"] / "assets.json"
    if af.exists():
        assets = schema.read_json(af)

    gen = images.ImageGenerator(backend=args.backend,
                                ipadapter_weight=args.ipadapter_weight)
    ss = gen.style_suffix(style)
    neg = gen.negative(style)

    anchor_dir = paths["assets"] / "characters"
    if gen.ipadapter_available():
        print(f"  ↳ IP-Adapter 已启用（角色一致性参考图：{anchor_dir}）", flush=True)
    else:
        print("  ↳ IP-Adapter 未就绪，使用纯文字锁", flush=True)

    out_dir = paths["keyframes"]
    out_dir.mkdir(parents=True, exist_ok=True)
    made = []
    # ★ 2026-12-06：失败镜头记录（原来失败被静默吞掉，阶段报 ok 但 0 产出）
    failed: list[dict[str, Any]] = []
    for i, shot in enumerate(shots, 1):
        if args.only and shot.id not in args.only:
            continue
        dest = out_dir / f"{shot.id}.png"
        if dest.exists() and not args.force:
            made.append(str(dest))
            continue
        print(f"[{i}/{len(shots)}] 出关键帧 {shot.id} …", flush=True)

        # 纯文字镜（黑屏字幕）不走扩散模型——FLUX 渲染中文不可靠（实测出过乱码）
        if images.is_text_only_shot(shot):
            print(f"  ↳ 文字镜，用 ffmpeg 直接渲染", flush=True)
            _render_text_card(shot, dest, args.aspect)
            made.append(str(dest))
            continue

        try:
            p = gen.keyframe(shot, ss, neg, aspect=args.aspect,
                             script=script, assets=assets,
                             anchor_dir=anchor_dir,
                             use_ipadapter=not args.no_ipadapter)
            dest.write_bytes(p.read_bytes())
            made.append(str(dest))
        except Exception as e:  # noqa: BLE001
            # ★★ 2026-12-06 真 bug 修复：原来这里只 print 到 stderr，
            #   **既不记进 made、也不影响 ok** → 整阶段报 "ok:true, count:0"
            #   → 界面显示「完成」，但目录里一张图都没有（静默失败）。
            #   实测：ComfyUI 生成成功（S01_00006_.png 已落盘），
            #   但引擎超时/取文件失败被这里吞掉 → 阶段「成功」但 0 产出。
            #   → 现在把失败**记进 failed 列表**，并且只要有失败就让 ok=False。
            failed.append({"shot": shot.id, "error": f"{type(e).__name__}: {e}"})
            print(f"  ❌ {shot.id}: {e}", file=sys.stderr)
    _out({"ok": not failed, "made": made, "failed": failed, "count": len(made),
          "ipadapter": gen.ipadapter_available()}, True)
    # ★ 有镜头失败 → 退出码非 0，让上层知道「没跑完」，
    #   但产物保留（上层会判成 degraded，可点「继续」补齐）。
    return 0 if not failed else 2


def _is_text_only_shot(shot: schema.Shot) -> bool:
    """判断是否是纯文字卡镜头（黑屏字幕）。"""
    text = (shot.get("shot_size", "") + shot.image_prompt).lower()
    return ("黑屏" in shot.image_prompt or "black screen" in text
            or "text fades" in text or "字幕浮现" in shot.image_prompt)


def _render_text_card(shot: schema.Shot, dest: Path, aspect: str) -> None:
    """用 ffmpeg 渲染黑底文字卡，中文准确。"""
    import re as _re
    from . import media as _media
    w, h = images._keyframe_size(aspect)
    # 从 image_prompt / action 里抽中文台词
    candidates = _re.findall(r"[“\"]([^”\"]{2,40})[”\"]", shot.image_prompt)
    if not candidates:
        candidates = _re.findall(r"[“\"]([^”\"]{2,40})[”\"]", str(shot.get("action", "")))
    text = candidates[0] if candidates else str(shot.get("action", ""))[:20]
    text = text.replace("'", "’").replace(":", "：").replace("\\", "/")
    font = "/System/Library/Fonts/Supplemental/Songti.ttc"
    vf = (f"drawtext=fontfile='{font}':text='{text}':"
          f"fontcolor=white:fontsize={int(h * 0.035)}:"
          f"x=(w-text_w)/2:y=(h-text_h)/2:"
          f"alpha=0.95")
    _media.ffmpeg(["-f", "lavfi", "-i", f"color=c=black:s={w}x{h}:d=1",
                   "-vf", vf, "-frames:v", "1", str(dest)])


# ---------------------------------------------------------------- video

def _unload_local_llm() -> None:
    """卸载本地 LLM，释放内存给视频生成。"""
    import subprocess
    try:
        out = subprocess.run(["pgrep", "-f", "llama-server"],
                             capture_output=True, text=True, timeout=10).stdout.split()
        if out:
            subprocess.run(["pkill", "-f", "llama-server"], timeout=15)
            print(f"已卸载本地 LLM（PID {', '.join(out)}），释放内存给视频生成", flush=True)
    except Exception as e:  # noqa: BLE001
        print(f"（未能自动卸载 LLM：{e}）", flush=True)


def cmd_video(args: argparse.Namespace) -> int:
    paths = _project_paths(args.project)
    sb = schema.read_json(paths["storyboard"] / "storyboard.json")
    shots = [schema.Shot(s) for s in sb.get("shots", [])]

    # 资源纪律：本地 LLM 常驻 ~44GB 会把 swap 打满，视频速度掉 10 倍。
    if not args.keep_llm:
        _unload_local_llm()

    style = {}
    sg = paths["assets"] / "style_guide.json"
    if sg.exists():
        style = schema.read_json(sg)
    neg = config.NEGATIVE_PHOTO
    if style.get("negative"):
        neg = f"{neg}, {style['negative']}"

    def progress(i, n, sid, msg):
        print(f"[{i}/{n}] {sid} {msg}", flush=True)

    # ★★ 2026-12-05：tier=h3 → 走 MiniMax H3 云端（极高标准档）
    #   —— 云端出片带原生音轨、分辨率可到 2K
    if args.tier == "h3":
        from . import videogen_h3
        st = videogen_h3.engine_status()
        _out({"engine": "minimax_h3", "status": st}, True)
        if not st.get("available"):
            print("❌ MiniMax H3 未配置 API Key（data/.env 的 MINIMAX_API_KEY）", flush=True)
            return 2
        gen = videogen_h3.H3VideoGenerator(tier_name="h3", aspect=args.aspect)
        clips = []
        for i, shot in enumerate(shots, 1):
            dest = paths["clips"] / f"{shot.id}.mp4"
            if dest.exists() and not args.force:
                continue
            kf = paths["keyframes"] / f"{shot.id}.png"
            if not kf.exists():
                continue
            progress(i, len(shots), shot.id, "MiniMax H3 生成中（云端）")
            clips.append(gen.generate_clip(shot, kf, paths["clips"]))
        checks = video.verify_chain(clips)
        schema.write_json(paths["clips"] / "chain_check.json", checks)
        _out({"ok": True, "engine": "minimax_h3", "clips": len(clips),
              "chain": checks}, True)
        return 0

    if args.engine != "comfy":
        # MLX 路线（Apple Silicon 原生，快约 6 倍）
        from . import videogen_mlx
        st = videogen_mlx.engine_status()
        _out({"engine": args.engine, "status": st}, True)
        gen = videogen_mlx.MLXVideoGenerator(engine=args.engine, aspect=args.aspect)
        clips = []
        for i, shot in enumerate(shots, 1):
            dest = paths["clips"] / f"{shot.id}.mp4"
            if dest.exists() and not args.force:
                continue
            kf = paths["keyframes"] / f"{shot.id}.png"
            if not kf.exists():
                continue
            progress(i, len(shots), shot.id, "MLX 生成中")
            clips.append(gen.generate_clip(shot, kf, paths["clips"]))
        checks = video.verify_chain(clips)
        schema.write_json(paths["clips"] / "chain_check.json", checks)
        _out({"ok": True, "engine": args.engine, "clips": len(clips),
              "chain": checks}, True)
        return 0

    clips = video.generate_sequence(
        shots, paths["keyframes"], paths["clips"],
        tier_name=args.tier, aspect=args.aspect, negative=neg,
        resume=not args.force, on_progress=progress)

    checks = video.verify_chain(clips)
    schema.write_json(paths["clips"] / "chain_check.json", checks)
    _out({"ok": True, "clips": len(clips),
          "total_seconds_taken": round(sum(c.seconds_taken for c in clips), 1),
          "chain": checks}, True)
    return 0


# ---------------------------------------------------------------- assemble

def cmd_assemble(args: argparse.Namespace) -> int:
    paths = _project_paths(args.project)
    sb = schema.read_json(paths["storyboard"] / "storyboard.json")
    shots = [schema.Shot(s) for s in sb.get("shots", [])]

    from .video import ClipResult
    clips = []
    for s in shots:
        p = paths["clips"] / f"{s.id}.mp4"
        if not p.exists():
            print(f"❌ 缺少片段：{p}", file=sys.stderr)
            return 1
        last = paths["clips"] / f"{s.id}_last.png"
        clips.append(ClipResult(
            shot_id=s.id, path=p, frames=config.frames_for(s.duration),
            seconds=config.seconds_for(config.frames_for(s.duration)),
            seconds_taken=0.0,
            last_frame_path=last if last.exists() else None))

    res = assemble.assemble(
        args.project, shots, clips, aspect=args.aspect,
        crossfade=args.crossfade,
        dialog=(paths["audio"] / "dialog.wav") if (paths["audio"] / "dialog.wav").exists() else None,
        bgm=(paths["audio"] / "bgm.mp3") if (paths["audio"] / "bgm.mp3").exists() else None)

    cover = assemble.make_preview(res.video, name=f"{args.project}_{args.aspect}.jpg")
    _out({"ok": True, "video": str(res.video), "srt": str(res.srt),
          "cover": str(cover), "duration": res.duration,
          "resolution": f"{res.width}x{res.height}", "meta": res.meta}, True)
    return 0


def cmd_voice(args: argparse.Namespace) -> int:
    """生成配音 / 音轨（2026-11-30 新增）。

    用本机 macOS `say` 给每个角色分一个音色，逐句合成，
    按字幕时间轴拼成 ``06_audio/dialog.wav`` —— assemble 阶段会自动混进去。
    """
    from . import voice as V

    paths = _project_paths(args.project)
    sb_path = paths["storyboard"] / "storyboard.json"
    if not sb_path.exists():
        print(f"❌ 缺少分镜文件：{sb_path}", file=sys.stderr)
        return 1
    sb = schema.read_json(sb_path)
    shots = [dict(s) for s in (sb.get("shots") or [])]

    # 角色表（从资产层拿；没有就从分镜里出现过的说话人兜底）
    characters: list[dict[str, Any]] = []
    assets_file = paths["assets"] / "assets.json"
    if assets_file.exists():
        assets = schema.read_json(assets_file)
        characters = list(assets.get("characters") or [])
    # 资产层可能把角色写在 characters/*.json 里
    if not characters:
        cdir = paths["assets"] / "characters"
        if cdir.exists():
            for f in sorted(cdir.glob("*.json")):
                try:
                    d = schema.read_json(f)
                except Exception:       # noqa: BLE001
                    continue
                if isinstance(d, dict):
                    characters.append(d)
    if not characters:
        seen: list[str] = []
        for s in shots:
            for d in (s.get("dialogue") or []):
                who = str((d or {}).get("speaker")
                          or (d or {}).get("character") or "").strip()
                if who and who not in seen:
                    seen.append(who)
        characters = [{"id": n, "name": n, "gender": "neutral"} for n in seen]

    # 字幕时间轴（用来对位；没有就按顺序排）
    cues: list[dict[str, Any]] = []
    srt = paths["assembly"] / "subtitle.srt"
    if srt.exists():
        cues = _parse_srt(srt.read_text(encoding="utf-8"))

    res = V.synthesize(paths["root"], shots, characters=characters,
                       cue_timeline=cues)
    if not res.ok:
        print(f"❌ 配音没做成：{res.error}", file=sys.stderr)
        _out({"ok": False, "error": res.error}, True)
        return 1
    _out({"ok": True, "engine": res.engine, "track": res.track_path,
          "duration": res.duration, "lines": len(res.lines),
          "voice_map": res.voice_map}, True)
    return 0


def _parse_srt(text: str) -> list[dict[str, Any]]:
    """极简 SRT 解析 → [{start, end, text}]（只取时间轴与文本）。"""
    import re as _re
    out: list[dict[str, Any]] = []

    def _ts(s: str) -> float:
        m = _re.search(r"(\d+):(\d+):(\d+)[,.](\d+)", s)
        if not m:
            return 0.0
        h, mi, se, ms = (int(x) for x in m.groups())
        return h * 3600 + mi * 60 + se + ms / 1000.0

    blocks = [b for b in text.replace("\r\n", "\n").split("\n\n") if b.strip()]
    for b in blocks:
        lines = [x for x in b.split("\n") if x.strip()]
        if len(lines) < 2:
            continue
        tl = None
        for ln in lines:
            if "-->" in ln:
                tl = ln
                break
        if not tl:
            continue
        left, right = tl.split("-->")
        body = "\n".join(lines[lines.index(tl) + 1:]).strip()
        out.append({"start": _ts(left), "end": _ts(right), "text": body})
    return out


# ---------------------------------------------------------------- run

def cmd_anchors(args: argparse.Namespace) -> int:
    """生成角色锚点图（IP-Adapter 的前提，也是一致性的基础）。"""
    paths = _project_paths(args.project)
    assets_file = paths["assets"] / "assets.json"
    if not assets_file.exists():
        print(f"❌ 缺少资产文件：{assets_file}", file=sys.stderr)
        return 1
    assets = schema.read_json(assets_file)

    style = {}
    sg = paths["assets"] / "style_guide.json"
    if sg.exists():
        style = schema.read_json(sg)

    gen = images.ImageGenerator(backend=args.backend,
                                ipadapter_weight=args.ipadapter_weight)
    ss = gen.style_suffix(style)
    neg = gen.negative(style)

    anchor_dir = paths["assets"] / "characters"
    print(f"生成角色锚点 → {anchor_dir}", flush=True)
    made = gen.generate_anchors(assets, ss, neg, anchor_dir, force=args.force)
    _out({"ok": True, "anchors": made, "count": len(made)}, True)
    return 0


def cmd_models(args: argparse.Namespace) -> int:
    from . import daemon
    inv = daemon.model_inventory()
    inv["progress"] = daemon.model_progress_pct()
    inv["ok"] = True
    _out(inv, True)
    return 0


def cmd_daemon(args: argparse.Namespace) -> int:
    from . import daemon
    r = daemon.daemon_action(args.action, args.project, args.aspect)
    r["ok"] = r.get("state") not in ("error", "failed")
    _out(r, True)
    return 0 if r["ok"] else 1


def cmd_run(args: argparse.Namespace) -> int:
    """一键全流程。"""
    steps = []
    ns = argparse.Namespace(**vars(args))
    for name, fn in (("script", cmd_script), ("storyboard", cmd_storyboard),
                     ("assets", cmd_assets), ("keyframes", cmd_keyframes),
                     ("video", cmd_video), ("assemble", cmd_assemble)):
        if getattr(args, "only_step", None) and name not in args.only_step:
            continue
        print(f"\n===== 阶段：{name} =====", flush=True)
        rc = fn(ns)
        steps.append((name, rc))
        if rc != 0:
            print(f"❌ {name} 失败（rc={rc}）", file=sys.stderr)
            break
    _out({"ok": all(rc == 0 for _, rc in steps),
          "steps": [{"name": n, "rc": rc} for n, rc in steps]}, True)
    return 0 if all(rc == 0 for _, rc in steps) else 1


# ---------------------------------------------------------------- status

def cmd_status(args: argparse.Namespace) -> int:
    paths = _project_paths(args.project)
    info: dict[str, Any] = {"project": args.project, "root": str(paths["root"])}
    for key, p in paths.items():
        if key == "root":
            continue
        info[key] = {
            "exists": p.exists(),
            "files": len(list(p.rglob("*"))) if p.exists() else 0,
        }
    sb_file = paths["storyboard"] / "storyboard.json"
    if sb_file.exists():
        sb = schema.read_json(sb_file)
        info["storyboard_summary"] = validate.summary(sb)
    clips = sorted(paths["clips"].glob("*.mp4"))
    info["clips"] = [{"name": c.name,
                      "seconds": round(media.duration(c), 2)} for c in clips]
    outs = []
    for d in (config.OUT_VERTICAL, config.OUT_HORIZONTAL):
        if d.exists():
            for f in sorted(d.glob(f"{args.project}*")):
                outs.append(str(f))
    info["outputs"] = outs
    _out(info, True)
    return 0


# ---------------------------------------------------------------- probe

def cmd_probe(args: argparse.Namespace) -> int:
    from .capability import probe_all
    result = probe_all(aspect=args.aspect, quick=args.quick)
    out = config.DIRS["docs"] / "capability.json"
    schema.write_json(out, result)
    _out({"ok": True, "path": str(out), "result": result}, True)
    return 0


# ---------------------------------------------------------------- main

def _sub(ap: argparse.ArgumentParser, name: str, help_text: str):
    """建子命令，并让 `--json` 在子命令之后也生效（插件习惯写在后面）。"""
    p = ap.add_parser(name, help=help_text)
    p.add_argument("--json", action="store_true", default=argparse.SUPPRESS,
                   help="输出 JSON")
    return p


def build_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(prog="manju", description="AI 漫剧本地流水线")
    ap.add_argument("--json", action="store_true", default=False, help="输出 JSON")
    sub = ap.add_subparsers(dest="cmd", required=True)

    p = _sub(sub, "doctor", "环境自检")
    p.set_defaults(func=cmd_doctor)

    p = _sub(sub, "script", "生成剧本")
    p.add_argument("theme")
    p.add_argument("--project", required=True)
    p.add_argument("--genre", default="都市悬疑")
    p.add_argument("--tone", default="写实、克制、紧张")
    p.add_argument("--seconds", type=int, default=60)
    p.add_argument("--characters", default="2-3 个核心人物")
    p.add_argument("--conflict", default="一个具体且可视化的矛盾")
    p.set_defaults(func=cmd_script)

    p = _sub(sub, "storyboard", "生成分镜表")
    p.add_argument("--project", required=True)
    p.add_argument("--aspect", default=config.DEFAULT_ASPECT)
    p.set_defaults(func=cmd_storyboard)

    p = _sub(sub, "assets", "生成资产层（角色/服装/场景/道具 + 风格圣经）")
    p.add_argument("--project", required=True)
    p.add_argument("--backend", default="flux")
    p.add_argument("--with-images", action="store_true")
    p.set_defaults(func=cmd_assets)

    p = _sub(sub, "keyframes", "生成分镜关键帧")
    p.add_argument("--project", required=True)
    p.add_argument("--aspect", default=config.DEFAULT_ASPECT)
    p.add_argument("--backend", default="flux")
    p.add_argument("--only", nargs="*")
    p.add_argument("--force", action="store_true")
    p.add_argument("--no-ipadapter", action="store_true", help="关闭 IP-Adapter 参考图")
    p.add_argument("--ipadapter-weight", type=float, default=0.75,
                   help="IP-Adapter 权重（0.6~0.85 写实区间）")
    p.set_defaults(func=cmd_keyframes)

    p = _sub(sub, "video", "生成视频片段（自动维持无缝衔接链）")
    p.add_argument("--project", required=True)
    p.add_argument("--aspect", default=config.DEFAULT_ASPECT)
    p.add_argument("--tier", default=config.VIDEO_TIER)
    p.add_argument("--force", action="store_true")
    p.add_argument("--keep-llm", action="store_true", help="保留本地 LLM 常驻（会拖慢视频生成）")
    p.add_argument("--engine", default="comfy",
                   choices=["comfy", "ltx", "wan"],
                   help="comfy=Wan2.2 via ComfyUI; ltx=LTX-2.3 MLX(支持首尾帧双控); wan=Wan2.2 MLX")
    p.set_defaults(func=cmd_video)

    p = _sub(sub, "assemble", "拼装成片")
    p.add_argument("--project", required=True)
    p.add_argument("--aspect", default=config.DEFAULT_ASPECT)
    p.add_argument("--crossfade", type=float, default=0.3)
    p.set_defaults(func=cmd_assemble)

    p = _sub(sub, "audio", "生成配音 / 音轨（本机 say，字幕对位）")
    p.add_argument("--project", required=True)
    p.set_defaults(func=cmd_voice)

    p = _sub(sub, "run", "一键全流程")
    p.add_argument("theme")
    p.add_argument("--project", required=True)
    p.add_argument("--genre", default="都市悬疑")
    p.add_argument("--tone", default="写实、克制、紧张")
    p.add_argument("--seconds", type=int, default=60)
    p.add_argument("--characters", default="2-3 个核心人物")
    p.add_argument("--conflict", default="一个具体且可视化的矛盾")
    p.add_argument("--aspect", default=config.DEFAULT_ASPECT)
    p.add_argument("--backend", default="flux")
    p.add_argument("--tier", default=config.VIDEO_TIER)
    p.add_argument("--crossfade", type=float, default=0.3)
    p.add_argument("--only-step", nargs="*")
    p.add_argument("--force", action="store_true")
    p.set_defaults(func=cmd_run)

    p = _sub(sub, "status", "项目状态")
    p.add_argument("--project", required=True)
    p.set_defaults(func=cmd_status)

    p = _sub(sub, "probe", "本地能力探测")
    p.add_argument("--aspect", default=config.DEFAULT_ASPECT)
    p.add_argument("--quick", action="store_true")
    p.set_defaults(func=cmd_probe)

    p = _sub(sub, "anchors", "生成角色锚点图（IP-Adapter 前提）")
    p.add_argument("--project", required=True)
    p.add_argument("--backend", default="flux")
    p.add_argument("--force", action="store_true")
    p.add_argument("--ipadapter-weight", type=float, default=0.75)
    p.set_defaults(func=cmd_anchors)

    p = _sub(sub, "models", "模型资产盘点")
    p.set_defaults(func=cmd_models)

    p = _sub(sub, "daemon", "后台流水线守护")
    p.add_argument("action", choices=["status", "start", "stop"])
    p.add_argument("--project", default="试播集01")
    p.add_argument("--aspect", default=config.DEFAULT_ASPECT)
    p.set_defaults(func=cmd_daemon)

    return ap


def main(argv: list[str] | None = None) -> int:
    config.load_env_file()
    ap = build_parser()
    args = ap.parse_args(argv)
    if not hasattr(args, "json"):
        args.json = False
    try:
        return args.func(args)
    except KeyboardInterrupt:
        print("已中断", file=sys.stderr)
        return 130


if __name__ == "__main__":
    raise SystemExit(main())
