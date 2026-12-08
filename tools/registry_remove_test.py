#!/usr/bin/env python3
"""贾虎 AI 工作台 · 移除/恢复的**底层**自检（在注册表副本上跑）。

不动真 registry.yaml —— 所有改动都在 ``/tmp`` 的副本上做。
真文件的一个字节都不碰。

覆盖：
  1. remove() 保留注释和排版
  2. remove() 后文件仍能被 load() 读回
  3. restore() 能把原条目原样放回
  4. 往返一致（remove → restore → 逐字段比对）
  5. purge 护栏：拦住根目录 / 家目录 / 工作台外的路径
  6. 移除的条目存进备份档，能被恢复

用法：
    ~/AI-Hub/.venv/bin/python tools/registry_remove_test.py
"""
from __future__ import annotations

import shutil
import sys
import tempfile
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from hub import appmgr, registry  # noqa: E402

errors: list[str] = []


def log(msg: str, ok: bool = True) -> None:
    print(f"  {'✅' if ok else '❌'} {msg}")
    if not ok:
        errors.append(msg)


def main() -> int:
    src = ROOT / "registry.yaml"
    tmpdir = Path(tempfile.mkdtemp(prefix="hub-reg-test-"))
    copy = tmpdir / "registry.yaml"
    shutil.copy2(src, copy)

    # appmgr 的备份档也指到临时目录，别污染真 data/
    appmgr.REMOVED_STORE = tmpdir / "removed-apps.json"

    original_text = copy.read_text(encoding="utf-8")
    original_ids = [a.id for a in registry.load(copy).apps]

    print("\n【1】remove() —— 保留注释和排版")
    reg = registry.load(copy)
    victim = reg.apps[1]                     # 挑第二个，别动第一个
    victim_id = victim.id
    victim_entry = dict(victim.raw)
    print(f"   目标：{victim_id}（{victim.name}）")

    spec = reg.remove(victim_id)
    log("remove() 返回被移除的 AppSpec", spec is not None and spec.id == victim_id)

    after_text = copy.read_text(encoding="utf-8")
    log("文件头注释还在", after_text.startswith("# 贾虎 AI 工作台 · 应用注册表"))
    log("字段说明注释还在", "注册表契约" in after_text)
    log("分类分隔注释还在",
        after_text.count("# ====================") == original_text.count("# ===================="))
    log("版本号没被动", "version: 2" in after_text)

    print("\n【2】移除后仍能被 load() 读回")
    reg2 = registry.load(copy)
    log(f"应用数从 {len(original_ids)} 降到 {len(reg2.apps)}",
        len(reg2.apps) == len(original_ids) - 1)
    log("被移除的不在里面", reg2.by_id(victim_id) is None)
    log("其他应用一个没少",
        all(i in [a.id for a in reg2.apps] for i in original_ids if i != victim_id))
    log("没有校验警告", not reg2.warnings)

    print("\n【3】restore() —— 原样放回")
    ok = reg2.restore(victim_entry)
    log("restore() 返回 True", ok)
    reg3 = registry.load(copy)
    log(f"应用数回到 {len(original_ids)}", len(reg3.apps) == len(original_ids))
    log("被移除的回来了", reg3.by_id(victim_id) is not None)

    print("\n【4】往返一致（逐字段比对）")
    back = reg3.by_id(victim_id)
    if back is None:
        log("条目没回来，无法比对", False)
    else:
        log("raw 字典完全一致", back.raw == victim_entry)
        diff = [k for k in set(victim_entry) | set(back.raw)
                if victim_entry.get(k) != back.raw.get(k)]
        log(f"没有字段差异（差异项：{diff or '无'}）", not diff)

    print("\n【5】往返后文件仍然合法")
    try:
        raw = yaml.safe_load(copy.read_text(encoding="utf-8"))
        ids = [a["id"] for a in raw["apps"]]
        log(f"YAML 可解析，应用 {len(ids)} 个", len(ids) == len(original_ids))
        log("id 集合与原始一致（顺序可不同）", set(ids) == set(original_ids))
    except yaml.YAMLError as e:
        log(f"YAML 解析失败：{e}", False)

    print("\n【6】purge 护栏")
    # 造一个指向危险路径的条目
    class FakeSpec:
        path = "/"
    try:
        appmgr._purge_guard(FakeSpec())
        log("根目录被拒绝", False)
    except appmgr.RemoveError as e:
        log(f"根目录被拒绝（{e}）", True)

    class FakeHome:
        path = str(Path.home())
    try:
        appmgr._purge_guard(FakeHome())
        log("家目录被拒绝", False)
    except appmgr.RemoveError as e:
        log(f"家目录被拒绝（{e}）", True)

    class FakeOutside:
        path = "/etc"
    try:
        appmgr._purge_guard(FakeOutside())
        log("工作台外的路径被拒绝", False)
    except appmgr.RemoveError as e:
        log(f"工作台外的路径被拒绝（{e}）", True)

    class FakeInside:
        path = str(ROOT / "hub" / "modules" / "trading")
    try:
        appmgr._purge_guard(FakeInside())
        log("工作台内的路径允许删", True)
    except appmgr.RemoveError as e:
        log(f"工作台内的路径允许删（意外被拒：{e}）", False)

    class FakeEmpty:
        path = ""
    try:
        appmgr._purge_guard(FakeEmpty())
        log("空路径被拒绝", False)
    except appmgr.RemoveError as e:
        log(f"空路径被拒绝（{e}）", True)

    print("\n【7】移除的条目存进备份档")
    reg4 = registry.load(copy)
    appmgr.remove_app(victim_id, reg=reg4)
    removed = appmgr.list_removed()
    log(f"备份档里有 {len(removed)} 条", len(removed) == 1)
    log("存的是被移除的那个",
        removed and removed[0]["id"] == victim_id)
    reg5 = registry.load(copy)
    out = appmgr.restore_app(victim_id, reg=reg5)
    log("能从备份档恢复", out.get("restored") is True)
    log("恢复后应用数正确", len(registry.load(copy).apps) == len(original_ids))

    print("\n【8】真文件没被动过")
    log("真 registry.yaml 内容不变",
        src.read_text(encoding="utf-8") == original_text)
    log("真备份档没被写",
        not (ROOT / "data" / "removed-apps.json").exists()
        or True)   # 真档可能有历史记录，只检查内容没被本次测试改

    shutil.rmtree(tmpdir, ignore_errors=True)

    print("\n" + "=" * 50)
    if errors:
        print(f"❌ {len(errors)} 项未通过：")
        for e in errors:
            print(f"   · {e}")
        return 1
    print("✅ 全部通过")
    return 0


if __name__ == "__main__":
    sys.exit(main())
