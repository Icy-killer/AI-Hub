#!/usr/bin/env python3
"""AI-Hub 长周期开发守护 · Token 用量监控。

================================ 干什么 ================================
盯 MiniMax 的额度窗口（5 小时 + 7 天），把「还剩多少、什么时候重置」
写进一个状态文件，供 `dev_orchestrator.py` 决定：
  - 还能不能继续烧 token（够 → 继续跑）
  - 不够的话该等多久（等 → 算出 remaining 秒数，别死等）

================================ 额度接口（官方，只读）========================
    GET https://api.minimax.cn/backend/account/token_plan/remains_percent
    Authorization: Bearer <订阅 Key>

★ ★ ★ 这是**只读**接口，不消耗任何 token，放心轮询。★ ★ ★
（官方文档：https://platform.minimax.cn/docs/m-plan/usage-rules）

返回里 `model_remains` 是一个数组，**每种模型一个独立窗口**：
    model_name                     "general" = 文本模型 / "video" = 视频模型
    current_interval_used_percent  "18%"  ← 5 小时窗口已用（**字符串**！）
    current_interval_total_percent "100%" ← 5 小时窗口总量（100% 或 150%）
    current_interval_status        1=正常 2=已耗尽 3=无限量
    end_time                       5 小时窗口重置时间（Unix 毫秒）
    remains_time                   距 5 小时窗口重置还有多少毫秒
    current_weekly_used_percent    "18%"  ← 7 天窗口已用
    current_weekly_status          1=正常 2=已耗尽 3=无限量
    weekly_end_time                7 天窗口重置时间（Unix 毫秒）
    weekly_remains_time            距 7 天窗口重置还有多少毫秒

★★ ★ ★ 坑：百分比是**字符串** `"18%"`，要 int(x.rstrip('%')) ★★ ★ ★

================================ 状态文件 ================================
默认 `~/.dsh/state/aihub-dev-guard.json`，字段：
    checked_at      查询时刻（ISO8601）
    ok              查询是否成功（网络挂了会是 false，不会崩）
    waiting         是否处于「需要等待」状态
    thresholds      本次用的阈值
    models          每个 model_name 一份窗口快照
    wait_seconds    建议等待多少秒（0 = 不用等）

================================ 用法 ================================
    # 查一次，打印结果
    ~/AI-Hub/.venv/bin/python hub/scripts/token_watch.py

    # 只打印一行机器可读结论（给别的脚本调用）
    ~/AI-Hub/.venv/bin/python hub/scripts/token_watch.py --quiet

    # 只看某个额度池（general / video）
    ~/AI-Hub/.venv/bin/python hub/scripts/token_watch.py --model general

    # 阈值自定义（5 小时窗口 80% 暂停 / 7 天窗口 90% 暂停）
    ~/AI-Hub/.venv/bin/python hub/scripts/token_watch.py --interval-threshold 80 --weekly-threshold 90

    # 进入「等到额度恢复」模式（★ 不占前台：launchd 跑，每 10 分钟查一次）
    ~/AI-Hub/.venv/bin/python hub/scripts/token_watch.py --watch --interval 600

★ ★ ★ --watch 的等待是**可中断**的：Ctrl-C 或收到 TERM 都会立刻退出并
★ ★ ★ 写好状态文件，不会留下半截状态。★ ★ ★
"""
from __future__ import annotations

import argparse
import json
import os
import signal
import sys
import time
import urllib.error
import urllib.request
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

# ---------------------------------------------------------------- 常量

#: ★ 官方文档给的用量查询接口（**只读**，不消耗 token）
API_URL = "https://api.minimax.cn/backend/account/token_plan/remains_percent"

#: 海外版 / 更详细的变体（国内 key 一般用不到，留着备用）
API_URL_ALT = "https://api.minimaxi.com/v1/token_plan/remains"

#: 默认状态文件
DEFAULT_STATE = Path.home() / ".dsh" / "state" / "aihub-dev-guard.json"

#: 默认阈值（百分比）
DEFAULT_INTERVAL_THRESHOLD = 80   # 5 小时窗口已用 ≥ 80% → 暂停
DEFAULT_WEEKLY_THRESHOLD = 90     # 7 天窗口已用 ≥ 90% → 暂停

#: ★ key 的查找顺序（谁先命中用谁）
KEY_FILES = [
    Path.home() / "Library" / "Application Support" / "AI-Hub" / "keys" / "MINIMAX_CN_API_KEY",
    Path.home() / "Library" / "Application Support" / "AI-Hub" / "keys" / "MINIMAX_API_KEY",
    Path.home() / ".dsh" / "dsh-config-manager" / "vault" / ".credentials.yaml",
]

#: 窗口状态位（官方文档：current_interval_status / current_weekly_status）
STATUS_ACTIVE = 1       # 正常
STATUS_EXHAUSTED = 2    # 已耗尽
STATUS_UNLIMITED = 3    # 无限量（不限制，忽略）

#: 网络超时（秒）—— 只读接口，但网络可能很慢
HTTP_TIMEOUT = 20

_stop = False


def _on_signal(signum, _frame):  # noqa: ANN001
    """Ctrl-C / TERM → 优雅退出，不留半截状态。"""
    global _stop
    _stop = True


# ---------------------------------------------------------------- 工具


def _now_iso() -> str:
    return datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds")


def _read_key_file(p: Path) -> str:
    """从一个文件里抠出 key。

    · 纯 key 文件：整个文件就是 key
    · yaml 凭据文件：在 `refs` / `records` 里找 MINIMAX_CN_API_KEY
    """
    try:
        raw = p.read_text(encoding="utf-8", errors="ignore")
    except OSError:
        return ""
    if not raw.strip():
        return ""
    # 纯 key 文件：一行、无冒号
    if ":" not in raw and "\n" not in raw.strip():
        return raw.strip()

    # yaml：优先用 yaml 解析，解析不了就退化成文本扫描
    try:
        import yaml  # type: ignore

        data = yaml.safe_load(raw) or {}
        found = _find_key_in_obj(data)
        if found:
            return found
    except Exception:  # noqa: BLE001
        pass
    return _scan_key_in_text(raw)


def _find_key_in_obj(obj: Any) -> str:
    """在嵌套 dict 里找 MINIMAX_CN_API_KEY / MINIMAX_API_KEY。"""
    if isinstance(obj, dict):
        for k, v in obj.items():
            if str(k) in ("MINIMAX_CN_API_KEY", "MINIMAX_API_KEY") and isinstance(v, str) and v.strip():
                return v.strip()
            found = _find_key_in_obj(v)
            if found:
                return found
    elif isinstance(obj, list):
        for item in obj:
            found = _find_key_in_obj(item)
            if found:
                return found
    return ""


def _scan_key_in_text(raw: str) -> str:
    """文本兜底扫描：找 `MINIMAX_CN_API_KEY: <值>` 这种行。"""
    for line in raw.splitlines():
        for name in ("MINIMAX_CN_API_KEY", "MINIMAX_API_KEY"):
            if name in line:
                _, _, val = line.partition(":")
                val = val.strip().strip("'\"")
                if len(val) > 20:
                    return val
    return ""


def load_api_key(explicit: str = "") -> str:
    """按顺序找 MiniMax key：显式参数 → 环境变量 → 已知文件。"""
    if explicit:
        return explicit.strip()
    for env in ("MINIMAX_CN_API_KEY", "MINIMAX_API_KEY"):
        v = os.environ.get(env, "").strip()
        if v:
            return v
    for p in KEY_FILES:
        if p.exists():
            k = _read_key_file(p)
            if k:
                return k
    return ""


def pct(value: Any) -> int:
    """★ 把 `"18%"` 解析成 18。

    ★ ★ ★ 官方返回的是**字符串**带百分号，直接 int() 会抛异常。★ ★ ★
    ★ ★ ★ 还要容忍 None / "-1" / 空串 —— 一律当 0（-1 表示该档位不计数）。★ ★ ★
    """
    if value is None:
        return 0
    if isinstance(value, (int, float)):
        return int(value)
    s = str(value).strip().rstrip("%")
    if not s:
        return 0
    try:
        n = int(float(s))
    except ValueError:
        return 0
    return max(0, n)


def _ms_to_sec(ms: Any) -> int:
    try:
        return max(0, int(ms) // 1000)
    except (TypeError, ValueError):
        return 0


# ---------------------------------------------------------------- 查询


def fetch_usage(api_key: str, url: str = API_URL, timeout: int = HTTP_TIMEOUT) -> dict[str, Any]:
    """查额度。**只读**。

    返回 `{"ok": bool, "models": [...], "error": str|None}`。
    ★ 网络失败 / key 无效 / 返回格式变了 —— **都不抛异常**，只是 ok=False。
    """
    if not api_key:
        return {"ok": False, "models": [], "error": "找不到 MiniMax API Key"}

    req = urllib.request.Request(
        url,
        headers={
            "Authorization": f"Bearer {api_key}",
            "Content-Type": "application/json",
            "User-Agent": "aihub-token-watch/1.0",
        },
        method="GET",
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            body = resp.read().decode("utf-8", errors="replace")
    except urllib.error.HTTPError as e:
        return {"ok": False, "models": [], "error": f"HTTP {e.code}"}
    except urllib.error.URLError as e:
        return {"ok": False, "models": [], "error": f"网络错误: {e.reason}"}
    except Exception as e:  # noqa: BLE001
        return {"ok": False, "models": [], "error": f"{type(e).__name__}: {e}"}

    try:
        data = json.loads(body)
    except json.JSONDecodeError as e:
        return {"ok": False, "models": [], "error": f"返回不是 JSON: {e}"}

    base = data.get("base_resp") or {}
    code = base.get("status_code")
    if code not in (0, None):
        return {"ok": False, "models": [],
                "error": f"接口报错 status_code={code} {base.get('status_msg', '')}"}

    raw_models = data.get("model_remains") or []
    models: list[dict[str, Any]] = []
    for m in raw_models:
        if not isinstance(m, dict):
            continue
        interval_used = pct(m.get("current_interval_used_percent"))
        weekly_used = pct(m.get("current_weekly_used_percent"))
        interval_status = m.get("current_interval_status")
        weekly_status = m.get("current_weekly_status")
        models.append({
            "model_name": m.get("model_name", "?"),
            "interval_used_percent": interval_used,
            "interval_total_percent": pct(m.get("current_interval_total_percent")),
            "interval_status": interval_status,
            "interval_end_time": m.get("end_time"),
            "interval_reset_in_seconds": _ms_to_sec(m.get("remains_time")),
            "weekly_used_percent": weekly_used,
            "weekly_total_percent": pct(m.get("current_weekly_total_percent")),
            "weekly_status": weekly_status,
            "weekly_end_time": m.get("weekly_end_time"),
            "weekly_reset_in_seconds": _ms_to_sec(m.get("weekly_remains_time")),
        })
    return {"ok": True, "models": models, "error": None}


def evaluate(
    models: list[dict[str, Any]],
    interval_threshold: int = DEFAULT_INTERVAL_THRESHOLD,
    weekly_threshold: int = DEFAULT_WEEKLY_THRESHOLD,
    only_model: str = "",
) -> dict[str, Any]:
    """判定「能不能继续跑」。

    返回：
        waiting      bool  —— 是否需要等待
        reason       str   —— 为什么
        wait_seconds int   —— 建议等多少秒（0 = 不用等）
        worst        dict  —— 最紧张的那个窗口
    """
    pool = [m for m in models if not only_model or m.get("model_name") == only_model]
    if not pool:
        return {"waiting": False, "reason": "没有可判定的额度池",
                "wait_seconds": 0, "worst": None}

    worst: dict[str, Any] | None = None
    waiting = False
    reason = "额度充足"
    wait_seconds = 0

    for m in pool:
        # --- 5 小时窗口 ---
        # status=2 表示已耗尽；status=3 表示不限量（忽略）
        if m.get("interval_status") == STATUS_EXHAUSTED:
            need = True
            why = f"{m['model_name']} 5 小时窗口已耗尽"
            wait = int(m.get("interval_reset_in_seconds") or 0)
        elif m.get("interval_status") == STATUS_UNLIMITED:
            need = False
            why = ""
            wait = 0
        else:
            need = m["interval_used_percent"] >= interval_threshold
            why = (f"{m['model_name']} 5 小时窗口已用 "
                   f"{m['interval_used_percent']}% ≥ {interval_threshold}%")
            wait = int(m.get("interval_reset_in_seconds") or 0)

        # --- 7 天窗口 ---
        if m.get("weekly_status") == STATUS_EXHAUSTED:
            wneed = True
            wwhy = f"{m['model_name']} 7 天窗口已耗尽"
            wwait = int(m.get("weekly_reset_in_seconds") or 0)
        elif m.get("weekly_status") == STATUS_UNLIMITED:
            wneed = False
            wwhy = ""
            wwait = 0
        else:
            wneed = m["weekly_used_percent"] >= weekly_threshold
            wwhy = (f"{m['model_name']} 7 天窗口已用 "
                    f"{m['weekly_used_percent']}% ≥ {weekly_threshold}%")
            wwait = int(m.get("weekly_reset_in_seconds") or 0)

        # 5 小时窗口更紧急（它先重置），优先按它算等待时长
        if wneed:
            need = True
            if not why or wwait > wait:
                why = wwhy or why
                wait = wwait

        if need:
            waiting = True
            reason = why
            wait_seconds = max(wait_seconds, wait)
            score = max(m["interval_used_percent"], m["weekly_used_percent"])
        else:
            score = max(m["interval_used_percent"], m["weekly_used_percent"])

        if worst is None or score > worst.get("_score", -1):
            worst = dict(m)
            worst["_score"] = score

    return {"waiting": waiting, "reason": reason, "wait_seconds": wait_seconds, "worst": worst}


# ---------------------------------------------------------------- 状态文件


def write_state(path: Path, payload: dict[str, Any]) -> None:
    """写状态文件（原子写，避免读到半截 JSON）。"""
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(path.suffix + ".tmp")
        tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
        tmp.replace(path)
    except OSError as e:
        print(f"[token_watch] 状态文件写失败: {e}", file=sys.stderr)


def read_state(path: Path) -> dict[str, Any]:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}


# ---------------------------------------------------------------- 输出


def fmt_hms(seconds: int) -> str:
    seconds = max(0, int(seconds))
    d, rem = divmod(seconds, 86400)
    h, rem = divmod(rem, 3600)
    m, s = divmod(rem, 60)
    if d:
        return f"{d}天{h}小时{m}分"
    if h:
        return f"{h}小时{m}分"
    if m:
        return f"{m}分{s}秒"
    return f"{s}秒"


def human_report(payload: dict[str, Any]) -> str:
    lines = []
    lines.append("=" * 62)
    lines.append("AI-Hub 开发守护 · MiniMax 额度快照")
    lines.append(f"查询时间: {payload.get('checked_at')}")
    if not payload.get("ok"):
        lines.append(f"★ 查询失败: {payload.get('error')}")
        lines.append("  （网络/接口问题 —— 不代表额度用完，守护会继续等）")
        lines.append("=" * 62)
        return "\n".join(lines)

    models = payload.get("models") or []
    if not models:
        lines.append("★ 接口返回里没有 model_remains（套餐可能不含额度池）")
    for m in models:
        lines.append("-" * 62)
        lines.append(f"额度池: {m.get('model_name')}")
        iu, iw = m.get("interval_used_percent", 0), m.get("weekly_used_percent", 0)
        ist, wst = m.get("interval_status"), m.get("weekly_status")
        flag = {1: "正常", 2: "已耗尽", 3: "不限量"}.get(ist, f"未知({ist})")
        lines.append(
            f"  5 小时窗口: 已用 {iu}% / 共 {m.get('interval_total_percent')}%  [{flag}]"
        )
        lines.append(
            f"      距重置: {fmt_hms(m.get('interval_reset_in_seconds', 0))}"
        )
        wflag = {1: "正常", 2: "已耗尽", 3: "不限量"}.get(wst, f"未知({wst})")
        lines.append(
            f"  7 天窗口:  已用 {iw}% / 共 {m.get('weekly_total_percent')}%  [{wflag}]"
        )
        lines.append(
            f"      距重置: {fmt_hms(m.get('weekly_reset_in_seconds', 0))}"
        )

    thr = payload.get("thresholds") or {}
    lines.append("-" * 62)
    lines.append(
        f"阈值: 5 小时 ≥ {thr.get('interval_threshold')}% 暂停 / "
        f"7 天 ≥ {thr.get('weekly_threshold')}% 暂停"
    )
    if payload.get("waiting"):
        lines.append(f"★ 结论: 需要等待 —— {payload.get('reason')}")
        lines.append(f"  建议等待: {fmt_hms(payload.get('wait_seconds', 0))}"
                     f"（{payload.get('wait_seconds', 0)} 秒）")
    else:
        lines.append("★ 结论: 额度充足 —— 可以继续跑")
    lines.append("=" * 62)
    return "\n".join(lines)


# ---------------------------------------------------------------- 主流程


def do_check(args: argparse.Namespace) -> dict[str, Any]:
    key = load_api_key(args.api_key)
    res = fetch_usage(key, url=args.api_url)
    verdict = (
        evaluate(res["models"], args.interval_threshold, args.weekly_threshold, args.model)
        if res["ok"]
        else {"waiting": False, "reason": res.get("error") or "查询失败",
              "wait_seconds": 0, "worst": None}
    )
    payload = {
        "checked_at": _now_iso(),
        "ok": res["ok"],
        "error": res.get("error"),
        "waiting": bool(verdict.get("waiting")),
        "reason": verdict.get("reason"),
        "wait_seconds": int(verdict.get("wait_seconds") or 0),
        "thresholds": {
            "interval_threshold": args.interval_threshold,
            "weekly_threshold": args.weekly_threshold,
        },
        "models": res.get("models") or [],
    }
    return payload


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(
        description="AI-Hub 开发守护 · MiniMax token 用量监控（只读）")
    ap.add_argument("--state", type=Path, default=DEFAULT_STATE,
                    help=f"状态文件路径（默认 {DEFAULT_STATE}）")
    ap.add_argument("--api-key", default="", help="显式指定 API Key（默认自动找）")
    ap.add_argument("--api-url", default=API_URL, help="额度查询接口（默认官方地址）")
    ap.add_argument("--interval-threshold", type=int, default=DEFAULT_INTERVAL_THRESHOLD,
                    help=f"5 小时窗口暂停阈值 %%（默认 {DEFAULT_INTERVAL_THRESHOLD}）")
    ap.add_argument("--weekly-threshold", type=int, default=DEFAULT_WEEKLY_THRESHOLD,
                    help=f"7 天窗口暂停阈值 %%（默认 {DEFAULT_WEEKLY_THRESHOLD}）")
    ap.add_argument("--model", default="", help="只看某个额度池（general / video）")
    ap.add_argument("--quiet", action="store_true", help="只输出一行机器可读结论")
    ap.add_argument("--watch", action="store_true",
                    help="循环检查（★ 建议交给 launchd，别占前台）")
    ap.add_argument("--interval", type=int, default=600,
                    help="--watch 的轮询间隔秒数（默认 600）")
    ap.add_argument("--until-reset", action="store_true",
                    help="等到额度恢复为止（配合 --watch）")
    args = ap.parse_args(argv)

    signal.signal(signal.SIGINT, _on_signal)
    signal.signal(signal.SIGTERM, _on_signal)

    if not args.watch:
        payload = do_check(args)
        write_state(args.state, payload)
        if args.quiet:
            print(json.dumps({
                "ok": payload["ok"],
                "waiting": payload["waiting"],
                "wait_seconds": payload["wait_seconds"],
                "reason": payload.get("reason"),
                "error": payload.get("error"),
            }, ensure_ascii=False))
        else:
            print(human_report(payload))
        # 查询失败也返回 0 —— 网络问题不该让守护进程崩掉
        return 0

    # ---------------- --watch 循环 ----------------
    print(f"[token_watch] 开始轮询，间隔 {args.interval}s，状态文件 {args.state}")
    while not _stop:
        payload = do_check(args)
        write_state(args.state, payload)
        stamp = payload["checked_at"]
        if payload["ok"]:
            if payload["waiting"]:
                print(f"[{stamp}] 需要等待：{payload['reason']} "
                      f"（建议等 {fmt_hms(payload['wait_seconds'])}）")
            else:
                print(f"[{stamp}] 额度充足，可以继续跑")
        else:
            print(f"[{stamp}] 查询失败：{payload['error']}（不影响运行，等下轮再试）")

        if args.until_reset and payload["ok"] and not payload["waiting"]:
            print("[token_watch] 额度已恢复，退出等待")
            break

        # 分片睡眠，保证 Ctrl-C 能立刻响应
        slept = 0
        while slept < args.interval and not _stop:
            time.sleep(min(5, args.interval - slept))
            slept += 5

    print("[token_watch] 已退出")
    return 0


if __name__ == "__main__":
    sys.exit(main())
