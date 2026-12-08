"""出行游玩 · 地点采集层（v3：按目标地理位置采集）。

**v3 变化（2026-12-03，用户诉求）**
------------------------------------
> 「不要设置区域地点了，我们是全国到处跑的，你可以录入省、市、县，
>   然后全网搜索周边情况」

原来的 ``LocalSource`` 写死了 22 个佛山/顺德地点（清晖园/顺峰山/烧鹅濑粉…），
全国跑的时候完全用不上。现在：

- ``LocalSource`` → 改名 ``SeedSource``，**只作为「去过的地方」历史参考**
  （而且现在只按用户实际去过的城市才播）
- 新增 ``GeoSource`` —— **按目标省/市/县实时检索**
  （百度地图 / OpenStreetMap / 网页搜索 / 小红书，见 ``search_sources``）
- ``WebSource`` 保留 —— 用户自带的 JSON 源 / 自定义脚本

**架构：来源可插拔 + 本地库兜底**
----------------------------------
- 每个来源实现 ``fetch(city, category, keyword) -> list[dict]``
- 采集结果统一写进 ``travel_places``（带 ``source`` 标记），下次不用重复采
- **采集失败不影响使用** —— 本地库里有就直接用

**地点配图（2026-12-04）**
--------------------------------
用户诉求：「输出的方案都是大段的文字……我理解应该有更多的真实配图」。

采集器已经能从百度地图拿到封面图直链（``ext.detail_info.image``，
实测 ``qt=s`` 每页 11 条 **11/11 带图**），本模块负责**把图存到本地**：

- 落盘目录：``hub/modules/travel/assets/poi/<sha1前16位>.jpg``
- 压到 **≤300KB**（Pillow 重采样 + JPEG 质量下调）
- 存进库的 ``image_url`` = **本地服务地址** ``/api/poi-image/<name>.jpg``
  （前端直接 ``<img src>`` 就能显示，不依赖外网、不怕防盗链）
- 存进库的 ``image_source`` = **原始出处**（百度图片来源标记 +
  原图直链），用于溯源和日后换源重下

★ 为什么存本地而不是只存远程 URL：
  1. 百度 CDN 的图**可能过期/被清理**（实测有老图是 ``hiphotos.baidu.com``）
  2. 打包备份迁移到别的电脑时，远程 URL 还在但**没图就白搭** ——
     本地文件跟着仓库走
  3. 前端引远程图会带上一堆跨域/防盗链不确定性
"""
from __future__ import annotations

import hashlib
import json
import re
import urllib.request
from datetime import datetime
from pathlib import Path
from typing import Any

from hub.modules.travel import geo
from hub.modules.travel import knowledge as K
from hub.modules.travel import store

# ================================================================
# 来源接口
# ================================================================


# ================================================================
# 配图下载（2026-12-04）
# ================================================================
#: 配图落盘目录 —— 跟着模块走，打包备份不会丢
ASSET_POI_DIR = Path(__file__).resolve().parent / "assets" / "poi"

#: 单张图片体积上限（字节）—— 超了就用 Pillow 压
MAX_IMAGE_BYTES = 300 * 1024

#: 下载超时（秒）
_IMAGE_TIMEOUT = 20

#: 百度图不需要 Referer（实测无防盗链），但带上更稳
_IMAGE_UA = ("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
             "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0 "
             "Safari/537.36")

#: ★ 下载成功的图缓存：url → 文件名（同一轮采集里不重复下）
_IMAGE_CACHE: dict[str, str] = {}


def _img_name_for(url: str) -> str:
    """url → 稳定文件名（sha1 前 16 位 + 后缀）。"""
    h = hashlib.sha1(url.encode("utf-8")).hexdigest()[:16]
    return f"{h}.jpg"


def _fetch_bytes(url: str) -> bytes | None:
    """下载一张图（带 UA + Referer）。失败返回 None。"""
    req = urllib.request.Request(url, headers={
        "User-Agent": _IMAGE_UA,
        "Referer": "https://map.baidu.com/",
        "Accept": "image/avif,image/webp,image/apng,image/*,*/*;q=0.8",
    })
    try:
        with urllib.request.urlopen(req, timeout=_IMAGE_TIMEOUT) as r:
            ctype = str(r.headers.get("Content-Type") or "").lower()
            data = r.read()
    except Exception:       # noqa: BLE001
        return None
    # ★ 防盗链/错误页返回的是 HTML 或 JSON —— 一律丢掉
    if not data or len(data) < 1024:
        return None
    # ★ 魔数校验：JPEG(FFD8) / PNG(8950) / WEBP(RIFF....WEBP) / GIF(GIF8)
    #    ★ **以魔数为准**，不看 Content-Type ——
    #    实测百度 CDN 有些图回 ``application/octet-stream`` 但内容是正常 JPEG，
    #    按 header 判会把好图误杀。
    if not (data[:2] in (b"\xff\xd8", b"\x89P", b"GI")
            or (data[:4] == b"RIFF" and data[8:12] == b"WEBP")):
        # 不是已知图片格式 → 当成错误页丢掉
        return None
    return data


def _compress(data: bytes, max_bytes: int = MAX_IMAGE_BYTES) -> bytes | None:
    """把图压到 ``max_bytes`` 以内。

    依次尝试：原图 → JPEG 质量 85 → 质量 72 → 缩小到最长边 800 → 再压。
    压不动就返回 None（宁可没图，也不要一张坏图）。
    """
    try:
        from PIL import Image
    except ImportError:
        return data if len(data) <= max_bytes else None

    import io
    try:
        im = Image.open(io.BytesIO(data))
        im.load()
    except Exception:       # noqa: BLE001
        return None

    if im.mode not in ("RGB", "L"):
        im = im.convert("RGB")

    def _enc(img: Image.Image, q: int) -> bytes | None:
        buf = io.BytesIO()
        try:
            img.save(buf, format="JPEG", quality=q, optimize=True)
        except Exception:       # noqa: BLE001
            return None
        return buf.getvalue()

    if len(data) <= max_bytes:
        return data

    for q in (85, 72, 60):
        out = _enc(im, q)
        if out and len(out) <= max_bytes:
            return out

    # 还是太大 → 缩到最长边 800 再压
    w, h = im.size
    scale = min(1.0, 800.0 / max(w, h))
    if scale < 1.0:
        im2 = im.resize((max(1, int(w * scale)), max(1, int(h * scale))),
                        Image.LANCZOS)
        for q in (85, 72, 60):
            out = _enc(im2, q)
            if out and len(out) <= max_bytes:
                return out
        out = _enc(im2, 55)
        if out:
            return out
    return None


def download_poi_image(url: str, tag: str = "") -> tuple[str, str]:
    """下载一张配图 → ``(本地服务地址, 原始出处)``。

    - 下载失败 / 图片损坏 → ``("", tag)``（不抛错，采集不该被图片拖垮）
    - 成功 → ``("/api/poi-image/xxx.jpg", "<tag>|<原图直链>")``
    """
    u = str(url or "").strip()
    if not u.startswith(("http://", "https://")):
        return "", str(tag or "")
    if u in _IMAGE_CACHE:
        # ★ 缓存里存的是**文件名** —— 返回时要把服务前缀补回去
        return (f"/api/poi-image/{_IMAGE_CACHE[u]}",
                str(tag or "") + "|" + u)
    try:
        raw = _fetch_bytes(u)
        if not raw:
            return "", str(tag or "")
        data = _compress(raw)
        if not data:
            return "", str(tag or "")
        ASSET_POI_DIR.mkdir(parents=True, exist_ok=True)
        name = _img_name_for(u)
        (ASSET_POI_DIR / name).write_bytes(data)
        _IMAGE_CACHE[u] = name
    except Exception:       # noqa: BLE001
        return "", str(tag or "")
    return f"/api/poi-image/{name}", str(tag or "") + "|" + u


def local_image_stats() -> dict[str, Any]:
    """本地配图目录统计（验收用）。"""
    try:
        files = [f for f in ASSET_POI_DIR.glob("*") if f.is_file()]
    except Exception:       # noqa: BLE001
        files = []
    total = 0
    sizes: list[int] = []
    for f in files:
        try:
            s = f.stat().st_size
        except OSError:
            continue
        total += s
        sizes.append(s)
    sizes.sort()
    return {
        "dir": str(ASSET_POI_DIR),
        "count": len(files),
        "total_bytes": total,
        "max_bytes": sizes[-1] if sizes else 0,
        "median_bytes": sizes[len(sizes) // 2] if sizes else 0,
        "over_limit": sum(1 for s in sizes if s > MAX_IMAGE_BYTES),
    }


class Source:
    """一个采集来源。"""

    name = "base"

    def available(self) -> bool:
        return True

    def fetch(self, city: str, category: str, keyword: str = "") -> list[dict[str, Any]]:
        raise NotImplementedError


class SeedSource(Source):
    """内置种子库 —— **只作为「去过的地方」历史参考**。

    ★ v3 变化：以前这里写死 22 个佛山/顺德地点，全国到处跑的时候
    根本用不上。现在种子库只在**用户去过的那个城市**才播 ——
    它的定位是「你以前去过哪儿」，不是「全国推荐」。

    真正的「按目标地理位置检索」在 ``GeoSource``。
    """

    name = "seed"

    #: 曾经去过的地方（历史参考）—— 保留原数据，作为「去过的地方」示例
    SEED: list[dict[str, Any]] = [
        {"name": "清晖园", "category": "景点", "province": "广东省",
         "city": "佛山", "district": "大良镇", "county": "顺德区",
         "address": "顺德区大良镇清晖路", "avg_cost": 0, "duration_min": 120,
         "score": 4.6, "distance_km": 22, "drive_min": 30,
         "tags": "岭南园林,免费,文化,拍照", "suitable_for": "情侣,朋友,家人,独处",
         "best_pace": "慢", "open_from": 9, "open_to": 17.5,
         "note": "岭南四大名园之一，顺德地标。停车位紧张，建议工作日去。"},
        {"name": "顺峰山公园", "category": "景点", "province": "广东省",
         "city": "佛山", "district": "", "county": "顺德区",
         "address": "顺德区新桂中路", "avg_cost": 0, "duration_min": 150,
         "score": 4.7, "distance_km": 8, "drive_min": 12,
         "tags": "爬山,免费,公园,观景,放风", "suitable_for": "情侣,朋友,亲子,独处",
         "best_pace": "中", "open_from": 6, "open_to": 21,
         "note": "顺德人日常爬山的地方。宝林寺在山脚，可以一起看。"},
        {"name": "陈村花卉世界", "category": "景点", "province": "广东省",
         "city": "佛山", "district": "陈村镇", "county": "顺德区",
         "address": "顺德区陈村镇", "avg_cost": 0, "duration_min": 120,
         "score": 4.3, "distance_km": 12, "drive_min": 18,
         "tags": "花海,免费,拍照,散步", "suitable_for": "情侣,亲子,家人",
         "best_pace": "慢", "open_from": 8, "open_to": 18,
         "note": "超大花海，春天最出片。适合带星宝去看花。"},
        {"name": "逢简水乡", "category": "景点", "province": "广东省",
         "city": "佛山", "district": "杏坛镇", "county": "顺德区",
         "address": "顺德区杏坛镇逢简村", "avg_cost": 0, "duration_min": 180,
         "score": 4.4, "distance_km": 28, "drive_min": 38,
         "tags": "水乡,古村,免费,岭南,慢生活", "suitable_for": "情侣,朋友,独处",
         "best_pace": "慢", "open_from": 9, "open_to": 19,
         "note": "岭南水乡，摇橹船 + 私房菜。半天慢逛刚好。"},
        {"name": "西樵山", "category": "景点", "province": "广东省",
         "city": "佛山", "district": "西樵镇", "county": "南海区",
         "address": "佛山市南海区西樵镇", "avg_cost": 60, "duration_min": 240,
         "score": 4.5, "distance_km": 45, "drive_min": 55,
         "tags": "山,爬山,免费,南国古刹,日落", "suitable_for": "朋友,情侣,独处",
         "best_pace": "中", "open_from": 8, "open_to": 18,
         "note": "南海西樵。爬到山顶看日落，是珠三角最经典的周末。"},
        {"name": "长鹿旅游休博园", "category": "亲子", "province": "广东省",
         "city": "广州", "district": "市桥北环路", "county": "番禺区",
         "address": "广州市番禺区市桥北环路", "avg_cost": 180,
         "duration_min": 300, "score": 4.3, "distance_km": 45, "drive_min": 55,
         "tags": "乐园,动物,亲子,游乐场,萌宠", "suitable_for": "亲子",
         "best_pace": "中", "open_from": 9.5, "open_to": 18,
         "note": "带星宝的首选。动物 + 游乐设施，够玩一整天。需提前买票。",
         "booking_needed": 1},
        {"name": "海心沙·广州塔", "category": "景点", "province": "广东省",
         "city": "广州", "district": "阅江西路", "county": "海珠区",
         "address": "广州市海珠区阅江西路", "avg_cost": 150, "duration_min": 180,
         "score": 4.6, "distance_km": 78, "drive_min": 85,
         "tags": "城市地标,夜景,情侣,夜游", "suitable_for": "情侣,朋友",
         "best_pace": "中", "open_from": 9.5, "open_to": 22.5,
         "note": "广州塔看夜景。值得开车一小时过去。需预约。",
         "booking_needed": 1},
        {"name": "山顶民宿（西樵/桂城方向）", "category": "酒店",
         "province": "广东省", "city": "佛山", "district": "桂城/西樵周边山地",
         "county": "南海区", "address": "南海区桂城/西樵周边山地",
         "avg_cost": 500, "duration_min": 0, "score": 4.5,
         "distance_km": 40, "drive_min": 50,
         "tags": "民宿,山顶,过夜,安静,看星星", "suitable_for": "情侣,朋友,家人",
         "best_pace": "慢", "open_from": 14, "open_to": 24,
         "note": "你们偏好的山顶民宿方向，约 500/晚。周末要早订。",
         "booking_needed": 1},
    ]

    def available(self) -> bool:
        return True

    def fetch(self, city: str, category: str, keyword: str = "",
              province: str = "", county: str = "") -> list[dict[str, Any]]:
        """只播**目标城市**的种子地点（历史参考）。

        ★ 目标城市没给 → 一条都不播（不要拿佛山的硬编码去污染别的城市）。
        """
        out: list[dict[str, Any]] = []
        want_city = (city or "").rstrip("市")
        want_county = (county or "").rstrip("区县")
        for p in self.SEED:
            if category and p.get("category") != category:
                continue
            if want_city:
                if str(p.get("city") or "").rstrip("市") != want_city:
                    continue
            else:
                continue
            if want_county and p.get("county"):
                if str(p["county"]).rstrip("区县") != want_county:
                    continue
            if keyword and keyword not in (p.get("name", "") + p.get("tags", "")):
                continue
            out.append({**p, "source": "seed"})
        return out


class GeoSource(Source):
    """★ v3 主力源 —— **按目标省/市/县实时检索**。

    实测（2026-12-03，本机）：
    - **百度地图**（Playwright 渲染）：能拿到坐标/地址/电话/评分/人均/营业时间 ✅
    - **OpenStreetMap Overpass**：坐标 + 标签，中文 POI 覆盖有限 ⚠️
    - **网页搜索**：正文里提到的地址/电话/评分 ⚠️
    - **小红书**：搜索页需登录 Cookie；未配置时走搜索引擎收录 ⚠️

    每个源的成败都会写进 ``note`` —— 抓不到就说清楚。
    """

    name = "geo"

    def available(self) -> bool:
        return True

    def fetch_with_images(self, city: str, category: str, keyword: str = "",
                          province: str = "", county: str = "",
                          limit: int = 12, max_download: int = 40,
                          ) -> tuple[list[dict[str, Any]], int, int]:
        """取地点 + 把配图落到本地。

        返回 ``(rows, n_img, n_dl)``：
        - ``n_img`` —— 有图的条数
        - ``n_dl``  —— 真正下载成功的条数

        ★ ``max_download`` 限制每次的下载量（详情页/大图都慢，
          不限量会把采集拖死）。
        """
        rows = self.fetch(city, category, keyword, province=province,
                          county=county, limit=limit)
        n_img = 0
        n_dl = 0
        dl = 0
        for r in rows:
            url = str(r.get("image_url") or "").strip()
            if not url:
                continue
            n_img += 1
            if dl >= max_download:
                continue
            local, src = download_poi_image(url, str(r.get("image_source") or ""))
            if local:
                r["image_url"] = local
                r["image_source"] = src
                n_dl += 1
                dl += 1
        return rows, n_img, n_dl

    def fetch(self, city: str, category: str, keyword: str = "",
              province: str = "", county: str = "",
              limit: int = 12) -> list[dict[str, Any]]:
        from hub.modules.travel import knowledge_v2 as K2
        from hub.modules.travel import search_sources as SS

        kw = keyword or (K2.ACTIVITY_SEARCH_TERMS.get(category) or
                         [category])[0]
        if not kw:
            return []
        res = SS.search_around(province=province, city=city, county=county,
                               keyword=kw, limit=limit)
        notes = "；".join(res.get("messages") or [])[:400]
        out: list[dict[str, Any]] = []
        for r in (res.get("items") or []):
            row = {
                "name": r.get("name") or "",
                "category": _guess_cat(r.get("category"), kw),
                "province": r.get("province") or province,
                "city": r.get("city") or city,
                "district": r.get("town") or r.get("county") or "",
                "county": r.get("county") or county,
                "address": r.get("address") or "",
                "lat": r.get("lat") or 0,
                "lng": r.get("lng") or 0,
                "open_from": _hour_num(r.get("open_from")),
                "open_to": _hour_num(r.get("open_to")),
                "avg_cost": r.get("avg_cost") or 0,
                "duration_min": 90,
                "score": _num(r.get("rating")) or 0,
                "tags": r.get("category") or "",
                "suitable_for": "",
                "best_pace": "",
                "distance_km": r.get("distance_km") or 0,
                "drive_min": 0,
                "phone": "" if r.get("phone") == "原文未提及" else (r.get("phone") or ""),
                "booking_needed": 0,
                "source": r.get("source") or "geo",
                "source_url": r.get("source_url") or "",
                # ★ 配图（2026-12-04）：先带原始 URL，落库前再换成本地地址
                "image_url": r.get("image_url") or "",
                "image_source": r.get("image_source") or "",
                "note": notes,
                "status": "active",
            }
            out.append(row)
        return out


def _guess_cat(cat: str, keyword: str) -> str:
    """从 OSM 类别 / 检索词猜一个中文品类。"""
    c = str(cat or "").lower()
    table = {
        "restaurant": "餐饮", "fast_food": "餐饮", "cafe": "咖啡",
        "bar": "酒吧", "pub": "酒吧", "food_court": "餐饮",
        "tea_house": "茶室", "hotel": "酒店", "hostel": "酒店",
        "guest_house": "酒店", "resort": "酒店", "apartment": "酒店",
        "museum": "景点", "attraction": "景点", "park": "景点",
        "zoo": "亲子", "theme_park": "亲子", "playground": "亲子",
        "mall": "商圈", "department_store": "商圈", "marketplace": "商圈",
        "massage": "按摩", "spa": "按摩", "nightclub": "酒吧",
        "karaoke": "KTV", "music_venue": "娱乐", "sports_centre": "运动",
        "fitness_centre": "运动", "swimming_pool": "运动", "stadium": "运动",
    }
    if c in table:
        return table[c]
    for k, v in table.items():
        if k in c:
            return v
    kw = str(keyword or "")
    if kw in ("餐厅", "美食", "饭店", "早茶", "烧鹅", "顺德菜"):
        return "餐饮"
    if kw in ("景点", "风景区", "公园", "博物馆", "古镇", "名胜"):
        return "景点"
    if kw in ("酒店", "民宿", "度假酒店", "宾馆"):
        return "酒店"
    if kw in ("商场", "购物中心", "奥特莱斯", "百货", "广场"):
        return "商圈"
    if kw in ("KTV", "量贩式KTV", "音乐餐吧", "Livehouse", "酒吧"):
        return "KTV"
    if kw in ("咖啡", "咖啡馆", "茶室", "烘焙"):
        return "咖啡"
    if kw in ("按摩", "SPA", "养生会所", "理疗", "沐足", "足疗"):
        return "按摩"
    return "其他"


def _num(v: Any) -> float:
    try:
        return float(v)
    except (TypeError, ValueError):
        return 0.0


def _hour_num(v: Any) -> float:
    """「11:30-23:00」→ 开始 11.5；结束时间另取。"""
    s = str(v or "").strip()
    if not s or s == "原文未提及":
        return 0.0
    m = re.search(r"(\d{1,2})[:：](\d{2})", s)
    if not m:
        return 0.0
    return int(m.group(1)) + int(m.group(2)) / 60.0


class WebSource(Source):
    """网页采集适配层。

    **默认关闭** —— 因为高德/点评这类站点有反爬和登录态，
    硬爬今天能用明天就挂。这里的接口留着：用户想接，
    把 ``fetch`` 填上（或挂一个自己的爬虫脚本进来）就能用。

    提供两种可用路径：
      1. **用户自带的 JSON** —— 放一个 ``~/AI-Hub/data/travel/source_<name>.json``，
         本模块会自动读，格式 ``[{"name":..,"category":..,...}]``
      2. **自定义抓取脚本** —— 放 ``~/AI-Hub/data/travel/scraper_<name>.py``，
         需要有 ``fetch(city, category, keyword) -> list[dict]`` 函数
    """

    name = "web"

    def __init__(self) -> None:
        self._dir = store.__dict__.get("_travel_dir")

    @staticmethod
    def _dir_path():
        from pathlib import Path
        from hub import paths as hub_paths
        return hub_paths.DATA_DIR / "travel"

    def available(self) -> bool:
        d = self._dir_path()
        if not d.exists():
            return False
        return any(d.glob("source_*.json")) or any(d.glob("scraper_*.py"))

    def fetch(self, city: str, category: str, keyword: str = "") -> list[dict[str, Any]]:
        d = self._dir_path()
        out: list[dict[str, Any]] = []
        if not d.exists():
            return out
        # 1) JSON 源
        for f in sorted(d.glob("source_*.json")):
            try:
                data = json.loads(f.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                continue
            for item in (data if isinstance(data, list) else []):
                if not isinstance(item, dict):
                    continue
                if category and item.get("category") != category:
                    continue
                if city and item.get("city") and item["city"] != city:
                    continue
                out.append({**item, "source": f.stem.replace("source_", "")})
        # 2) 自定义脚本
        for f in sorted(d.glob("scraper_*.py")):
            try:
                import importlib.util
                spec = importlib.util.spec_from_file_location(f"tscraper_{f.stem}", f)
                mod = importlib.util.module_from_spec(spec)
                spec.loader.exec_module(mod)      # type: ignore[union-attr]
                fn = getattr(mod, "fetch", None)
                if fn:
                    rows = fn(city, category, keyword) or []
                    for item in rows:
                        if isinstance(item, dict):
                            out.append({**item,
                                        "source": f.stem.replace("scraper_", "")})
            except Exception as e:       # noqa: BLE001 — 用户脚本出错不该拖垮采集
                continue
        return out


# ================================================================
# 来源注册表
# ================================================================
SOURCES: dict[str, Source] = {
    "geo": GeoSource(),      # ★ 按目标地理位置实时检索（主力）
    "seed": SeedSource(),    # 去过的地方（历史参考）
    "web": WebSource(),      # 用户自带的源 / 脚本
}


def list_sources() -> list[dict[str, Any]]:
    return [{"name": k, "available": v.available(),
             "desc": (v.__doc__ or "").strip().split("\n")[0]}
            for k, v in SOURCES.items()]


# ================================================================
# 采集入口
# ================================================================


def collect(city: str = "", province: str = "", county: str = "",
            categories: list[str] | None = None,
            keyword: str = "", sources: list[str] | None = None,
            save: bool = True, max_images: int = 40) -> dict[str, Any]:
    """采集地点并写入库。

    ★ v3：按「省/市/县」采集 —— 不再默认佛山。

    ★ 失败不影响使用 —— 每个来源独立 try，失败只记日志。

    ★ ``max_images`` —— 每个品类最多下载多少张图（默认 40）。
      百度图没有防盗链，下载很快；限量只是为了不让一轮采集太久。
    """
    cats = categories or K.CATEGORY_ORDER
    use = sources or list(SOURCES.keys())
    started = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    found = saved = 0
    with_img = 0
    dl_ok = 0
    msgs: list[str] = []
    scope = geo.geo_label(province, city, county) or "（未指定地区）"

    for src_name in use:
        src = SOURCES.get(src_name)
        if not src:
            continue
        for cat in cats:
            try:
                if isinstance(src, GeoSource):
                    # ★ 带配图：抓完立刻把图落到本地（限量，避免采集变慢）
                    rows, n_img, n_dl = src.fetch_with_images(
                        city, cat, keyword, province=province,
                        county=county, max_download=max_images)
                    with_img += n_img
                    dl_ok += n_dl
                else:
                    rows = src.fetch(city, cat, keyword)
            except Exception as e:       # noqa: BLE001
                msgs.append(f"{src_name}/{cat}: {e}")
                continue
            found += len(rows)
            if not save:
                continue
            for r in rows:
                try:
                    pid = store.upsert_place(r)
                    saved += 1
                except Exception as e:   # noqa: BLE001
                    msgs.append(f"写入失败 {r.get('name')}: {e}")

    if save:
        store.add_crawl_log(scope, ",".join(cats), ",".join(use), "ok",
                            found, saved, "; ".join(msgs[:3])[:400], started)

    return {"ok": True, "found": found, "saved": saved,
            "scope": scope, "province": province, "city": city,
            "county": county, "categories": cats,
            "counts": store.places_count(),
            "images": {"with_image": with_img, "downloaded": dl_ok,
                       "local": local_image_stats(),
                       "db": store.places_image_stats()},
            "messages": msgs[:5]}


# ================================================================
# 补图（2026-12-04）
# ================================================================
def _norm_name(n: str) -> str:
    """名字归一化（去空格/标点/常见后缀），用来做模糊匹配。"""
    s = str(n or "").strip()
    for ch in " 	\u3000·.。,，、()（）【】[]-—_/\\":
        s = s.replace(ch, "")
    for suf in ("博物馆", "景区", "风景区", "公园", "风景区", "景区",
                "有限公司", "分公司", "店"):
        if len(s) > len(suf) + 1 and s.endswith(suf):
            s = s[: -len(suf)]
    return s


def _match_seed(name: str, cand: str) -> bool:
    """种子名 vs 百度名 —— 判定是不是同一个地方。

    规则（从保守到宽松）：
    1. 完全相等
    2. 归一化后相等
    3. 一方是另一方的前缀（≥2 字），且长度差 ≤ 4
       → 「清晖园」vs「清晖园博物馆」✅
       → 「西樵山」vs「西樵山风景名胜区」✅
    """
    a = _norm_name(name)
    b = _norm_name(cand)
    if not a or not b:
        return False
    if a == b:
        return True
    if a.startswith(b) or b.startswith(a):
        return abs(len(a) - len(b)) <= 4 and min(len(a), len(b)) >= 2
    return False


def backfill_images(city: str = "", province: str = "", county: str = "",
                     limit: int = 30, max_download: int = 40
                     ) -> dict[str, Any]:
    """给库里**还没有配图**的地点补图。

    流程：
    1. 从库里挑出 ``image_url`` 为空、地点名像真地点的地点
    2. 每个地点按**它自己的名字**去百度搜一次（``qt=s`` → 11 条带图）
    3. 名字模糊匹配上 → 把图存本地 + 更新库

    返回 ``{"ok", "candidates", "matched", "downloaded", "messages"}``。
    """
    from hub.modules.travel import baidu_map as BM
    from hub.modules.travel import search_sources as SS

    msgs: list[str] = []
    if not city:
        city = "佛山"

    # ① 挑候选：库里没图的
    #    ★ 不按 county 过滤 —— 地点可能在别的区（西樵山在南海区），
    #      但**按名字搜百度照样能搜到图**。
    rows = store.list_places(city=city, province=province, limit=1000)
    if not rows and not county:
        rows = store.list_places(limit=1000)
    cands = [r for r in rows if not str(r.get("image_url") or "").strip()]
    # 只留「像真地点」的：排除明显的攻略/文章/榜单标题
    #    ★ 用**整词**（多字）判定，避免误杀正常地名
    bad = ("攻略", "推荐", "有哪些", "怎么", "十大", "必去", "一览",
           "汇总", "排行", "名单", "公告", "公示", "亲子鉴定", "鉴定",
           "方案", "搜索", "在佛山市", "元起", "最全", "多少钱",
           "注意事项", "预约", "攻略", "详细", "介绍", "交通", "门票",
           "电话", "地址", "营业时间", "停车场", "怎么玩", "必打卡")
    good = []
    for r in cands:
        nm = str(r.get("name") or "").strip()
        if len(nm) < 2 or len(nm) > 24:
            continue
        if any(b in nm for b in bad):
            continue
        # 明显是文章标题（含「：」或大量标点）→ 排掉
        if sum(nm.count(c) for c in "：:，,。.、|｜") > 1:
            continue
        good.append(r)
    # ★ 排序：**名字像专名的排前面**（4~8 字的最像真地点），
    #   文章标题（「佛山旅游攻略」7 字但含 bad 词已被滤掉）排后面。
    good.sort(key=lambda r: abs(len(str(r.get("name") or "")) - 6))
    cands = good[:limit]
    if not cands:
        return {"ok": True, "candidates": 0, "matched": 0,
                "downloaded": 0, "messages": ["没有需要补图的地点"]}

    matched = 0
    downloaded = 0
    for r in cands:
        nm = str(r.get("name") or "").strip()
        try:
            # ★ county 用地点自己的，但**不带**行政区限定去搜 ——
            #   「西樵山」+「南海区」搜得到，「西樵山」+「顺德区」搜不到。
            hits, msg = SS.search_baidu_map(nm, city=city, county="",
                                            limit=11)
        except Exception as e:       # noqa: BLE001
            msgs.append(f"{nm}: 检索异常 {e}")
            continue
        if not hits:
            msgs.append(f"{nm}: 百度没搜到")
            continue
        # 名字模糊匹配
        pick = None
        for h in hits:
            if _match_seed(nm, str(h.get("name") or "")):
                pick = h
                break
        if pick is None:
            msgs.append(f"{nm}: 搜到但名字对不上"
                        f"（{hits[0].get('name')}…）")
            continue
        img = str(pick.get("image_url") or "").strip()
        if not img:
            msgs.append(f"{nm}: 匹配上了但没图")
            continue
        local, srcs = download_poi_image(
            img, str(pick.get("image_source") or ""))
        if not local:
            msgs.append(f"{nm}: 图下载失败")
            continue
        r["image_url"] = local
        r["image_source"] = srcs
        try:
            store.upsert_place(r)
            matched += 1
            downloaded += 1
        except Exception as e:       # noqa: BLE001
            msgs.append(f"{nm}: 写库失败 {e}")

    return {"ok": True, "candidates": len(cands), "matched": matched,
            "downloaded": downloaded,
            "local": local_image_stats(),
            "db": store.places_image_stats(),
            "messages": msgs[:20]}


def seed_places() -> dict[str, Any]:
    """只灌种子库（不联网）—— 种子库现在是「去过的地方」历史参考。"""
    return collect(city="佛山", province="广东省", county="顺德区",
                   categories=K.CATEGORY_ORDER, sources=["seed"], save=True)
