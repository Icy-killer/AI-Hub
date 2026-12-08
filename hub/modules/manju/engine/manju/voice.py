"""本地漫剧 · 配音 / 音轨（2026-11-30 新增）。

【为什么做这个】
--------------
以前成片是**默片** —— 画面有了、字幕有了，就是没声音。
这一阶段补上：按分镜里的台词，给每个角色分配一个声音，
逐句合成配音，再按字幕时间轴拼成整条音轨，最后混进成片。

【用什么合成】
------------
优先用**本机 macOS `say`**：
  · 完全离线、免费、秒出 —— 不占显卡、不排队
  · 21 个中文音色，够区分不同角色
  · 不依赖任何付费 API，符合本项目「本地优先」的底线

如果系统没有 `say`（理论上不会），退化成**静音轨**：
成片照样能出，只是没有声音 —— 绝不因为配音失败卡住整条流水线。

【角色 → 音色】
----------------
剧本里有角色表（人物/性别/年龄）。这里按「性别 + 角色出现顺序」
稳定分配音色：同一个人每次跑都是同一个声音（确定性）。

【产物】
--------
    06_audio/
      voice_map.json      角色 → 音色的分配结果（可人工改）
      lines/<shot>-<i>.aiff   逐句配音
      track.wav           按时间轴拼好的整条音轨
      manifest.json       每句的时间轴与文件（给混音用）
"""
from __future__ import annotations

import json
import shutil
import subprocess
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from . import media

# ---------------------------------------------------------------- 音色表

# ★ 只有**能用命令行合成**的音色才可用。
#   实测（2026-11-30）：macOS 的 `say -v ?` 会列出 21 个中文音色，
#   但其中大部分（Eddy / Reed / Rocko / Flo / Grandma / Grandpa / Sandy /
#   Shelley）是「App 里的增强音色」，走 CLI 只会产出 4.6KB 的空文件。
#   真正能出声音的只有：Tingting / Sinji / Meijia。
#   所以这里不写死音色名，而是**逐个实测**，谁能用谁上（见 _working_voices）。
VOICE_POOL_FEMALE = ["Tingting", "Sinji", "Meijia"]
VOICE_POOL_MALE = ["Tingting", "Sinji", "Meijia"]
VOICE_POOL_NEUTRAL = ["Tingting", "Sinji", "Meijia"]

# 说这句的人（旁白、画外音）
NARRATOR_VOICE = "Tingting"

# 语速（词/分钟）。180 是自然中文解说速度。
DEFAULT_RATE = 180

# 探测结果缓存
_working_cache: list[str] | None = None


def _probe_voice(name: str, tmp_dir: Path) -> bool:
    """实测一个音色能不能真的合成出声音。

    判据：产出的 aiff 大于 8KB（空文件只有 4.6KB）。
    """
    try:
        tmp_dir.mkdir(parents=True, exist_ok=True)
        dest = tmp_dir / f"probe-{name}.aiff"
        ok = _synth_line("测试", dest, name)
        return bool(ok and dest.exists() and dest.stat().st_size > 8000)
    except Exception:       # noqa: BLE001
        return False


def _working_voices() -> list[str]:
    """列出**实测可用**的中文音色（带缓存）。"""
    global _working_cache
    if _working_cache is not None:
        return _working_cache
    import tempfile
    out: list[str] = []
    with tempfile.TemporaryDirectory() as td:
        tmp = Path(td)
        for v in list_voices():
            name = v["name"]
            if name in out:
                continue
            if _probe_voice(name, tmp):
                out.append(name)
    _working_cache = out
    return out


@dataclass
class VoiceAssignment:
    """一个角色的配音设置。"""
    character: str
    voice: str
    gender: str = "neutral"
    rate: int = DEFAULT_RATE
    pitch: int = 0          # 半音，-12 ~ +12


@dataclass
class LineAudio:
    """一句台词的配音。"""
    shot_id: str
    index: int
    text: str
    character: str
    path: str
    start: float
    duration: float


@dataclass
class VoiceResult:
    ok: bool
    voice_map: dict[str, Any] = field(default_factory=dict)
    lines: list[dict[str, Any]] = field(default_factory=list)
    track_path: str = ""
    duration: float = 0.0
    engine: str = ""
    error: str = ""


# ---------------------------------------------------------------- 工具

def _say_bin() -> str:
    return shutil.which("say") or "/usr/bin/say"


def list_voices() -> list[dict[str, Any]]:
    """列出可用的中文音色。

    `say -v ?` 的输出格式是：
        Eddy (中文（中国大陆）)     zh_CN    # 你好！我叫Eddy。
    —— 音色名在最前，语言代码在**括号之后**，不能简单按空格切前两段。
    """
    out: list[dict[str, Any]] = []
    exe = _say_bin()
    if not Path(exe).exists():
        return out
    try:
        p = subprocess.run([exe, "-v", "?"], capture_output=True, text=True,
                           timeout=20)
    except Exception:       # noqa: BLE001
        return out
    for line in (p.stdout or "").splitlines():
        line = line.strip()
        if not line:
            continue
        # 去掉后面的 "# 试听语"
        body = line.split("#")[0].strip()
        if not body:
            continue
        # 找语言代码（zh_CN / zh_TW / en_US …）
        code = ""
        for tok in body.split():
            if len(tok) >= 5 and tok[:2].isalpha() and "_" in tok:
                code = tok
                break
        if not code.startswith("zh"):
            continue
        # 音色名 = 语言代码之前的部分，去掉括号说明
        name = body.split(code)[0].strip()
        if "(" in name:
            name = name.split("(")[0].strip()
        if not name:
            continue
        out.append({"name": name, "locale": code, "label": line})
    return out


def _available_voices() -> set[str]:
    return {v["name"] for v in list_voices()}


def _assign_voice(gender: str, idx: int, avail: set[str]) -> str:
    """按性别选音色池，按序号稳定取一个。"""
    g = (gender or "neutral").lower()
    if g in ("male", "m", "男"):
        pool = VOICE_POOL_MALE
    elif g in ("female", "f", "女"):
        pool = VOICE_POOL_FEMALE
    else:
        pool = VOICE_POOL_NEUTRAL
    usable = [v for v in pool if v in avail]
    if not usable:
        usable = sorted(avail)
    if not usable:
        return ""
    return usable[idx % len(usable)]


def build_voice_map(characters: list[dict[str, Any]],
                    overrides: dict[str, str] | None = None) -> dict[str, Any]:
    """按角色表稳定分配音色。

    ``characters``：剧本里的人物表 [{"name":..., "gender":...}, ...]
                   也接受 {"id":..., "name":...} —— 说话人用 id 时，
                   音色表里**两个键都给**（id 和名字），台词用哪个都能查到。
    ``overrides``：人工指定 {"角色名": "音色名"}，优先级最高。
    """
    overrides = overrides or {}
    avail = set(_working_voices())
    out: dict[str, Any] = {}
    counters: dict[str, int] = {}

    def _add(key: str, gender: str, manual: bool) -> None:
        if not key or key in out:
            return
        n = counters.get(gender, 0)
        counters[gender] = n + 1
        voice = overrides.get(key) or _assign_voice(gender, n, avail)
        out[key] = {
            "voice": voice,
            "gender": gender,
            "rate": DEFAULT_RATE,
            "pitch": 0,
            "manual": bool(manual or overrides.get(key)),
        }

    for ch in characters:
        if not isinstance(ch, dict):
            continue
        cid = str(ch.get("id") or "").strip()
        name = str(ch.get("name") or "").strip()
        gender = str(ch.get("gender") or "neutral")
        # id 和显示名都登记一份 —— 说话人可能用 id，也可能用名字
        _add(cid or name, gender, bool(overrides.get(cid)))
        _add(name, gender, bool(overrides.get(name)))

    narrator = overrides.get("__narrator__") or (
        NARRATOR_VOICE if NARRATOR_VOICE in avail
        else (sorted(avail)[0] if avail else ""))
    out["__narrator__"] = {
        "voice": narrator,
        "gender": "neutral",
        "rate": DEFAULT_RATE - 10,
        "pitch": 0,
        "manual": bool(overrides.get("__narrator__")),
    }
    return out


# ---------------------------------------------------------------- 合成

def _synth_line(text: str, dest: Path, voice: str, rate: int = DEFAULT_RATE,
                pitch: int = 0) -> bool:
    """合成一句配音。成功返回 True。"""
    exe = _say_bin()
    if not Path(exe).exists() or not text.strip():
        return False
    dest.parent.mkdir(parents=True, exist_ok=True)
    cmd = [exe, "-v", voice or NARRATOR_VOICE, "-r", str(int(rate)),
           "-o", str(dest)]
    if pitch:
        cmd += ["--pitch", str(int(pitch))]
    cmd.append(text)
    try:
        p = subprocess.run(cmd, capture_output=True, text=True, timeout=120)
    except Exception:       # noqa: BLE001
        return False
    if p.returncode != 0 or not dest.exists() or dest.stat().st_size == 0:
        return False
    return True


def _dur(path: Path) -> float:
    try:
        return media.duration(path)
    except Exception:       # noqa: BLE001
        return 0.0


def synthesize(project_dir: Path, shots: list[dict[str, Any]],
               voice_map: dict[str, Any] | None = None,
               characters: list[dict[str, Any]] | None = None,
               cue_timeline: list[dict[str, Any]] | None = None,
               ) -> VoiceResult:
    """给整集生成配音与音轨。

    ``shots``：分镜列表，每镜 {"id":..., "dialogue":[{"character":..,"line":..}]}
    ``cue_timeline``：字幕时间轴 [{"start":float,"end":float,"text":..,"shot_id":..}]

    没有 ``say`` 时返回 ok=False（流水线会退化成静音轨继续跑）。
    """
    out_dir = project_dir / "06_audio"
    lines_dir = out_dir / "lines"
    out_dir.mkdir(parents=True, exist_ok=True)
    lines_dir.mkdir(parents=True, exist_ok=True)

    if not Path(_say_bin()).exists():
        return VoiceResult(ok=False, error="本机没有 say 命令，无法配音")

    if not voice_map:
        voice_map = build_voice_map(characters or [])

    # 逐句合成
    made: list[LineAudio] = []
    idx = 0
    for shot in shots:
        sid = str(shot.get("id") or f"S{idx:02d}")
        for i, d in enumerate(shot.get("dialogue") or []):
            text = str((d or {}).get("line") or "").strip()
            if not text:
                continue
            who = str((d or {}).get("speaker")
                      or (d or {}).get("character") or "").strip() or "__narrator__"
            conf = voice_map.get(who) or voice_map.get("__narrator__") or {}
            dest = lines_dir / f"{sid}-{i:02d}.aiff"
            if not _synth_line(text, dest, str(conf.get("voice") or ""),
                               int(conf.get("rate") or DEFAULT_RATE),
                               int(conf.get("pitch") or 0)):
                continue
            # ★ 有些系统音色走 CLI 只产出 4.6KB 的空文件 —— 必须验大小，
            #   否则会混进一条「有文件但没声音」的假配音。
            if dest.stat().st_size < 8000:
                dest.unlink(missing_ok=True)
                continue
            made.append(LineAudio(
                shot_id=sid, index=i, text=text, character=who,
                path=str(dest), start=0.0, duration=_dur(dest),
            ))
            idx += 1

    if not made:
        return VoiceResult(ok=False, voice_map=voice_map,
                           error="没有可合成的台词")

    # 按字幕时间轴对位；没有时间轴就按顺序首尾相接
    if cue_timeline:
        by_text: dict[str, float] = {}
        for c in cue_timeline:
            t = str(c.get("text") or "").strip()
            if t and t not in by_text:
                by_text[t] = float(c.get("start") or 0.0)
        cursor = 0.0
        for ln in made:
            start = by_text.get(ln.text)
            if start is None:
                start = cursor
            ln.start = start
            cursor = start + max(0.35, ln.duration)
    else:
        cursor = 0.0
        for ln in made:
            ln.start = cursor
            cursor += max(0.35, ln.duration)

    # 拼成整条音轨（adelay + amix）
    # ★ 文件名必须是 dialog.wav —— assemble 阶段就是找这个名字来混音的
    track = out_dir / "dialog.wav"
    ok = _build_track(made, track)
    duration = _dur(track) if ok else 0.0

    manifest = {
        "voice_map": voice_map,
        "lines": [{"shot_id": ln.shot_id, "index": ln.index, "text": ln.text,
                   "character": ln.character, "path": ln.path,
                   "start": round(ln.start, 3),
                   "duration": round(ln.duration, 3)} for ln in made],
        "track": str(track) if ok else "",
        "duration": duration,
        "engine": "macos-say",
    }
    (out_dir / "manifest.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
    (out_dir / "voice_map.json").write_text(
        json.dumps(voice_map, ensure_ascii=False, indent=2), encoding="utf-8")

    return VoiceResult(
        ok=True, voice_map=voice_map,
        lines=manifest["lines"], track_path=str(track) if ok else "",
        duration=duration, engine="macos-say",
    )


def _build_track(lines: list[LineAudio], dest: Path) -> bool:
    """把逐句配音按时间轴拼成一条轨。

    用 ffmpeg 的 adelay（毫秒延迟）+ amix。
    ★ 关键：amix 默认只输出**所有输入中最长**的那条，
      所以最后必须按「最后一句的结束时间」补齐（apad + atrim），
      否则音轨会被截短（实测只出到第一句的长度）。
    """
    if not lines:
        return False
    args: list[str] = []
    n = len(lines)
    for i, ln in enumerate(lines):
        args += ["-i", ln.path]
    delays: list[str] = []
    for ln in lines:
        delays.append(f"{int(round(ln.start * 1000))}S")
    total = max(ln.start + max(0.3, ln.duration) for ln in lines)
    filters = []
    for i in range(n):
        filters.append(f"[{i}:a]adelay={delays[i]}[d{i}]")
    refs = "".join(f"[d{i}]" for i in range(n))
    filters.append(f"{refs}amix=inputs={n}:dropout_transition=0:normalize=0[mixed]")
    filters.append(
        f"[mixed]apad=whole_dur={total + 0.5},"
        f"atrim=0:{total + 0.2},asetpts=N/SR/TB[aout]")
    dest.parent.mkdir(parents=True, exist_ok=True)
    try:
        media.ffmpeg([
            *args,
            "-filter_complex", ";".join(filters),
            "-map", "[aout]",
            "-ar", "48000", "-ac", "2",
            str(dest),
        ])
    except Exception:       # noqa: BLE001
        return False
    return dest.exists() and dest.stat().st_size > 0


def mix_into(video: Path, track: Path, dest: Path,
             bgm: Path | None = None, bgm_gain: float = 0.18,
             voice_gain: float = 1.0) -> bool:
    """把音轨（可选加背景乐）混进视频。"""
    args: list[str] = ["-i", str(video)]
    if bgm and Path(bgm).exists():
        args += ["-i", str(bgm)]
    else:
        args += ["-f", "lavfi", "-t", str(max(1.0, media.duration(video))),
                 "-i", "anullsrc=r=48000:cl=stereo"]
    vidx = 0
    aidx = 1
    filt = (f"[{aidx}:a]volume={voice_gain}[v];"
            f"[{aidx + 1}:a]volume={bgm_gain}[b];"
            f"[v][b]amix=inputs=2:dropout_transition=0:normalize=0[aout]")
    args += ["-filter_complex", filt, "-map", "0:v", "-map", "[aout]",
             "-c:v", "copy", "-c:a", "aac", "-b:a", "192k",
             "-shortest", str(dest)]
    try:
        media.ffmpeg(args)
    except Exception:       # noqa: BLE001
        return False
    return dest.exists() and dest.stat().st_size > 0
