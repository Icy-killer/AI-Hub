#!/usr/bin/env python3
"""下载中心 · 模块结构与能力自述（★ 只打印说明，不做任何网络请求）。

★ 2026-12-07：★ 由「E书与壁纸下载中心」更名为「下载中心」
   （★ 模块 id 仍是 ``ebookwall``、端口仍是 8928 —— ★ 改名会断链，不改）。
★ ★ 零 emoji（★ 用户审美铁律）。
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

print("=" * 62)
print("  下载中心 · 模块自述")
print("=" * 62)

print("\n模块结构:")
print("  hub/modules/ebookwall/")
print("    paths.py         路径 / 容量上限 / 文件名清洗")
print("    safety.py        初级静态安全检查（magic bytes / 压缩炸弹 / 路径穿越）")
print("    sources.py       来源适配器 + 统一 search（6 类 kind + 浏览 + 筛选）")
print("    extra_sources.py 新增 4 类资源（资料 / 软件 / 游戏 / 音乐）+ 过滤器")
print("    directory.py     81 条源与搜索引擎总目录（人工维护）")
print("    downloader.py    后台下载队列（暂停 / 重试 / 取消 / 断点续传）")
print("    library.py       已下载库 + EPUB 目录解析")
print("    server.py        FastAPI 服务入口（端口 8928）")

print("\n六类资源（★ 每类都能直接浏览 + 多维筛选）:")
print("  图片壁纸  尺寸 / 类别 / 排序 / 颜色")
print("  电纸书    分类 / 语言 / 格式")
print("  资料文件  分类 / 格式")
print("  软件      平台 / 类型 / 授权 / 格式")
print("  游戏      平台 / 类型 / 授权 / 格式")
print("  音乐      流派 / 授权 / 格式")

print("\n红线（不可协商）:")
print("  - 不伪装合法性：未经授权的来源在界面上就标「未经授权」")
print("  - 不破解 DRM：不提供任何 DRM 破解工具 / 教程 / 指引")
print("  - 不投递恶意文件：下载后走静态初检（那只是静态初检，不是杀毒结果）")
print("  - 不自动下载：全部要用户点，扫描 / 建议 / 执行三层确认不可绕过")

print("\n存储位置:")
print("  data/ebookwall/epub/      电纸书")
print("  data/ebookwall/images/    图片壁纸")
print("  data/ebookwall/docs/      资料文件")
print("  data/ebookwall/software/  软件")
print("  data/ebookwall/games/     游戏")
print("  data/ebookwall/music/     音乐")

print("\n用法:")
print("  启动：python -m hub.modules.ebookwall.server --port 8928")
print("  访问：http://127.0.0.1:8928")
print("=" * 62)
