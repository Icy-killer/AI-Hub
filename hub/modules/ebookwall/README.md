# E书与壁纸下载中心

**下载中心**是一个合法公开源的电子书和图片下载服务，专注于提供安全、合规的资源获取渠道。

## 功能特点

### 📚 合法来源
- **EPUB 电子书**：来自 Project Gutenberg、Standard Ebooks 等公有领域资源
- **高清壁纸**：来自 NASA 图片库等公共领域资源
- **安全检查**：下载前后的初级静态安全评估

### 🚀 下载管理
- 后台队列下载（支持暂停/继续/取消/重试）
- 断点续传支持
- 实时进度监控
- 安全评级显示

### 🔍 搜索功能
- 多源搜索（Gutenberg、NASA、Standard Ebooks等）
- 按类型筛选（EPUB / 图片）
- 按来源筛选
- 智能排序

### 📁 已下载库
- 已下载文件管理
- EPUB 目录预览
- 安全评级展示
- 文件删除与文件夹打开

## 技术实现

### 1. 模块结构
```
hub/modules/ebookwall/
├── __init__.py          # 模块初始化
├── paths.py             # 路径与配置
├── safety.py            # 初级安全检查
├── sources.py           # 合法来源适配器
├── downloader.py        # 下载队列与管理
├── library.py           # 已下载库管理
└── server.py            # FastAPI 服务入口
```

### 2. 安全机制
- **类型校验**：magic bytes 检查
- **压缩炸弹防护**：解压比与大小限制
- **路径穿越检查**：防止目录遍历攻击
- **脚本检查**：识别可执行文件
- **许可验证**：提醒缺少许可的资源

### 3. 前端架构
使用 v5 四层 CSS 架构：
- tokens.css: 通用变量
- themes.css: 主题样式
- core.css: 基础组件
- flat.css: 扁平化设计

## 使用方法

### 启动服务
```bash
cd /Users/jiahu/AI-Hub
.venv/bin/python -m hub.modules.ebookwall.server
```

### 访问界面
访问 `http://localhost:8928` 查看前端界面。

## 授权原则

- ✅ 只接入公开、合法、可下载的来源
- ✅ 不接入盗版源（如 Z-Library、Anna's Archive）
- ✅ 每条结果都带许可信息
- ✅ 需要 API key 的源如实标注并提供申请链接
- ✅ 严格遵守开源许可要求

## 依赖说明

- Python 3.9+
- FastAPI
- uvicorn
- 标准库（urllib、zipfile、xml.etree等）
- 本地存储空间（用于缓存和下载）

## 安全说明

本模块提供**初级静态安全检查**，包括：
- 文件类型验证
- 压缩包炸弹检测
- 路径穿越检查
- 脚本条目检查
- 超大文件限制

⚠️ 本模块**不是杀毒软件**，环境里没有 clamav/yara 时会如实说明。所有下载内容均在本地存储，绝不执行。

## 端口
- 默认端口：8928

## 数据目录
- 下载文件：`~/AI-Hub/data/ebookwall/`
- 缓存文件：`~/AI-Hub/data/ebookwall/pg_catalog.csv`

## 未来改进方向

1. 增加更多合法来源
2. 支持更多文件格式
3. 增强安全检查算法
4. 添加用户认证机制
5. 支持多用户共享
6. 增加搜索历史记录
7. 支持订阅功能
8. 增加内容分类标签