#!/usr/bin/env python3
"""把 DeepSeek Harness 的模型总表同步到贾虎 AI 工作台。

DSH 的模型配置在 ``~/.dsh/profiles/desktop/cordis.patch.yml`` 的
``llm-pi-ai`` 段（还有 ``agent-default-model`` 和 ``model-failover``）。
密钥在 ``~/.dsh/.credentials.yaml`` 的 ``refs`` 段。

本脚本：
  1. 解析 DSH 的 provider 表（含模型清单）
  2. 把密钥从 DSH 的凭据文件抄到工作台的 ``data/.env``（只搬变量名+值，不打印明文）
  3. 把 provider 写进工作台的 AI 配置（``hub_settings`` 表 key='ai'）
  4. 保留 DSH 的**熔断顺序**作为工作台的 priority 顺序

用法：
    ~/AI-Hub/.venv/bin/python tools/sync_dsh_models.py            # 同步
    ~/AI-Hub/.venv/bin/python tools/sync_dsh_models.py --dry-run  # 只看会做什么
"""
from __future__ import annotations

import argparse
import json
import sqlite3
import sys
from datetime import datetime
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent
DSH_PROFILE = Path.home() / ".dsh" / "profiles" / "desktop" / "cordis.patch.yml"
DSH_CREDS = Path.home() / ".dsh" / ".credentials.yaml"
HUB_ENV = ROOT / "data" / ".env"
HUB_DB = ROOT / "data" / "hub.db"

# DSH 的 api 类型 → 工作台的 provider type
API_MAP = {
    "anthropic-messages": "anthropic",
    "openai-completions": "openai",
    "openai-responses": "openai",
}


def read_dsh_providers() -> dict:
    """从 DSH patch 配置里读 provider 表。"""
    if not DSH_PROFILE.exists():
        return {}
    data = yaml.safe_load(DSH_PROFILE.read_text(encoding="utf-8")) or []
    if isinstance(data, dict):
        data = data.get("items") or data.get("entries") or []
    for item in data or []:
        if not isinstance(item, dict):
            continue
        if item.get("id") == "llm-pi-ai":
            return (item.get("config") or {}).get("providers") or {}
    return {}


def read_dsh_default() -> tuple[str | None, str | None]:
    """DSH 的默认 provider / model。"""
    if not DSH_PROFILE.exists():
        return None, None
    data = yaml.safe_load(DSH_PROFILE.read_text(encoding="utf-8")) or []
    for item in data or []:
        if isinstance(item, dict) and item.get("id") == "agent-default-model":
            cfg = item.get("config") or {}
            return cfg.get("provider"), cfg.get("model")
    return None, None


def read_dsh_failovers() -> list[dict]:
    """DSH 的熔断回退顺序。"""
    if not DSH_PROFILE.exists():
        return []
    data = yaml.safe_load(DSH_PROFILE.read_text(encoding="utf-8")) or []
    for item in data or []:
        if isinstance(item, dict) and item.get("id") == "model-failover":
            return (item.get("config") or {}).get("fallbacks") or []
    return []


def read_dsh_refs() -> dict[str, str]:
    """DSH 凭据里的 refs（环境变量名 → 值）。"""
    if not DSH_CREDS.exists():
        return {}
    data = yaml.safe_load(DSH_CREDS.read_text(encoding="utf-8")) or {}
    refs = data.get("refs") or {}
    return {str(k): str(v) for k, v in refs.items() if v}


def merge_env(dst: Path, refs: dict[str, str], dry: bool) -> list[str]:
    """把密钥并进工作台 data/.env。返回新增的变量名。"""
    existing = ""
    if dst.exists():
        existing = dst.read_text(encoding="utf-8")
    have = {l.split("=", 1)[0].strip()
            for l in existing.splitlines() if "=" in l and not l.startswith("#")}

    added = []
    lines = [l for l in existing.splitlines()]
    for k, v in refs.items():
        if k in have or not v:
            continue
        lines.append(f"{k}={v}")
        added.append(k)
    if added and not dry:
        dst.parent.mkdir(parents=True, exist_ok=True)
        dst.write_text("\n".join(lines) + "\n", encoding="utf-8")
        dst.chmod(0o600)
    return added


def build_hub_providers(dsh_providers: dict, failovers: list[dict]) -> list[dict]:
    """把 DSH provider 转成工作台格式。

    priority 按 DSH 的熔断顺序排：主力 = 0，第一个备用 = 1，以此类推。
    没出现在熔断表里的（比如未启用的），排在后面。
    """
    order: list[str] = []
    default_pid = read_dsh_default()[0]
    if default_pid and default_pid in dsh_providers:
        order.append(default_pid)
    for f in failovers:
        pid = f.get("provider")
        if pid and pid in dsh_providers and pid not in order:
            order.append(pid)
    for pid in dsh_providers:
        if pid not in order:
            order.append(pid)

    out = []
    for i, pid in enumerate(order):
        p = dsh_providers.get(pid)
        if not p:
            continue
        models = [m.get("id") for m in (p.get("models") or []) if m.get("id")]
        # 默认模型：优先用 provider 自己 models 列表的第一个；
        # 只有当 provider 没声明 models 时才用熔断表里的。
        # （DSH 的 lmstudio 声明了 3 个模型，但熔断表只列了其中 1 个，
        #   直接用熔断表会把默认模型换成列表里排最后的那个。）
        default_model = models[0] if models else ""
        if not default_model:
            for f in failovers:
                if f.get("provider") == pid and f.get("model"):
                    default_model = f["model"]
                    break

        headers = dict(p.get("headers") or {})
        item = {
            "id": pid,
            "type": API_MAP.get(str(p.get("api") or "").lower(), "openai"),
            "label": p.get("displayName") or pid,
            "base_url": (p.get("baseURL") or "").rstrip("/"),
            "model": default_model,
            "priority": i,
            "timeout": 180,
            "models": models,
            "source": "DSH 同步",
        }
        key_env = p.get("apiKeyEnv")
        if key_env:
            item["api_key_env"] = key_env
        if headers:
            item["headers"] = headers
        out.append(item)
    return out


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()

    dsh_providers = read_dsh_providers()
    if not dsh_providers:
        print(f"❌ 没读到 DSH provider 表：{DSH_PROFILE}")
        return 1
    failovers = read_dsh_failovers()
    default_pid, default_model = read_dsh_default()
    refs = read_dsh_refs()

    print(f"DSH provider {len(dsh_providers)} 个：{', '.join(dsh_providers)}")
    print(f"DSH 默认：{default_pid} / {default_model}")
    print(f"DSH 熔断顺序 {len(failovers)} 级")
    print(f"DSH 凭据 refs {len(refs)} 个")

    hub_providers = build_hub_providers(dsh_providers, failovers)
    print(f"\n将写入工作台 {len(hub_providers)} 个 provider：")
    for p in hub_providers:
        print(f"  · {p['id']:<18s} prio={p['priority']:<2d} {p['label']}")
        print(f"      {p['base_url']}  model={p['model']}  key_env={p.get('api_key_env')}")

    added = merge_env(HUB_ENV, refs, args.dry_run)
    print(f"\n密钥并入 data/.env：{'新增 ' + ', '.join(added) if added else '无新增'}")
    for k in added:
        v = refs.get(k, "")
        print(f"  {k} = {(v[:8] + '…' + v[-4:]) if len(v) > 14 else '(有)'}")

    if args.dry_run:
        print("\n（dry-run，未写入数据库）")
        return 0

    # 写进工作台的 AI 配置
    con = sqlite3.connect(str(HUB_DB))
    row = con.execute("SELECT value FROM hub_settings WHERE key='ai'").fetchone()
    cfg = json.loads(row[0]) if row else {}
    old_ids = {p.get("id") for p in cfg.get("providers", [])}
    new_ids = {p.get("id") for p in hub_providers}

    # 保留工作台里 DSH 没有的 provider（比如自建的自定义端点）
    keep = [p for p in cfg.get("providers", [])
            if p.get("id") not in new_ids and p.get("source") != "DSH 同步"]
    cfg["providers"] = keep + hub_providers
    cfg["route"] = default_pid or (hub_providers[0]["id"] if hub_providers else "local")
    cfg["synced_from"] = "DSH"
    cfg["synced_at"] = datetime.now().isoformat()

    con.execute(
        "INSERT INTO hub_settings(key,value,updated_at) VALUES('ai',?,?) "
        "ON CONFLICT(key) DO UPDATE SET value=excluded.value, updated_at=excluded.updated_at",
        (json.dumps(cfg, ensure_ascii=False), datetime.now().isoformat()))
    con.commit()
    con.close()

    dropped = old_ids - new_ids
    print(f"\n✅ 已同步 {len(hub_providers)} 个 provider 到工作台")
    print(f"   路由：{cfg['route']}")
    if dropped:
        print(f"   ⚠️  DSH 里没有的旧 provider 已移除：{dropped}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
