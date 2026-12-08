"""AI 漫剧引擎 · 数据契约。

`storyboard.json` 是全流程唯一真源：出图、视频、拼接三个阶段只读它。
设计借鉴 yuanjing-storyforge 的 manifest-first 思路（Apache-2.0）。
"""
from __future__ import annotations

import json
import re
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

# ---------------------------------------------------------------- 剧本

BEAT_SCHEMA = {
    "type": "object",
    "properties": {
        "id": {"type": "string"},
        "scene_id": {"type": "string"},
        "action": {"type": "string", "description": "动作叙述，客观、可拍"},
        "dialogue": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "character": {"type": "string"},
                    "line": {"type": "string"},
                    "emotion": {"type": "string"},
                },
                "required": ["character", "line"],
            },
        },
        "duration_estimate": {"type": "number"},
        "beat_type": {
            "type": "string",
            "enum": ["action", "dialogue", "reaction", "reveal", "transition"],
        },
    },
    "required": ["id", "action", "duration_estimate"],
}

SCRIPT_SCHEMA = {
    "type": "object",
    "properties": {
        "title": {"type": "string"},
        "logline": {"type": "string", "description": "一句话故事"},
        "genre": {"type": "string"},
        "tone": {"type": "string"},
        "characters": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "id": {"type": "string"},
                    "name": {"type": "string"},
                    "role": {"type": "string"},
                    "age": {"type": "string"},
                    "appearance": {"type": "string", "description": "外貌写实描述"},
                    "personality": {"type": "string"},
                    "voice_tone": {"type": "string", "description": "音色提示词"},
                    "continuity_lock": {
                        "type": "string",
                        "description": "一条能原样贴进提示词的固定短语",
                    },
                },
                "required": ["id", "name", "appearance"],
            },
        },
        "scenes": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "id": {"type": "string"},
                    "location": {"type": "string"},
                    "time_of_day": {"type": "string"},
                    "lighting": {"type": "string"},
                    "mood": {"type": "string"},
                    "scene_lock": {"type": "string"},
                },
                "required": ["id", "location"],
            },
        },
        "props": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "id": {"type": "string"},
                    "name": {"type": "string"},
                    "description": {"type": "string"},
                    "prop_lock": {"type": "string"},
                },
                "required": ["id", "name"],
            },
        },
        "beats": {"type": "array", "items": BEAT_SCHEMA},
    },
    "required": ["title", "characters", "scenes", "beats"],
}


# ---------------------------------------------------------------- 分镜

SHOT_SCHEMA = {
    "type": "object",
    "properties": {
        "id": {"type": "string", "description": "如 S01"},
        "duration_seconds": {"type": "number", "description": "2~7.5，落地到 4n+1 帧"},
        "shot_size": {
            "type": "string",
            "enum": ["远景", "全景", "中景", "近景", "特写", "大特写"],
        },
        "camera_angle": {
            "type": "string",
            "enum": ["平视", "俯视", "仰视", "过肩", "主观", "俯拍顶视"],
        },
        "camera_move": {
            "type": "string",
            "enum": ["固定", "推", "拉", "摇", "移", "跟", "升降", "手持跟随"],
        },
        "action": {"type": "string", "description": "这一镜里发生什么"},
        "dialogue": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "character": {"type": "string"},
                    "line": {"type": "string"},
                },
                "required": ["character", "line"],
            },
        },
        "characters": {"type": "array", "items": {"type": "string"}},
        "scene_id": {"type": "string"},
        "costume_lock": {"type": "string", "description": "本镜的服装固定短语"},
        "props": {"type": "array", "items": {"type": "string"}},
        "image_prompt": {
            "type": "string",
            "description": "出图提示词：只描述画面本身，英文",
        },
        "video_prompt": {
            "type": "string",
            "description": "视频提示词：只写运动，不重述画面，英文",
        },
        "negative_prompt": {"type": "string"},
        "continuity_from": {
            "type": "string",
            "description": "上一镜 id，首镜为空字符串",
        },
        "is_key_moment": {"type": "boolean", "description": "关键剧情，用双端帧锁"},
        "continuity_mode": {
            "type": "string",
            "enum": ["cut", "chain"],
            "description": (
                "cut=剪辑点，用本镜自己的关键帧（默认，绝大多数镜头）；"
                "chain=连续镜，接上一镜尾帧，保证无缝。"
                "景别/机位变化时应为 cut——剪辑点是故意的。"
            ),
        },
    },
    "required": [
        "id", "duration_seconds", "shot_size", "camera_move", "action",
        "characters", "scene_id", "image_prompt", "video_prompt", "continuity_from",
    ],
}

STORYBOARD_SCHEMA = {
    "type": "object",
    "properties": {
        "project": {"type": "string"},
        "aspect": {"type": "string"},
        "total_seconds": {"type": "number"},
        "style_guide": {
            "type": "object",
            "properties": {
                "visual_style": {"type": "string"},
                "lighting": {"type": "string"},
                "color_palette": {"type": "string"},
                "lens": {"type": "string"},
                "negative": {"type": "string"},
            },
        },
        "shots": {"type": "array", "items": SHOT_SCHEMA},
    },
    "required": ["project", "aspect", "total_seconds", "shots"],
}


# ---------------------------------------------------------------- 工具

def extract_json(text: str) -> Any:
    """从 LLM 输出里稳健地抠出 JSON。

    处理 ```json 包裹、前后解释文字、尾随逗号。
    """
    if not text:
        raise ValueError("空输出")
    t = text.strip()

    # 去掉 markdown 围栏
    if "```" in t:
        parts = t.split("```")
        for p in parts:
            p = p.strip()
            if p.startswith("json"):
                p = p[4:].strip()
            if p.startswith("{") or p.startswith("["):
                t = p
                break

    # 直接尝试
    try:
        return json.loads(t)
    except json.JSONDecodeError:
        pass

    # 括号配平扫描
    for opener, closer in (("{", "}"), ("[", "]")):
        start = t.find(opener)
        if start < 0:
            continue
        depth = 0
        in_str = False
        esc = False
        for i in range(start, len(t)):
            ch = t[i]
            if in_str:
                if esc:
                    esc = False
                elif ch == "\\":
                    esc = True
                elif ch == '"':
                    in_str = False
                continue
            if ch == '"':
                in_str = True
            elif ch == opener:
                depth += 1
            elif ch == closer:
                depth -= 1
                if depth == 0:
                    frag = t[start:i + 1]
                    try:
                        return json.loads(frag)
                    except json.JSONDecodeError:
                        # 尝试去掉尾随逗号
                        cleaned = re.sub(r",\s*([}\]])", r"\1", frag)
                        try:
                            return json.loads(cleaned)
                        except json.JSONDecodeError:
                            continue
    raise ValueError(f"无法从输出中解析 JSON：{text[:200]}")


# ---------------------------------------------------------------- 读写

def write_json(path: Path, data: Any) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    return path


def read_json(path: Path) -> Any:
    return json.loads(Path(path).read_text(encoding="utf-8"))


@dataclass
class Shot:
    """分镜镜头的便捷视图。"""

    raw: dict[str, Any]

    def __getitem__(self, k: str) -> Any:
        return self.raw[k]

    def get(self, k: str, default: Any = None) -> Any:
        return self.raw.get(k, default)

    @property
    def id(self) -> str:
        return str(self.raw["id"])

    @property
    def duration(self) -> float:
        return float(self.raw.get("duration_seconds", 3.0))

    @property
    def characters(self) -> list[str]:
        return list(self.raw.get("characters") or [])

    @property
    def scene_id(self) -> str:
        return str(self.raw.get("scene_id", ""))

    @property
    def image_prompt(self) -> str:
        return str(self.raw.get("image_prompt", ""))

    @property
    def video_prompt(self) -> str:
        return str(self.raw.get("video_prompt", ""))

    @property
    def is_key_moment(self) -> bool:
        return bool(self.raw.get("is_key_moment", False))

    @property
    def continuity_from(self) -> str:
        return str(self.raw.get("continuity_from", ""))


def load_storyboard(path: Path) -> tuple[dict[str, Any], list[Shot]]:
    data = read_json(path)
    shots = [Shot(s) for s in data.get("shots", [])]
    return data, shots
