#!/usr/bin/env python3
"""AI-Hub 长周期开发守护 · 任务编排器（断点续跑）。

================================ 为什么存在 ================================
上一轮多 Agent 并发把 token 快速烧光，长任务中途停下**没法恢复**。
这个脚本解决三件事：

  1. **每个子任务一个独立状态机**，状态**落盘**
     pending → running → done / failed / blocked
     ★ ★ ★ 进程被杀、token 用尽、机器重启 —— 重新运行**从断点继续**，
     ★ ★ ★ 已 done 的任务**不会重做**。★ ★ ★

  2. **token 不够 → 优雅暂停**
     任务标记为 blocked（不是 failed），等额度恢复后自动继续。
     ★ ★ ★ 等待时长是**算出来的**（官方接口给 remaining 秒数），不是死等。★ ★ ★

  3. **简单子任务派给本地 LM**
     本机 LM Studio（OpenAI 兼容，127.0.0.1:1235）不限 token。
     ★ ★ ★ 适合「写个函数」「起个草稿」这种小活。★ ★ ★

================================ 任务清单 ================================
清单是一个 YAML/JSON 文件（默认 `~/.dsh/state/aihub-dev-tasks.yaml`）：

    tasks:
      - id: fix-login
        title: 修复扫码登录
        goal: 登录中心扫码后拿不到 cookie
        acceptance:
          - curl 登录中心返回 200
          - 截图显示 cookie 列表
        depends_on: []
        runner: local        # local | command | none
        command: "bash -lc '...'"
        prompt: "写一个 Python 函数解析 cookie 字符串"
        outputs:
          - /Users/jiahu/AI-Hub/out/fix-login/result.md
        log: /Users/jiahu/AI-Hub/out/fix-login/run.log
        max_retries: 3

字段说明：
    id           唯一标识
    title        标题（给人看）
    goal         目标（给 LM 看）
    acceptance   验收标准（清单）
    depends_on   依赖的其它任务 id（都 done 才跑）
    runner       local（派本地 LM）| command（跑 shell）| none（只记录，人工做）
    command      runner=command 时的 shell 命令
    prompt       runner=local 时给本地 LM 的提示词
    outputs      产出物路径（做完检查是否存在）
    log          日志路径
    max_retries  可重试次数（网络类失败）
    retryable    覆盖默认的可重试判定（true/false）

================================ 失败重试策略 ================================
· **可重试**：网络错误、连接被拒、超时、限流（429/503）、本地 LM 暂时不可用
· **不可重试**：代码错误、语法错误、验收不通过 ⇒ 直接 failed，不再重试

怎么区分？靠错误文本特征 + 任务里的 `retryable` 显式覆盖。
★ ★ ★ 验收不通过默认**不可重试** —— 重试不会让代码自己变对。★ ★ ★

================================ 用法 ================================
    # 看进度（不改任何东西）
    ~/AI-Hub/.venv/bin/python hub/scripts/dev_orchestrator.py status

    # 跑（可重复运行，自动跳过已完成的）
    ~/AI-Hub/.venv/bin/python hub/scripts/dev_orchestrator.py run

    # 只跑某个任务
    ~/AI-Hub/.venv/bin/python hub/scripts/dev_orchestrator.py run --task fix-login

    # 强制重跑某个任务
    ~/AI-Hub/.venv/bin/python hub/scripts/dev_orchestrator.py run --task fix-login --force

    # 暂停（写一个标记文件，run 会立刻优雅退出）
    ~/AI-Hub/.venv/bin/python hub/scripts/dev_orchestrator.py pause
    ~/AI-Hub/.venv/bin/python hub/scripts/dev_orchestrator.py resume
"""
from __future__ import annotations

import argparse
import json
import os
import shlex
import signal
import subprocess
import sys
import time
import urllib.error
import urllib.request
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

# ---------------------------------------------------------------- 常量

DEFAULT_STATE_DIR = Path.home() / ".dsh" / "state"
DEFAULT_TASKS_FILE = DEFAULT_STATE_DIR / "aihub-dev-tasks.yaml"
DEFAULT_GUARD_STATE = DEFAULT_STATE_DIR / "aihub-dev-guard.json"
DEFAULT_PROGRESS_FILE = DEFAULT_STATE_DIR / "aihub-dev-progress.json"
DEFAULT_PAUSE_FLAG = DEFAULT_STATE_DIR / "aihub-dev-pause.flag"

#: 本地 LM（LM Studio 的 OpenAI 兼容端点）
#: ★ ★ ★ 端口是 **1235**（不是 1234！1234 没监听）★★ ★ ★
LOCAL_LM_BASE = "http://127.0.0.1:1235/v1"
LOCAL_LM_MODEL = "qwen4-35b-a3b-uncensored"

#: ★ ★ ★ 本地模型要**给足 max_tokens** ★ ★ ★
#: 坑：max_tokens 太小 → token 全被 reasoning 吃掉 → 返回**空 content**
#:      （实测 max_tokens=20 时 content="" 且 reasoning_tokens=20）
#:      所以这里默认 4000，宁可多给也别拿到空回复。
LOCAL_LM_MAX_TOKENS = 4000
LOCAL_LM_TEMPERATURE = 0.1
LOCAL_LM_TIMEOUT = 300      # ★ 本地模型慢，超时给 300s+

#: 任务状态
PENDING = "pending"
RUNNING = "running"
DONE = "done"
FAILED = "failed"
BLOCKED = "blocked"       # ★ token 不够，额度恢复后自动继续
SKIPPED = "skipped"       # ★ 依赖没满足

#: 判定「可重试」的错误特征（小写匹配）
RETRYABLE_PATTERNS = [
    "connection refused", "connection reset", "connection aborted",
    "timed out", "timeout", "temporarily unavailable", "network is unreachable",
    "name or service not known", "ssl", "eof occurred",
    "429", "too many requests", "rate limit", "ratelimit",
    "503", "502", "504", "service unavailable",
    "connection refused", "broken pipe",
    "local lm", "lm studio",              # ★ 本地 LM 没起来 → 可重试
    "empty response", "empty content",     # ★ 空回复 → 可重试
]

#: 判定「不可重试」的特征（优先于上面的）
NON_RETRYABLE_PATTERNS = [
    "syntaxerror", "syntax error", "indentationerror",
    "modulenotfounderror", "importerror", "nameerror",
    "keyerror", "attributeerror", "typeerror",
    "assertionerror", "no such file or directory",
    "permission denied",
]

#: ★ 退出码兜底：这些退出码基本是「环境/网络问题」，不是代码写错。★★ ★ ★
#: ★ ★ ★ 典型场景：`curl -s` 连不上（退出码 7 = 连不上主机）★★ ★ ★
#: ★ ★ ★ —— curl 的 `-s` 会**吞掉**错误消息，stderr 是空的，★★ ★ ★
#: ★ ★ ★ 所以光看错误文本会分不出来，只能靠退出码。★★ ★ ★
RETRYABLE_EXIT_CODES = {
    7,     # curl:  couldn't connect to host
    28,    # curl:  operation timeout
    35,    # curl:  SSL connect error
    52,    # curl:  empty reply from server
    56,    # curl:  recv failure
    110,   # curl:  connection timed out
    111,   # curl:  connection refused
    124,   # timeout 命令超时
    125,   # curl:  curl 自身错误
}

_stop = False


def _on_signal(signum, _frame):  # noqa: ANN001
    global _stop
    _stop = True
    print("\n[orchestrator] 收到中断信号 —— 正在优雅停止（状态已落盘）…", flush=True)


# ---------------------------------------------------------------- 工具


def now_iso() -> str:
    return datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds")


def atomic_write_json(path: Path, payload: Any) -> None:
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(path.suffix + ".tmp")
        tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
        tmp.replace(path)
    except OSError as e:
        print(f"[orchestrator] 写文件失败 {path}: {e}", file=sys.stderr)


def load_yaml_or_json(path: Path) -> dict[str, Any]:
    """读任务清单。YAML 优先（pyyaml 在 .venv 里），否则 JSON。"""
    text = path.read_text(encoding="utf-8")
    if path.suffix.lower() in (".yaml", ".yml"):
        try:
            import yaml  # type: ignore
            return yaml.safe_load(text) or {}
        except ImportError:
            pass
    return json.loads(text)


# ---------------------------------------------------------------- 进度状态


class Progress:
    """任务状态机（落盘）。"""

    def __init__(self, path: Path):
        self.path = path
        self.data: dict[str, Any] = self._load()

    def _load(self) -> dict[str, Any]:
        try:
            d = json.loads(self.path.read_text(encoding="utf-8"))
            if isinstance(d, dict):
                d.setdefault("tasks", {})
                d.setdefault("created_at", now_iso())
                return d
        except (OSError, json.JSONDecodeError):
            pass
        return {"tasks": {}, "created_at": now_iso()}

    def save(self) -> None:
        self.data["updated_at"] = now_iso()
        atomic_write_json(self.path, self.data)

    def get(self, task_id: str) -> dict[str, Any]:
        return self.data["tasks"].setdefault(task_id, {
            "state": PENDING, "attempts": 0, "last_error": None,
            "started_at": None, "finished_at": None, "history": [],
        })

    def set_state(self, task_id: str, state: str, **extra: Any) -> None:
        rec = self.get(task_id)
        old = rec.get("state")
        rec["state"] = state
        rec.update(extra)
        if state == RUNNING:
            rec["started_at"] = now_iso()
            rec["attempts"] = int(rec.get("attempts", 0)) + 1
        elif state in (DONE, FAILED, BLOCKED, SKIPPED):
            rec["finished_at"] = now_iso()
        rec.setdefault("history", []).append(
            {"at": now_iso(), "from": old, "to": state})
        self.save()

    def is_done(self, task_id: str) -> bool:
        return self.get(task_id).get("state") == DONE

    def reset(self, task_id: str) -> None:
        rec = self.get(task_id)
        rec["state"] = PENDING
        rec["attempts"] = 0
        rec["last_error"] = None
        rec["finished_at"] = None
        self.save()


# ---------------------------------------------------------------- Token 闸门


class TokenGate:
    """读 token_watch 写的状态文件，决定「能不能继续」。

    ★ ★ ★ 自己**不**直接调 MiniMax 接口 —— 统一由 token_watch.py 负责，
    ★ ★ ★ 这样只有一个地方碰额度接口，好审计。★ ★ ★
    """

    def __init__(self, guard_state: Path, threshold: int = 80, weekly_threshold: int = 90):
        self.guard_state = guard_state
        self.threshold = threshold
        self.weekly_threshold = weekly_threshold

    def check(self) -> tuple[bool, int, str]:
        """返回 (是否可继续, 建议等待秒数, 原因)。

        ★ 状态文件不存在/读不到 ⇒ **放行**（别因为监控挂了把开发也卡死）。
        ★ 状态文件里 ok=false ⇒ **放行**（查询失败 ≠ 额度用完）。
        """
        try:
            data = json.loads(self.guard_state.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return True, 0, "没有 token 状态文件（放行）"

        if not data.get("ok"):
            return True, 0, f"上次用量查询失败：{data.get('error')}（放行）"

        models = data.get("models") or []
        if not models:
            return True, 0, "没有额度池信息（放行）"

        waiting = False
        reason = "额度充足"
        wait = 0
        for m in models:
            ist, wst = m.get("interval_status"), m.get("weekly_status")
            iu = int(m.get("interval_used_percent") or 0)
            wu = int(m.get("weekly_used_percent") or 0)

            if ist == 2:
                waiting = True
                reason = f"{m.get('model_name')} 5 小时窗口已耗尽"
                wait = max(wait, int(m.get("interval_reset_in_seconds") or 0))
            elif ist != 3 and iu >= self.threshold:
                waiting = True
                reason = (f"{m.get('model_name')} 5 小时窗口已用 {iu}% "
                          f"≥ {self.threshold}%")
                wait = max(wait, int(m.get("interval_reset_in_seconds") or 0))

            if wst == 2:
                waiting = True
                reason = f"{m.get('model_name')} 7 天窗口已耗尽"
                wait = max(wait, int(m.get("weekly_reset_in_seconds") or 0))
            elif wst != 3 and wu >= self.weekly_threshold:
                waiting = True
                reason = (f"{m.get('model_name')} 7 天窗口已用 {wu}% "
                          f"≥ {self.weekly_threshold}%")
                wait = max(wait, int(m.get("weekly_reset_in_seconds") or 0))

        return (not waiting), wait, reason


# ---------------------------------------------------------------- 本地 LM


def call_local_lm(
    prompt: str,
    base_url: str = LOCAL_LM_BASE,
    model: str = LOCAL_LM_MODEL,
    max_tokens: int = LOCAL_LM_MAX_TOKENS,
    temperature: float = LOCAL_LM_TEMPERATURE,
    timeout: int = LOCAL_LM_TIMEOUT,
    system: str = "",
) -> tuple[bool, str]:
    """调本地 LM。返回 (成功?, 内容)。

    ★ ★ ★ 关键：检查回复**非空** ★ ★ ★
    ★ ★ ★ 小 max_tokens 会让 reasoning 吃光预算、content 变空 —— 空回复**不算成功**。
    """
    msgs = []
    if system:
        msgs.append({"role": "system", "content": system})
    msgs.append({"role": "user", "content": prompt})

    body = json.dumps({
        "model": model,
        "messages": msgs,
        "max_tokens": max_tokens,
        "temperature": temperature,
    }).encode("utf-8")

    req = urllib.request.Request(
        f"{base_url.rstrip('/')}/chat/completions",
        data=body,
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw = resp.read().decode("utf-8", errors="replace")
    except urllib.error.HTTPError as e:
        return False, f"Local LM HTTP {e.code}"
    except urllib.error.URLError as e:
        return False, f"Local LM 网络错误: {e.reason}"
    except Exception as e:  # noqa: BLE001
        return False, f"Local LM {type(e).__name__}: {e}"

    try:
        data = json.loads(raw)
    except json.JSONDecodeError as e:
        return False, f"Local LM 返回不是 JSON: {e}"

    choices = data.get("choices") or []
    if not choices:
        return False, "Local LM 返回里没有 choices"
    msg = choices[0].get("message") or {}
    content = (msg.get("content") or "").strip()
    reasoning = (msg.get("reasoning_content") or "").strip()

    if not content:
        # ★ ★ ★ 空 content —— 典型的 max_tokens 太小被 reasoning 吃光 ★ ★ ★
        detail = f"（reasoning 有 {len(reasoning)} 字）" if reasoning else ""
        return False, f"Local LM 返回空内容 {detail}—— 调大 max_tokens 试试"

    usage = data.get("usage") or {}
    footer = (f"\n\n[usage] tokens={usage.get('total_tokens')} "
              f"reasoning={usage.get('completion_tokens_details', {}).get('reasoning_tokens')}")
    return True, content + footer


def check_local_lm(base_url: str = LOCAL_LM_BASE,
                   model: str = LOCAL_LM_MODEL) -> tuple[bool, str]:
    """探一下本地 LM 在不在、模型在不在。"""
    try:
        with urllib.request.urlopen(f"{base_url.rstrip('/')}/models", timeout=8) as resp:
            data = json.loads(resp.read().decode("utf-8", errors="replace"))
    except Exception as e:  # noqa: BLE001
        return False, f"连不上 {base_url}: {type(e).__name__}"
    ids = [m.get("id") for m in (data.get("data") or [])]
    if model in ids:
        return True, f"本地 LM 可用，模型 {model} 已加载"
    if ids:
        return False, f"本地 LM 在，但没加载 {model}；现有：{', '.join(str(i) for i in ids)}"
    return False, "本地 LM 在，但 /v1/models 是空的"


# ---------------------------------------------------------------- 任务执行


def is_retryable(err: str, exit_code: int | None = None) -> bool:
    """判「可重试」还是「不可重试」。

    判定顺序：
      1. **不可重试特征**优先（代码错重试也不会变对）
      2. **可重试特征**（网络/限流/本地 LM 不可用）
      3. 退出码兜底（见 RETRYABLE_EXIT_CODES）
      4. 都不匹配 ⇒ 不可重试（保守：宁可让人来看一眼）
    """
    low = err.lower()
    for pat in NON_RETRYABLE_PATTERNS:
        if pat in low:
            return False
    for pat in RETRYABLE_PATTERNS:
        if pat in low:
            return True
    if exit_code is not None and exit_code in RETRYABLE_EXIT_CODES:
        return True
    return False


def verify_outputs(task: dict[str, Any]) -> list[str]:
    """检查产出物是否存在。返回缺失清单（空 = 全有）。"""
    missing = []
    for out in task.get("outputs") or []:
        if not Path(out).exists():
            missing.append(out)
    return missing


def run_task(task: dict[str, Any], prog: Progress, gate: TokenGate,
             local_lm_ok: tuple[bool, str]) -> str:
    """跑一个任务。返回最终状态。"""
    tid = task["id"]
    title = task.get("title", tid)
    runner = (task.get("runner") or "none").lower()
    log_path = Path(task["log"]) if task.get("log") else None
    max_retries = int(task.get("max_retries", 2))

    print(f"\n▶ [{tid}] {title}", flush=True)
    print(f"  runner={runner}", flush=True)

    # ★ ① token 闸门 —— 不够就 blocked（不是 failed）
    ok, wait, reason = gate.check()
    if not ok:
        prog.set_state(tid, BLOCKED, last_error=reason, wait_seconds=wait)
        print(f"  ⏸ blocked：{reason}（建议等 {wait} 秒）", flush=True)
        return BLOCKED

    # ② 依赖检查
    deps = task.get("depends_on") or []
    unmet = [d for d in deps if not prog.is_done(d)]
    if unmet:
        prog.set_state(tid, SKIPPED, last_error=f"依赖未完成: {unmet}")
        print(f"  ⏭ skipped：依赖未完成 {unmet}", flush=True)
        return SKIPPED

    attempts = int(prog.get(tid).get("attempts", 0))
    if attempts > max_retries:
        prog.set_state(tid, FAILED, last_error="重试次数用尽")
        print(f"  ✗ failed：重试次数用尽（{max_retries}）", flush=True)
        return FAILED

    prog.set_state(tid, RUNNING)

    log_handle = None
    if log_path:
        try:
            log_path.parent.mkdir(parents=True, exist_ok=True)
            log_handle = open(log_path, "a", encoding="utf-8")
            log_handle.write(f"\n===== {now_iso()} 开始 {tid} =====\n")
            log_handle.flush()
        except OSError:
            log_handle = None

    try:
        # ---------------------------------------------------- ③ 执行
        error: str | None = None
        exit_code: int | None = None    # ★ 供重试分类用

        if runner == "command":
            cmd = task.get("command", "")
            if not cmd:
                error = "runner=command 但没有 command 字段"
            else:
                print(f"  $ {cmd}", flush=True)
                try:
                    proc = subprocess.run(
                        cmd, shell=True, capture_output=True, text=True,
                        timeout=int(task.get("timeout", 1800)),
                    )
                    out = (proc.stdout or "") + (proc.stderr or "")
                    if log_handle:
                        log_handle.write(out)
                        log_handle.flush()
                    if proc.returncode != 0:
                        # ★ ★ ★ 把 stderr 也算进错误原因 —— ★ ★ ★
                        # ★ ★ ★ 只报「退出码 7」的话，调用方分不清是网络错
                        # ★ ★ ★ 还是代码错，重试策略就没法判断了。★★ ★ ★
                        exit_code = proc.returncode
                        tail = (proc.stderr or "").strip().splitlines()
                        tail_txt = tail[-1][:200] if tail else ""
                        error = (f"命令退出码 {proc.returncode}"
                                 + (f"：{tail_txt}" if tail_txt else ""))
                    else:
                        print("  ✓ 命令成功", flush=True)
                except subprocess.TimeoutExpired:
                    error = f"命令超时（>{task.get('timeout', 1800)}s）"
                except Exception as e:  # noqa: BLE001
                    error = f"命令执行异常 {type(e).__name__}: {e}"

        elif runner == "local":
            if not local_lm_ok[0]:
                error = local_lm_ok[1]
                print(f"  ✗ {error}", flush=True)
            else:
                prompt = task.get("prompt") or task.get("goal") or ""
                if task.get("goal"):
                    prompt = f"任务目标：{task['goal']}\n\n{prompt}"
                print(f"  → 派给本地 LM（{task.get('model') or LOCAL_LM_MODEL}）",
                      flush=True)
                ok_lm, content = call_local_lm(
                    prompt,
                    model=task.get("model") or LOCAL_LM_MODEL,
                    max_tokens=int(task.get("max_tokens", LOCAL_LM_MAX_TOKENS)),
                )
                if log_handle:
                    log_handle.write(content + "\n")
                    log_handle.flush()
                if not ok_lm:
                    error = content
                    print(f"  ✗ {content}", flush=True)
                else:
                    print("  ✓ 本地 LM 已回复（内容已写日志）", flush=True)
                    # 有 outputs 要求就写第一个
                    outs = task.get("outputs") or []
                    if outs:
                        outp = Path(outs[0])
                        outp.parent.mkdir(parents=True, exist_ok=True)
                        outp.write_text(content, encoding="utf-8")
                        print(f"  → 产出写入 {outp}", flush=True)

        elif runner == "none":
            print("  ℹ runner=none：只登记状态，人工执行", flush=True)

        else:
            error = f"未知 runner: {runner}"

        # ---------------------------------------------------- ④ 验收
        if error is None:
            missing = verify_outputs(task)
            if missing:
                error = f"产出物缺失: {missing}"
            else:
                acceptance = task.get("acceptance") or []
                if acceptance:
                    print(f"  验收标准（{len(acceptance)} 条，需人工/命令确认）:",
                          flush=True)
                    for a in acceptance:
                        print(f"    · {a}", flush=True)

        # ---------------------------------------------------- ⑤ 落状态
        if error is None:
            prog.set_state(tid, DONE, last_error=None, wait_seconds=0)
            print(f"  ✓ done", flush=True)
            return DONE

        retryable = task.get("retryable")
        if retryable is None:
            retryable = is_retryable(error, exit_code)
        prog.set_state(tid, FAILED, last_error=error,
                       retryable=bool(retryable))
        tag = "可重试" if retryable else "不可重试"
        print(f"  ✗ failed（{tag}）：{error}", flush=True)
        return FAILED

    finally:
        if log_handle:
            try:
                log_handle.write(f"===== {now_iso()} 结束 {tid} =====\n")
                log_handle.close()
            except OSError:
                pass


# ---------------------------------------------------------------- 命令


def cmd_status(args: argparse.Namespace) -> int:
    prog = Progress(args.progress)
    print("=" * 66)
    print("AI-Hub 开发守护 · 任务进度")
    print(f"清单: {args.tasks}")
    print(f"进度: {args.progress}")
    print("=" * 66)
    if not args.tasks.exists():
        print(f"!! 找不到任务清单 {args.tasks}")
        print("   模板见 GUARD.md，或用 --tasks 指定。")
        return 1

    tasks = (load_yaml_or_json(args.tasks).get("tasks") or [])
    if not tasks:
        print("清单里没有任务")
        return 1

    counts: dict[str, int] = {}
    for t in tasks:
        rec = prog.get(t["id"])
        st = rec.get("state", PENDING)
        counts[st] = counts.get(st, 0) + 1
        mark = {"done": "✓", "failed": "✗", "blocked": "⏸",
                "running": "▶", "pending": "·", "skipped": "⏭"}.get(st, "?")
        att = rec.get("attempts", 0)
        err = rec.get("last_error")
        print(f" {mark} [{st:8}] {t.get('title') or t['id']}  (尝试 {att} 次)")
        if err:
            print(f"      └ {err}")
    print("-" * 66)
    print(" 统计: " + "  ".join(f"{k}={v}" for k, v in sorted(counts.items())))

    # token 状态
    gate = TokenGate(args.guard_state)
    ok, wait, reason = gate.check()
    print(f" token: {'可以继续' if ok else '需要等待'} —— {reason}"
          + (f"（等 {wait} 秒）" if not ok else ""))
    if args.guard_state.exists():
        try:
            g = json.loads(args.guard_state.read_text(encoding="utf-8"))
            print(f"      上次查询: {g.get('checked_at')}")
        except Exception:  # noqa: BLE001
            pass
    print("=" * 66)
    return 0


def cmd_run(args: argparse.Namespace) -> int:
    if not args.tasks.exists():
        print(f"!! 找不到任务清单 {args.tasks}")
        return 1

    tasks = load_yaml_or_json(args.tasks).get("tasks") or []
    if args.task:
        tasks = [t for t in tasks if t.get("id") == args.task]
        if not tasks:
            print(f"!! 清单里没有 id={args.task}")
            return 1

    prog = Progress(args.progress)
    if args.force:
        for t in tasks:
            prog.reset(t["id"])
        print(f"[orchestrator] 已重置 {len(tasks)} 个任务状态")

    gate = TokenGate(args.guard_state, args.token_threshold,
                     args.weekly_threshold)
    lm_state = check_local_lm(args.lm_base, args.lm_model)
    print(f"[orchestrator] {lm_state[1]}")

    # 暂停标记
    if args.pause_flag.exists() and not args.ignore_pause:
        print(f"[orchestrator] ★ 处于暂停状态（{args.pause_flag} 存在），不执行任何任务")
        return 0

    signal.signal(signal.SIGINT, _on_signal)
    signal.signal(signal.SIGTERM, _on_signal)

    ran = 0
    blocked_seen = False
    for t in tasks:
        if _stop:
            print("\n[orchestrator] 已中断 —— 已完成的任务状态已落盘，下次继续")
            break
        if args.pause_flag.exists() and not args.ignore_pause:
            print("\n[orchestrator] ★ 收到暂停信号，停止调度")
            break

        tid = t["id"]
        # ★ ★ ★ 断点续跑：done 的直接跳过 ★ ★ ★
        if prog.is_done(tid) and not args.force:
            print(f"⏭ [{tid}] 已完成 —— 跳过（断点续跑）")
            continue
        # blocked 的：额度恢复了再跑
        if prog.get(tid).get("state") == BLOCKED and not args.force:
            ok, _w, _r = gate.check()
            if not ok:
                blocked_seen = True
                print(f"⏸ [{tid}] 仍是 blocked（额度未恢复）—— 跳过")
                continue

        st = run_task(t, prog, gate, lm_state)
        ran += 1
        if st == BLOCKED:
            blocked_seen = True

    # 汇总
    counts: dict[str, int] = {}
    for t in tasks:
        st = prog.get(t["id"]).get("state", PENDING)
        counts[st] = counts.get(st, 0) + 1
    print("\n" + "=" * 66)
    print(f"[orchestrator] 本轮执行 {ran} 个任务")
    print(" 统计: " + "  ".join(f"{k}={v}" for k, v in sorted(counts.items())))
    if blocked_seen:
        ok, wait, reason = gate.check()
        print(f" ★ 有任务因额度被 block：{reason}")
        print(f"   恢复后重跑本脚本即可自动继续（已 done 的不会重做）。")
    print("=" * 66)
    return 0


def cmd_pause(args: argparse.Namespace) -> int:
    args.pause_flag.parent.mkdir(parents=True, exist_ok=True)
    args.pause_flag.write_text(f"paused at {now_iso()}\n", encoding="utf-8")
    print(f"[orchestrator] ★ 已暂停 —— 标记文件 {args.pause_flag}")
    print("   正在跑的 run 会在下一个任务边界优雅退出。")
    return 0


def cmd_resume(args: argparse.Namespace) -> int:
    if args.pause_flag.exists():
        args.pause_flag.unlink()
        print(f"[orchestrator] ★ 已恢复 —— 删除标记 {args.pause_flag}")
    else:
        print("[orchestrator] 本来就没暂停")
    return 0


def cmd_init(args: argparse.Namespace) -> int:
    """生成一份任务清单模板。"""
    template = {
        "tasks": [
            {
                "id": "example-local",
                "title": "示例：派给本地 LM 的小活",
                "goal": "写一个 Python 函数，把 cookies 字符串解析成 dict",
                "acceptance": [
                    "函数能正确解析 'a=1; b=2'",
                    "产出文件存在且非空",
                ],
                "depends_on": [],
                "runner": "local",
                "prompt": "写一个 Python 函数 parse_cookies(s: str) -> dict，"
                          "并给出 3 个测试用例。",
                "outputs": [
                    str(DEFAULT_STATE_DIR / "aihub-dev-out" / "example-local.md")
                ],
                "log": str(DEFAULT_STATE_DIR / "aihub-dev-out" / "example-local.log"),
                "max_retries": 2,
            },
            {
                "id": "example-command",
                "title": "示例：跑一条命令",
                "goal": "跑一次 lint",
                "acceptance": ["退出码为 0"],
                "depends_on": [],
                "runner": "command",
                "command": "cd /Users/jiahu/AI-Hub && ./.venv/bin/python -c \"print('ok')\"",
                "outputs": [],
                "log": str(DEFAULT_STATE_DIR / "aihub-dev-out" / "example-command.log"),
                "max_retries": 1,
            },
        ]
    }
    path = args.tasks
    if path.exists() and not args.force:
        print(f"!! {path} 已存在（加 --force 覆盖）")
        return 1
    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        import yaml  # type: ignore
        path.write_text(
            "# ★ AI-Hub 开发守护 · 任务清单 ★\n"
            "# ★ 改这个文件就能改守护脚本要跑什么。★\n"
            + yaml.safe_dump(template, allow_unicode=True, sort_keys=False),
            encoding="utf-8")
    except ImportError:
        path.write_text(json.dumps(template, ensure_ascii=False, indent=2),
                        encoding="utf-8")
    print(f"[orchestrator] 已生成任务清单模板：{path}")
    return 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(
        description="AI-Hub 长周期开发守护 · 任务编排器（断点续跑）")
    ap.add_argument("--tasks", type=Path, default=DEFAULT_TASKS_FILE,
                    help=f"任务清单（默认 {DEFAULT_TASKS_FILE}）")
    ap.add_argument("--progress", type=Path, default=DEFAULT_PROGRESS_FILE,
                    help=f"进度状态文件（默认 {DEFAULT_PROGRESS_FILE}）")
    ap.add_argument("--guard-state", type=Path, default=DEFAULT_GUARD_STATE,
                    help=f"token 状态文件（默认 {DEFAULT_GUARD_STATE}）")
    ap.add_argument("--pause-flag", type=Path, default=DEFAULT_PAUSE_FLAG,
                    help=f"暂停标记（默认 {DEFAULT_PAUSE_FLAG}）")
    ap.add_argument("--lm-base", default=LOCAL_LM_BASE, help="本地 LM OpenAI 兼容端点")
    ap.add_argument("--lm-model", default=LOCAL_LM_MODEL, help="本地 LM 模型名")
    ap.add_argument("--token-threshold", type=int, default=80,
                    help="5 小时窗口暂停阈值 %%（默认 80）")
    ap.add_argument("--weekly-threshold", type=int, default=90,
                    help="7 天窗口暂停阈值 %%（默认 90）")
    ap.add_argument("--ignore-pause", action="store_true", help="忽略暂停标记")

    sub = ap.add_subparsers(dest="cmd", required=True)

    p_status = sub.add_parser("status", help="看进度")
    p_status.set_defaults(func=cmd_status)

    p_run = sub.add_parser("run", help="跑任务（可重复运行，自动续跑）")
    p_run.add_argument("--task", default="", help="只跑某个任务 id")
    p_run.add_argument("--force", action="store_true", help="强制重跑（忽略已有状态）")
    p_run.set_defaults(func=cmd_run)

    p_pause = sub.add_parser("pause", help="暂停（优雅停）")
    p_pause.set_defaults(func=cmd_pause)

    p_resume = sub.add_parser("resume", help="恢复")
    p_resume.set_defaults(func=cmd_resume)

    p_init = sub.add_parser("init", help="生成任务清单模板")
    p_init.add_argument("--force", action="store_true", help="覆盖已存在的清单")
    p_init.set_defaults(func=cmd_init)

    args = ap.parse_args(argv)
    return int(args.func(args) or 0)


if __name__ == "__main__":
    sys.exit(main())
