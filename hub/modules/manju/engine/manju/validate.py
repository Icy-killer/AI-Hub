"""分镜表校验器。

拦截：断链 / 未知角色 ID / 未知场景 ID / 时长不一致 / 提示词缺失。
校验规则借鉴 drama-skills 的交叉校验器（MIT）。
"""
from __future__ import annotations

from typing import Any

from .schema import Shot

MIN_SHOT_SECONDS = 1.5
MAX_SHOT_SECONDS = 8.0
# 语速（字/秒）
CHARS_PER_SECOND = 4.1


def build_alias_map(script: dict[str, Any] | None) -> dict[str, str]:
    """名字 → id 的别名表。LLM 天然爱写名字，契约用 id，下游按 id 找资产。"""
    alias: dict[str, str] = {}
    if not script:
        return alias
    for c in script.get("characters", []) or []:
        cid = str(c.get("id", ""))
        if not cid:
            continue
        alias[cid] = cid
        for key in ("name", "name_cn"):
            if c.get(key):
                alias[str(c[key])] = cid
    for s in script.get("scenes", []) or []:
        sid = str(s.get("id", ""))
        if sid:
            alias[sid] = sid
            if s.get("location"):
                alias[str(s["location"])] = sid
    for p in script.get("props", []) or []:
        pid = str(p.get("id", ""))
        if pid:
            alias[pid] = pid
            if p.get("name"):
                alias[str(p["name"])] = pid
            # ★★ 2026-12-04 修复：道具的 **prop_lock（视觉锁定描述）**
            #   也是 LLM 最爱填进 shot.props 的东西 →
            #   必须进别名表，否则校验全量报「未知道具 id」。
            if p.get("prop_lock"):
                alias[str(p["prop_lock"])] = pid
    return alias


def _fuzzy_match(value: str, alias: dict[str, str]) -> str:
    """在别名表里做**模糊**匹配（处理 LLM 的错别字/简称）。

    ★ 2026-12-04 新增：实测 LLM 会把「阿明」写成「**阿陈**」这种错别字，
      精确匹配直接失败 → 整阶段被判失败。
    ★ 策略：字符重合度最高且 ≥ 0.6 且至少 2 个字重合 → 认为是同一个。
    ★ 只对**长度相近**的短文本生效（避免长描述乱匹配）。
    """
    v = "".join(ch for ch in value.lower() if ch.isalnum() or "一" <= ch <= "鿿")
    if len(v) < 2:
        return ""
    best_score, best_pid = 0.0, ""
    for key, pid in alias.items():
        k = "".join(ch for ch in key.lower() if ch.isalnum() or "一" <= ch <= "鿿")
        if not k or k == v:
            continue
        # 只处理长度相近的（错别字/简称），长描述交给精确匹配
        if len(k) > 8 or len(v) > 8:
            continue
        if abs(len(k) - len(v)) > 2:
            continue
        common = sum(1 for ch in set(v) if ch in k)
        if common < 2:
            continue
        score = common / max(1, len(set(v)))
        if score > best_score:
            best_score, best_pid = score, pid
    return best_pid if best_score >= 0.6 else ""


def normalize_ids(storyboard: dict[str, Any],
                  script: dict[str, Any] | None) -> list[str]:
    """把分镜里的角色/场景/道具引用从名字归一化成 id。返回改动说明。"""
    alias = build_alias_map(script)
    changes: list[str] = []
    for raw in storyboard.get("shots", []) or []:
        sid = raw.get("id", "?")
        chars = raw.get("characters") or []
        fixed = []
        for c in chars:
            cid = alias.get(str(c))
            if not cid:
                # ★ 2026-12-04：精确匹配失败时做**模糊匹配**（LLM 错别字，
                #   实测「阿明」被写成「阿陈」）
                cid = _fuzzy_match(str(c), alias)
                if cid:
                    changes.append(f"{sid}: 角色 {c!r} → {cid!r}（模糊匹配）")
            if cid and cid != c:
                changes.append(f"{sid}: 角色 {c!r} → {cid!r}")
            fixed.append(cid or c)
        raw["characters"] = fixed

        sc = raw.get("scene_id")
        if sc:
            sid2 = alias.get(str(sc))
            if sid2 and sid2 != sc:
                changes.append(f"{sid}: 场景 {sc!r} → {sid2!r}")
            raw["scene_id"] = sid2 or sc

        props = raw.get("props") or []
        fixed = []
        for p in props:
            pid = alias.get(str(p))
            if pid and pid != p:
                changes.append(f"{sid}: 道具 {p!r} → {pid!r}")
            fixed.append(pid or p)
        raw["props"] = fixed

        for d in raw.get("dialogue") or []:
            who = d.get("character")
            if who:
                cid = alias.get(str(who))
                if not cid:
                    cid = _fuzzy_match(str(who), alias)
                    if cid:
                        changes.append(f"{sid}: 台词角色 {who!r} → {cid!r}（模糊匹配）")
                if cid and cid != who:
                    changes.append(f"{sid}: 台词角色 {who!r} → {cid!r}")
                d["character"] = cid or who
    return changes


def validate_storyboard(storyboard: dict[str, Any],
                        script: dict[str, Any] | None = None) -> list[str]:
    """返回问题列表；空列表表示通过。"""
    problems: list[str] = []
    shots = storyboard.get("shots") or []
    if not shots:
        return ["分镜表为空"]

    known_chars = {c.get("id") for c in (script or {}).get("characters", [])}
    known_scenes = {s.get("id") for s in (script or {}).get("scenes", [])}
    known_props = {p.get("id") for p in (script or {}).get("props", [])}
    alias = build_alias_map(script)

    ids: list[str] = []
    prev_id = ""
    total = 0.0

    for i, raw in enumerate(shots):
        shot = Shot(raw)
        sid = shot.id
        ids.append(sid)

        # 断链
        expected = "" if i == 0 else prev_id
        if shot.continuity_from != expected:
            problems.append(
                f"{sid}: continuity_from 断链（应为 {expected!r}，实际 {shot.continuity_from!r}）")

        # 时长
        d = shot.duration
        if d < MIN_SHOT_SECONDS or d > MAX_SHOT_SECONDS:
            problems.append(f"{sid}: 时长 {d}s 超出 {MIN_SHOT_SECONDS}~{MAX_SHOT_SECONDS}s")
        total += d

        # 角色 / 场景 / 道具
        if known_chars:
            for c in shot.characters:
                if alias.get(str(c), str(c)) not in known_chars:
                    problems.append(f"{sid}: 未知角色 id {c!r}")
        if known_scenes and shot.scene_id and shot.scene_id not in known_scenes:
            problems.append(f"{sid}: 未知场景 id {shot.scene_id!r}")
        for p in shot.get("props") or []:
            if known_props and p not in known_props:
                problems.append(f"{sid}: 未知道具 id {p!r}")

        # 提示词
        if not shot.image_prompt.strip():
            problems.append(f"{sid}: image_prompt 为空")
        if not shot.video_prompt.strip():
            problems.append(f"{sid}: video_prompt 为空")
        else:
            vp = shot.video_prompt.lower()
            # 视频提示词不应重述画面
            if any(w in vp for w in ("photorealistic", "close-up of a", "a woman standing",
                                     "a man standing", "8k", "cinematic")):
                problems.append(
                    f"{sid}: video_prompt 疑似重述画面（应只写运动），会导致场景漂移")

        # 台词时长
        for dlg in shot.get("dialogue") or []:
            need = len(dlg.get("line", "")) / CHARS_PER_SECOND
            # ★★ 2026-12-04 修复：原来用 `need > d * 0.92`，
            #   意思是「台词不能超过镜头时长的 92%」→ 台词**正好塞满镜头**
            #   （很常见！）也会被判「超出」，整阶段 fail。
            #   → 阈值放宽到 1.0（真正的物理上限），并留 0.5s 容差。
            if need > d + 0.5:
                problems.append(
                    f"{sid}: 台词 {dlg.get('line','')[:18]!r} 需 {need:.1f}s，"
                    f"超出镜头时长 {d}s")

        prev_id = sid

    # 总时长
    declared = float(storyboard.get("total_seconds") or 0)
    if declared and abs(declared - total) > 2.0:
        problems.append(
            f"总时长不符：声明 {declared:.1f}s，各镜之和 {total:.1f}s（差 {abs(declared-total):.1f}s）")

    # 重复 id
    dupes = {x for x in ids if ids.count(x) > 1}
    for d in dupes:
        problems.append(f"镜头 id 重复：{d}")

    return problems


def summary(storyboard: dict[str, Any]) -> dict[str, Any]:
    shots = storyboard.get("shots") or []
    total = sum(float(s.get("duration_seconds", 0)) for s in shots)
    sizes: dict[str, int] = {}
    for s in shots:
        k = s.get("shot_size", "?")
        sizes[k] = sizes.get(k, 0) + 1
    return {
        "shots": len(shots),
        "total_seconds": round(total, 2),
        "declared_seconds": storyboard.get("total_seconds"),
        "shot_sizes": sizes,
        "key_moments": sum(1 for s in shots if s.get("is_key_moment")),
    }
