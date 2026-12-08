#!/usr/bin/env python3
"""全站排查：有没有模块把 hub.ai 当成有 chat/stream/vision 的模块用。"""
import ast
import re
from pathlib import Path

ROOT = Path("/Users/jiahu/AI-Hub")
HUB = ROOT / "hub"

# hub.ai 上真实存在的模块级 API（不含下划线开头的）
MODULE_LEVEL = {
    "AIError", "AIService", "Anthropic", "ChatMessage", "ChatResult", "Custom",
    "DEFAULT_CONFIG", "LocalLMStudio", "OpenAICompat", "PROVIDER_FIELDS",
    "PROVIDER_TYPES", "PROVIDER_TYPE_TEXT", "Provider", "ai",
    "get_config", "set_config", "validate_config",
}
# 这些名字在 hub.ai 里**只**挂在 ai 这个 AIService 单例上
SINGLETON_ONLY = {"chat", "stream", "vision", "complete", "chat_with_profile",
                  "stream_with_profile"}

print("=" * 74)
print("全站 ai 模块误用排查（找 'from hub import ai' 之后调 ai.chat 的写法）")
print("=" * 74)

findings = []
for py in sorted(HUB.rglob("*.py")):
    s = str(py)
    if "/.venv/" in s or "__pycache__" in s:
        continue
    try:
        tree = ast.parse(py.read_text(encoding="utf-8"))
    except Exception:
        continue
    # 找出所有把 hub.ai 绑到某个名字的 import
    aliases = {}   # local name -> is_module_level
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom) and node.module in ("hub", "hub.ai", "hub"):
            for a in node.names:
                if a.name in ("ai",) and node.module in ("hub", "hub.ai"):
                    aliases[a.asname or a.name] = True
                elif a.name in ("ai",) and node.module == "hub.ai":
                    aliases[a.asname or a.name] = True
    if not aliases:
        continue
    for node in ast.walk(tree):
        if isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name):
            nm = node.value.id
            if nm in aliases and node.attr in SINGLETON_ONLY:
                findings.append((py, node.lineno, nm, node.attr))

if not findings:
    print("\n✅ 没有发现误用。")
else:
    print("\n❌ 发现误用：")
    for py, line, nm, attr in findings:
        print(f"  {py.relative_to(ROOT)}:{line}  {nm}.{attr}  ← hub.ai 上没有模块级 {attr}")

print()
print("=" * 74)
print("各模块实际调用方式（用于人工核对）")
print("=" * 74)
for py in sorted(HUB.rglob("*.py")):
    s = str(py)
    if "/.venv/" in s or "__pycache__" in s:
        continue
    txt = py.read_text(encoding="utf-8", errors="ignore")
    hits = re.findall(r"(\w+)\.(chat|stream|vision|complete)\s*\(", txt)
    if not hits:
        continue
    rel = py.relative_to(ROOT)
    # 判断那个名字是不是 hub.ai 的模块级引用
    module_level = bool(re.search(
        r"from hub import ai as (\w+)|from hub import ai\b|import hub\.ai", txt))
    for name, meth in hits:
        tag = ""
        if name in ("ai", "hub_ai") and module_level:
            # 需进一步判断后面是不是 .ai.
            pat = rf"{name}\.ai\.{meth}\("
            if re.search(pat, txt):
                tag = "OK(经 .ai 单例)"
            else:
                tag = "❌ 模块级误用"
        print(f"  {rel}: {name}.{meth}()  {tag}")
