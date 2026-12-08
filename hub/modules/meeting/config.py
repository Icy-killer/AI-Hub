#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""配置管理：云端为默认，本地为备选。持久化到 config.json（与 server.py 同目录）。

★ 迁入工作台后：
  - 路径全部由 ``mpaths`` 推导，不写死绝对路径
  - 纪要输出目录默认落在工作台 ``data/meeting/纪要`` 下
  - **密钥不在这里**：LLM 一律走工作台 ``hub.ai``（本模块不读任何 ``*_API_KEY``）
  - 云端 ASR 用的 MiniMax Key 也**只从工作台 ``data/.env`` 读**，
    模块不自己存密钥文件（2026-11-27 删掉了 data/meeting/minimax_keys）
"""
import os, json

import mpaths

BASE_DIR = mpaths.MODULE_DIR
CONFIG_PATH = os.path.join(BASE_DIR, "config.json")
# 兼容旧字段名：模块内仍叫 APP_SUPPORT，实际指向工作台数据目录
APP_SUPPORT = os.path.join(mpaths.DATA_DIR, "meeting")
os.makedirs(APP_SUPPORT, exist_ok=True)

# ★ 密钥唯一存放处：工作台 data/.env（与本模块同级的工作台数据目录）
ENV_FILE = os.path.join(str(mpaths.DATA_DIR), ".env")
# 曾经模块自己存的明文 Key 池（已废弃，只用于提示老用户清理）
LEGACY_KEY_POOL = os.path.join(APP_SUPPORT, "minimax_keys")
# 云端 ASR 认这几个环境变量，按优先级排列（都指向同一个 MiniMax 通道）
KEY_ENV_NAMES = [
    "MINIMAX_CN_API_KEY",              # 国内通道主 Key
    "MINIMAX_API_KEYS",                # 多 Key（逗号/换行分隔）
    "MINIMAX_API_KEY_MINIMAX_M3",      # 按模型分开存的
    "MINIMAX_API_KEY_MINIMAX_M3_1_FLASH",
    "MINIMAX_API_KEY",
]

DEFAULT = {
    # --- 转写 ---
    "asr_provider": "minimax",           # minimax | local
    "asr_local_model": "medium",        # tiny/base/small/medium/large-v3
                                        # 中文会议实测：small 对型号/渠道政策错字多，medium 起才够用
    "asr_local_compute": "auto",
    "asr_local_beam": 5,               # 本地转写 beam_size：5=平衡，1=最快，8=最准最慢
    "asr_language": "zh",
    # --- 总结 ---
    # ★ LLM 走工作台统一模型层（hub.ai / /api/ai/chat），模块不自己读密钥
    "llm_provider": "hub",               # hub（工作台统一） | local
    "llm_cloud_model": "",               # 留空 = 用工作台当前默认模型
    "llm_local_model": "",
    "local_llm_url": "http://127.0.0.1:1235/v1/chat/completions",
    # --- ima ---
    "ima_kb_id": "ima_kb_61bSNf2J",      # 工作学习
    "ima_kb_name": "工作学习",
    "ima_auto_push": True,               # 纪要生成后自动后台同步到 ima，无需手动点
    # --- 输出 ---
    "output_dir": mpaths.OUTPUT_DIR,
    # --- 版式 ---
    "html_style": "classic",              # classic|report|analysis|brief|apple|...
    # --- 词典 ---
    "custom_dictionary": "",               # 用户自录常用词（逗号/换行分隔）
    "dictionary_enabled": True,            # 词典注入开关
    "dictionary_extra": {},                # 从 TXT 导入的分组（{分组名: [词]}）
    # --- 会议类型模板 ---
    "meeting_type": "auto",               # auto|decision|review|weekly|retro
    # --- 深度提炼 ---
    "deep_extract": True,                  # 第二遍复核：对照转写补漏（背景/异议/口径/责任/未决）
    "auto_variant": True,                  # 每次生成/换版自动换一次排布微扰
    # --- 说话人标注 ---
    "speaker_names": "",                  # 常用人名（逗号分隔，供录音时快速选择）
}

_cache = None


def _read_key(path):
    try:
        with open(os.path.expanduser(path), "r") as f:
            return f.read().strip()
    except Exception:
        return ""


def env_file_path():
    """工作台统一密钥文件（data/.env）的绝对路径，给前端提示用。"""
    return ENV_FILE


def key_env_names():
    """模块会去 .env 里找哪些变量名（给前端提示用）。"""
    return list(KEY_ENV_NAMES)


def _env_file_vars():
    """把工作台 data/.env 解析成 dict（读一次，不做任何网络/子进程动作）。"""
    out = {}
    try:
        with open(ENV_FILE, "r", encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if not line or line.startswith("#") or "=" not in line:
                    continue
                k, _, v = line.partition("=")
                out[k.strip()] = v.strip().strip('"').strip("'")
    except Exception:
        pass
    return out


def minimax_keys():
    """返回全部可用 MiniMax Key（按优先级去重）。

    ★ **只从工作台统一位置读，模块自己不再存任何密钥文件**
      （2026-11-27 删掉了 data/meeting/minimax_keys —— 那违反
        「密钥只在工作台 data/.env 维护」的架构铁律）。

    取值顺序（去重后返回，服务端会按顺序轮换）：
      ① 工作台 ``data/.env`` 里的 MINIMAX_CN_API_KEY / MINIMAX_API_KEYS / …
      ② 进程环境变量（工作台启动子进程时会把 .env 灌进环境）
    """
    keys, seen = [], set()

    def add(k):
        k = (k or "").strip()
        if k and k.startswith("sk-") and k not in seen:
            seen.add(k)
            keys.append(k)

    env = _env_file_vars()
    for name in KEY_ENV_NAMES:
        raws = env.get(name)
        if not raws:
            continue
        for part in raws.replace(",", "\n").replace("，", "\n").split("\n"):
            add(part)
    if keys:
        return keys
    # ② .env 里没有 → 用进程环境变量（可能由工作台注入）
    for name in KEY_ENV_NAMES:
        for part in (os.environ.get(name) or "").replace(",", "\n").split("\n"):
            add(part)
    return keys


def minimax_key():
    ks = minimax_keys()
    return ks[0] if ks else ""


def mask_key(k):
    k = k or ""
    if len(k) <= 12:
        return "****"
    return k[:8] + "…" + k[-4:]


def legacy_key_pool_exists():
    """老版本模块自建的明文 Key 池是否还在（在的话提示一次性清理）。"""
    return os.path.exists(LEGACY_KEY_POOL)


def save_minimax_key_to_env(key, var="MINIMAX_CN_API_KEY"):
    """把一把新 Key 写进工作台 **data/.env**（密钥唯一存放处）。

    ★ 模块**不再自建** ``minimax_keys`` 文件（已删除）。
      用户在工作台/首次向导里填 Key 时，这里只对 .env 做「改一行」的最小动作：
      保留原有注释与顺序，写完 chmod 600，用临时文件原子替换。
    """
    key = (key or "").strip()
    if not key.startswith("sk-") or len(key) < 20:
        raise ValueError("Key 格式不对（应为 sk- 开头的完整 API Key）")
    if key in minimax_keys():
        return None                     # 已经有了，不重复写
    lines, found = [], False
    try:
        with open(ENV_FILE, "r", encoding="utf-8") as f:
            lines = f.read().splitlines()
    except FileNotFoundError:
        lines = ["# 贾虎 AI 工作台 · 统一密钥文件（模块不各自存密钥）"]
    for i, line in enumerate(lines):
        if line.strip().startswith(var + "="):
            lines[i] = "%s=%s" % (var, key)
            found = True
            break
    if not found:
        lines.append("%s=%s" % (var, key))
    d = os.path.dirname(ENV_FILE)
    os.makedirs(d, exist_ok=True)
    tmp = ENV_FILE + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")
    try:
        os.chmod(tmp, 0o600)
    except Exception:
        pass
    os.replace(tmp, ENV_FILE)
    return ENV_FILE


def ima_creds():
    cid = os.environ.get("IMA_OPENAPI_CLIENTID", "").strip() or _read_key("~/.config/ima/client_id")
    akey = os.environ.get("IMA_OPENAPI_APIKEY", "").strip() or _read_key("~/.config/ima/api_key")
    return cid, akey


def load():
    global _cache
    if _cache is not None:
        return dict(_cache)
    cfg = dict(DEFAULT)
    if os.path.exists(CONFIG_PATH):
        try:
            with open(CONFIG_PATH, "r", encoding="utf-8") as f:
                cfg.update(json.load(f) or {})
        except Exception:
            pass
    _cache = cfg
    return dict(cfg)


def save(patch):
    global _cache
    cfg = load()
    for k, v in (patch or {}).items():
        if k in DEFAULT:
            cfg[k] = v
    with open(CONFIG_PATH, "w", encoding="utf-8") as f:
        json.dump(cfg, f, ensure_ascii=False, indent=2)
    _cache = cfg
    return dict(cfg)


def get(key, default=None):
    return load().get(key, DEFAULT.get(key, default))


def ensure_output_dir():
    d = os.path.expanduser(get("output_dir"))
    os.makedirs(d, exist_ok=True)
    return d
