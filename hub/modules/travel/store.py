"""出行游玩 · 数据存取层。

统一库 ``data/hub.db``，表前缀 ``travel_``。

**三级地理迁移（2026-12-03）**
--------------------------------
用户诉求：「不要设置区域地点了，我们是全国到处跑的，
你可以录入省、市、县」→ ``travel_places`` 加 ``province`` / ``county``。

迁移方式：**ALTER TABLE ADD COLUMN**（不重建表，老数据全保留）。
列用 ``DEFAULT ''``，所以老行读出来是空串而不是 NULL —— 前端不用到处判空。

老数据怎么办：
- ``province`` 从 ``city`` 反查补全（``city='佛山'`` → ``province='广东省'``）
- ``county`` 从 ``district`` 迁移（``district='顺德区'`` → ``county='顺德区'``，
  ``district`` 保留原值当商圈用）
- 反查不到就留空 —— **宁可空着也不猜**

迁移放在模块里而不是 ``hub/migrations/`` —— 那个目录是共享层，
本任务写作用域只有 ``hub/modules/travel/``。

**地点配图迁移（2026-12-04）**
--------------------------------
用户诉求：「输出的方案都是大段的文字，地址也只是加了一个 emoji 表情，
我理解应该有更多的真实配图」→ ``travel_places`` 加 ``image_url`` / ``image_source``。

- ``image_url``   —— **前端直接用的图片地址**（本地文件走 ``/api/poi-image/<name>``）
- ``image_source`` —— **原始出处**（百度地图 CDN 直链），用于溯源和换源重下

同样用 ``ALTER TABLE ADD COLUMN``（不重建表，老数据全保留）。
"""
from __future__ import annotations

import json
from datetime import date, datetime
from typing import Any

from hub import db


# ================================================================
# 迁移
# ================================================================
#: 城市 → 省份（反查用；反查不到就留空，不猜）
CITY_PROVINCE: dict[str, str] = {
    # 广东
    "佛山": "广东省", "广州": "广东省", "深圳": "广东省", "东莞": "广东省",
    "中山": "广东省", "珠海": "广东省", "惠州": "广东省", "汕头": "广东省",
    "江门": "广东省", "湛江": "广东省", "肇庆": "广东省", "茂名": "广东省",
    "梅州": "广东省", "汕尾": "广东省", "河源": "广东省", "阳江": "广东省",
    "清远": "广东省", "韶关": "广东省", "潮州": "广东省", "揭阳": "广东省",
    "云浮": "广东省",
    # 四川
    "成都": "四川省", "绵阳": "四川省", "德阳": "四川省", "南充": "四川省",
    "宜宾": "四川省", "泸州": "四川省", "乐山": "四川省", "自贡": "四川省",
    "攀枝花": "四川省", "广元": "四川省", "遂宁": "四川省", "内江": "四川省",
    # 陕西
    "西安": "陕西省", "咸阳": "陕西省", "宝鸡": "陕西省", "渭南": "陕西省",
    "汉中": "陕西省", "榆林": "陕西省", "延安": "陕西省", "安康": "陕西省",
    # 北京 / 上海 / 天津 / 重庆
    "北京": "北京市", "上海": "上海市", "天津": "天津市", "重庆": "重庆市",
    # 其他省（常用）
    "杭州": "浙江省", "宁波": "浙江省", "温州": "浙江省", "南京": "江苏省",
    "苏州": "江苏省", "无锡": "江苏省", "常州": "江苏省", "徐州": "江苏省",
    "长沙": "湖南省", "株洲": "湖南省", "湘潭": "湖南省",
    "武汉": "湖北省", "宜昌": "湖北省", "襄阳": "湖北省",
    "郑州": "河南省", "洛阳": "河南省", "开封": "河南省",
    "济南": "山东省", "青岛": "山东省", "烟台": "山东省",
    "合肥": "安徽省", "福州": "福建省", "厦门": "福建省", "泉州": "福建省",
    "南昌": "江西省", "石家庄": "河北省", "唐山": "河北省",
    "太原": "山西省", "昆明": "云南省", "贵阳": "贵州省", "南宁": "广西壮族自治区",
    "海口": "海南省", "三亚": "海南省", "兰州": "甘肃省", "乌鲁木齐": "新疆维吾尔自治区",
    "呼和浩特": "内蒙古自治区", "银川": "宁夏回族自治区",
    "西宁": "青海省", "拉萨": "西藏自治区",
    "沈阳": "辽宁省", "大连": "辽宁省", "长春": "吉林省",
    "哈尔滨": "黑龙江省",
}


def _columns(table: str) -> set[str]:
    try:
        rows = db.query(f"PRAGMA table_info({table})")
    except Exception:       # noqa: BLE001
        return set()
    return {str(r["name"]) for r in rows}


def migrate_geo() -> dict[str, Any]:
    """给 ``travel_places`` 加 ``province`` / ``county``（幂等）。

    - 缺列 → ``ALTER TABLE ADD COLUMN``（不重建表）
    - 老数据 → 按 ``city`` 反查省份，把 ``district`` 里的区/县名搬到 ``county``

    返回 ``{"added": [...], "updated": n, "ok": bool}``。
    """
    out: dict[str, Any] = {"added": [], "updated": 0, "ok": True}
    if not db.table_exists("travel_places"):
        out["ok"] = False
        out["error"] = "travel_places 不存在"
        return out
    cols = _columns("travel_places")
    if not cols:
        out["ok"] = False
        out["error"] = "读不到表结构"
        return out

    # ① 加列
    for name, ddl in (("province", "TEXT DEFAULT ''"),
                      ("county", "TEXT DEFAULT ''")):
        if name not in cols:
            try:
                db.execute(f"ALTER TABLE travel_places ADD COLUMN {name} {ddl}")
                out["added"].append(name)
            except Exception as e:       # noqa: BLE001
                out["ok"] = False
                out["error"] = f"加列 {name} 失败：{e}"
                return out

    # ② 老数据补全
    #    - province：city 反查
    #    - county：district 看起来像区县就搬过来；district 留原值（当商圈用）
    try:
        rows = db.query("SELECT id, city, district FROM travel_places")
    except Exception:       # noqa: BLE001
        rows = []
    for r in rows:
        pid = int(r["id"])
        city = str(r["city"] or "").strip()
        district = str(r["district"] or "").strip()
        prov = CITY_PROVINCE.get(city, "")
        county = district if _looks_county(district) else ""
        if not prov and not county:
            continue
        try:
            db.execute(
                "UPDATE travel_places SET province=?, county=? WHERE id=?",
                (prov, county, pid))
            out["updated"] += 1
        except Exception:       # noqa: BLE001
            continue
    return out


# ================================================================
# 地点配图列（2026-12-04）
# ================================================================
#: ``travel_places`` 的配图列。``image_url`` 给前端，``image_source`` 存原图出处。
IMAGE_COLUMNS: tuple[tuple[str, str], ...] = (
    ("image_url", "TEXT DEFAULT ''"),
    ("image_source", "TEXT DEFAULT ''"),
)


def migrate_images() -> dict[str, Any]:
    """给 ``travel_places`` 加 ``image_url`` / ``image_source``（幂等）。

    - 缺列 → ``ALTER TABLE ADD COLUMN``（不重建表，老数据全保留）
    - 已有列 → 什么都不做（幂等）

    返回 ``{"added": [...], "ok": bool}``。
    """
    out: dict[str, Any] = {"added": [], "ok": True}
    if not db.table_exists("travel_places"):
        out["ok"] = False
        out["error"] = "travel_places 不存在"
        return out
    cols = _columns("travel_places")
    if not cols:
        out["ok"] = False
        out["error"] = "读不到表结构"
        return out
    for name, ddl in IMAGE_COLUMNS:
        if name not in cols:
            try:
                db.execute(f"ALTER TABLE travel_places ADD COLUMN {name} {ddl}")
                out["added"].append(name)
            except Exception as e:       # noqa: BLE001
                out["ok"] = False
                out["error"] = f"加列 {name} 失败：{e}"
                return out
    return out


#: 看起来像「区/县/市/旗」的名字（用来判断 district 能不能当 county 用）
_COUNTY_SUFFIX = ("区", "县", "市", "旗")


# ================================================================
# ★ 2026-12-06：美食子类列（food_type）
# ---------------------------------------------------------------
# 用户要求：「美食（分小吃、海鲜、漂亮饭、特色饭等）」，
# 方案生成时每餐尽量不同类别。
#   · 加列 food_type TEXT DEFAULT ''
#   · 老数据按 name+tags 关键词回填（quality.guess_food_type）
# ================================================================
def migrate_food_type() -> dict[str, Any]:
    """给 ``travel_places`` 加 ``food_type`` 并回填老数据（幂等）。"""
    out: dict[str, Any] = {"added": [], "backfilled": 0, "ok": True}
    if not db.table_exists("travel_places"):
        out["ok"] = False
        out["error"] = "travel_places 不存在"
        return out
    cols = _columns("travel_places")
    if not cols:
        out["ok"] = False
        out["error"] = "读不到表结构"
        return out
    if "food_type" not in cols:
        try:
            db.execute("ALTER TABLE travel_places ADD COLUMN food_type TEXT DEFAULT ''")
            out["added"].append("food_type")
        except Exception as e:       # noqa: BLE001
            out["ok"] = False
            out["error"] = f"加列 food_type 失败：{e}"
            return out

    # ★ 回填：只填「餐饮/夜宵/咖啡」且 food_type 为空的行。
    #   已经有人工/种子值的不覆盖。
    from hub.modules.travel import quality as Q
    try:
        rows = db.query(
            "SELECT id, name, tags, category FROM travel_places"
            " WHERE IFNULL(food_type,'')=''"
            " AND category IN ('餐饮','夜宵','咖啡','其他')")
    except Exception:       # noqa: BLE001
        rows = []
    for r in rows:
        ft = Q.guess_food_type(str(r["name"] or ""), str(r["tags"] or ""),
                               str(r["category"] or ""))
        if not ft:
            continue
        try:
            db.execute("UPDATE travel_places SET food_type=? WHERE id=?",
                       (ft, int(r["id"])))
            out["backfilled"] += 1
        except Exception:       # noqa: BLE001
            continue
    return out


def _looks_county(name: str) -> bool:
    n = (name or "").strip()
    if not n or len(n) > 12:
        return False
    # 「顺德北滘」「桂城」这种是商圈不是区县
    if len(n) > 3 and n.endswith(("街道", "镇", "乡", "路", "街")):
        return False
    return n.endswith(_COUNTY_SUFFIX)


def ensure_schema() -> dict[str, Any]:
    """模块启动时调用 —— 保证表结构是新的。

    依次跑：三级地理迁移（province/county）→ 配图列迁移（image_url/image_source）
    → 美食子类列迁移（food_type，2026-12-06）。
    三步都是幂等的，老数据全保留。
    """
    out: dict[str, Any] = {"ok": True, "added": [], "updated": 0}
    try:
        geo_res = migrate_geo()
    except Exception as e:       # noqa: BLE001
        return {"ok": False, "error": str(e), "added": [], "updated": 0}
    if not geo_res.get("ok"):
        return geo_res
    out["updated"] = int(geo_res.get("updated") or 0)
    out["added"].extend(geo_res.get("added") or [])
    try:
        img_res = migrate_images()
    except Exception as e:       # noqa: BLE001
        img_res = {"ok": False, "error": str(e), "added": []}
    if not img_res.get("ok"):
        img_res["added"] = out["added"] + list(img_res.get("added") or [])
        img_res["updated"] = out["updated"]
        return img_res
    out["added"].extend(img_res.get("added") or [])
    # ★ 2026-12-06：美食子类列（food_type）—— 小吃/海鲜/漂亮饭/特色饭…
    try:
        ft_res = migrate_food_type()
    except Exception as e:       # noqa: BLE001
        ft_res = {"ok": False, "error": str(e), "added": [], "backfilled": 0}
    if ft_res.get("ok"):
        out["added"].extend(ft_res.get("added") or [])
        out["food_backfilled"] = int(ft_res.get("backfilled") or 0)
    else:
        out["ok"] = False
        out["error"] = ft_res.get("error") or "food_type 迁移失败"
    out["geo_added"] = list(geo_res.get("added") or [])
    out["image_added"] = list(img_res.get("added") or [])
    return out


def now() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def today() -> str:
    return date.today().isoformat()


def _row(r: Any) -> dict[str, Any]:
    d = dict(r)
    for k in ("needs_car", "needs_hotel", "booking_needed", "is_core",
              "is_default"):
        if k in d:
            d[k] = bool(d.get(k))
    for k in ("timeline", "template"):
        if k in d and isinstance(d.get(k), str) and d[k]:
            try:
                d[k] = json.loads(d[k])
            except (ValueError, TypeError):
                d[k] = []
    return d


# ================================================================
# 同行人
# ================================================================
COMPANION_FIELDS = ("name", "relation", "phone", "city", "dietary", "drinks",
                    "pace", "bedtime", "budget_level", "interests",
                    "energy_limit", "notes", "is_core", "is_default", "status")


def list_companions(active_only: bool = True) -> list[dict[str, Any]]:
    sql = "SELECT * FROM travel_companions"
    if active_only:
        sql += " WHERE status='active' OR status IS NULL OR status=''"
    sql += " ORDER BY is_core DESC, is_default DESC, id"
    return [_row(r) for r in db.query(sql)]


def get_companion(cid: int) -> dict[str, Any] | None:
    rows = db.query("SELECT * FROM travel_companions WHERE id=?", (cid,))
    return _row(rows[0]) if rows else None


def upsert_companion(data: dict[str, Any]) -> int:
    now_ = now()
    name = str(data.get("name") or "").strip()
    if not name:
        raise ValueError("姓名不能为空")
    payload = {k: data.get(k, "") for k in COMPANION_FIELDS}
    payload["name"] = name
    payload["energy_limit"] = float(payload.get("energy_limit") or 0)
    payload["is_core"] = 1 if payload.get("is_core") else 0
    payload["is_default"] = 1 if payload.get("is_default") else 0
    if not str(payload.get("status") or "").strip():
        payload["status"] = "active"
    rows = db.query("SELECT id FROM travel_companions WHERE name=?", (name,))
    if rows:
        cid = int(rows[0]["id"])
        sets = ", ".join(f"{k}=?" for k in payload)
        db.execute(f"UPDATE travel_companions SET {sets}, updated_at=?"
                   " WHERE id=?", (*payload.values(), now_, cid))
        return cid
    cols = ", ".join(payload)
    marks = ", ".join("?" for _ in payload)
    db.execute(f"INSERT INTO travel_companions ({cols}, created_at, updated_at)"
               f" VALUES ({marks}, ?, ?)", (*payload.values(), now_, now_))
    row = db.query_one("SELECT id FROM travel_companions WHERE name=?", (name,))
    return int(row["id"])


def delete_companion(cid: int) -> None:
    db.execute("DELETE FROM travel_companions WHERE id=?", (cid,))


# ================================================================
# 出行工具
# ================================================================
VEHICLE_FIELDS = ("name", "plate", "kind", "color", "seats", "range_km",
                  "energy", "use_for", "max_trip_km", "daily_cost", "notes",
                  "source")


def list_vehicles() -> list[dict[str, Any]]:
    return [_row(r) for r in db.query("SELECT * FROM travel_vehicles ORDER BY id")]


def upsert_vehicle(data: dict[str, Any]) -> int:
    now_ = now()
    name = str(data.get("name") or "").strip()
    if not name:
        raise ValueError("车型不能为空")
    payload = {k: data.get(k, "") for k in VEHICLE_FIELDS}
    payload["name"] = name
    payload["seats"] = int(payload.get("seats") or 5)
    payload["range_km"] = float(payload.get("range_km") or 0)
    payload["max_trip_km"] = float(payload.get("max_trip_km") or 0)
    payload["daily_cost"] = float(payload.get("daily_cost") or 0)
    rows = db.query("SELECT id FROM travel_vehicles WHERE name=?", (name,))
    if rows:
        vid = int(rows[0]["id"])
        sets = ", ".join(f"{k}=?" for k in payload)
        db.execute(f"UPDATE travel_vehicles SET {sets}, updated_at=? WHERE id=?",
                   (*payload.values(), now_, vid))
        return vid
    cols = ", ".join(payload)
    marks = ", ".join("?" for _ in payload)
    db.execute(f"INSERT INTO travel_vehicles ({cols}, created_at, updated_at)"
               f" VALUES ({marks}, ?, ?)", (*payload.values(), now_, now_))
    row = db.query_one("SELECT id FROM travel_vehicles WHERE name=?", (name,))
    return int(row["id"])


def delete_vehicle(vid: int) -> None:
    db.execute("DELETE FROM travel_vehicles WHERE id=?", (vid,))


# ================================================================
# 地点
# ================================================================
PLACE_FIELDS = ("name", "category", "province", "city", "district", "county",
                "address", "lat", "lng",
                "open_from", "open_to", "avg_cost", "duration_min", "score",
                "tags", "suitable_for", "best_pace", "distance_km", "drive_min",
                "phone", "booking_needed", "source", "source_url", "note",
                "status",
                # ★ 配图（2026-12-04）：image_url 给前端，image_source 存原图出处
                "image_url", "image_source",
                # ★ 美食子类（2026-12-06）：小吃/海鲜/漂亮饭/特色饭/早餐/夜宵…
                "food_type")


def list_places(category: str = "", city: str = "", keyword: str = "",
                limit: int = 300, province: str = "",
                county: str = "") -> list[dict[str, Any]]:
    """地点列表。

    ★ 三级地理筛选：``province`` / ``city`` / ``county`` 各自独立可选。
    县/区用 ``LIKE`` —— 用户手写「顺德区」而库里存「顺德」，差一个字就搜不到。
    """
    sql = "SELECT * FROM travel_places WHERE (status='active' OR status IS NULL OR status='')"
    params: list[Any] = []
    if category:
        sql += " AND category=?"
        params.append(category)
    # ★ 三级筛选：任一层为空 → 这一层不过滤。
    #   「库里有『佛山』，用户筛『佛山市』」这种要能命中 ——
    #   所以两边都去掉「省/市/区县」后缀再比。
    if province:
        sql += " AND (province LIKE ? OR province='' OR ? LIKE province)"
        params += [f"%{province}%", f"%{province}%"]
    if city:
        sql += (" AND (city LIKE ? OR city='' OR ? LIKE city"
                " OR REPLACE(city,'市','') LIKE ?)")
        params += [f"%{city}%", f"%{city}%", f"%{_strip_suffix(city)}%"]
    if county:
        sql += (" AND (county LIKE ? OR district LIKE ? OR county=''"
                " OR district='' OR REPLACE(county,'区','') LIKE ?"
                " OR REPLACE(county,'县','') LIKE ?)")
        params += [f"%{county}%", f"%{county}%",
                   f"%{_strip_suffix(county)}%", f"%{_strip_suffix(county)}%"]
    if keyword:
        sql += (" AND (name LIKE ? OR tags LIKE ? OR district LIKE ?"
                " OR county LIKE ? OR address LIKE ? OR city LIKE ?)")
        params += [f"%{keyword}%"] * 6
    sql += " ORDER BY score DESC, name LIMIT ?"
    params.append(limit)
    return [_row(r) for r in db.query(sql, tuple(params))]


def get_place(pid: int) -> dict[str, Any] | None:
    rows = db.query("SELECT * FROM travel_places WHERE id=?", (pid,))
    return _row(rows[0]) if rows else None


def _strip_suffix(name: str) -> str:
    """去掉行政区后缀（省/市/区/县/盟/旗）—— 用于宽松匹配。"""
    n = str(name or "").strip()
    for suf in ("特别行政区", "维吾尔自治区", "壮族自治区", "回族自治区",
                "自治区", "省", "市", "区", "县", "盟", "旗"):
        if n.endswith(suf) and len(n) > len(suf):
            return n[:-len(suf)]
    return n


def _to_float(v: Any) -> float:
    """宽松转 float —— 空值/脏数据不抛错，当 0 处理。"""
    try:
        return float(v)
    except (TypeError, ValueError):
        return 0.0


def _to_hour(v: Any) -> float:
    """营业时间 → 小时数（REAL）。

    支持：
    - ``9`` / ``9.5`` → 直接用
    - ``"10:30"`` → 10.5
    - ``"10:30-24:00"`` → 取第一个（10.5）
    - ``"11:30-14:00,16:30-23:00"`` → 取第一个（11.5）
    - ``"原文未提及"`` / 空 → 0
    """
    if v is None:
        return 0.0
    if isinstance(v, (int, float)):
        return float(v)
    s = str(v).strip()
    if not s or s in ("原文未提及", "-"):
        return 0.0
    import re
    m = re.search(r"(\d{1,2})[:：](\d{2})", s)
    if m:
        return int(m.group(1)) + int(m.group(2)) / 60.0
    try:
        return float(s)
    except (TypeError, ValueError):
        return 0.0


def upsert_place(data: dict[str, Any]) -> int:
    now_ = now()
    name = str(data.get("name") or "").strip()
    category = str(data.get("category") or "").strip()
    if not name or not category:
        raise ValueError("名称和分类不能为空")
    payload = {k: data.get(k, "") for k in PLACE_FIELDS}
    payload["name"] = name
    payload["category"] = category
    for k in ("lat", "lng", "avg_cost",
              "duration_min", "score", "distance_km", "drive_min"):
        payload[k] = _to_float(payload.get(k))
    # ★ 营业时间：DB 里是 REAL（小时数），但前端/检索给的是 "10:30-24:00"
    #   这种字符串 —— 直接 float() 会抛错（实测「存入地点库」报 400）。
    #   这里统一解析：取第一个时间点当 open_from，最后一个当 open_to。
    payload["open_from"] = _to_hour(payload.get("open_from"))
    payload["open_to"] = _to_hour(payload.get("open_to"))
    payload["duration_min"] = int(payload["duration_min"])
    payload["booking_needed"] = 1 if payload.get("booking_needed") else 0
    if not str(payload.get("status") or "").strip():
        payload["status"] = "active"
    # ★ 配图（2026-12-04）：**新值优先，但不要用空值把已有图片擦掉**。
    #   - 这次采集拿到了图 → 更新（图会随源站换图而刷新）
    #   - 这次采集没拿到图 → 保留库里已有的图（不覆盖）
    payload["image_url"] = str(payload.get("image_url") or "").strip()
    payload["image_source"] = str(payload.get("image_source") or "").strip()
    # ★ 美食子类（2026-12-06）：没给就按名称/标签猜一个（餐饮类才有值）
    payload["food_type"] = str(payload.get("food_type") or "").strip()
    if not payload["food_type"]:
        from hub.modules.travel import quality as _Q
        payload["food_type"] = _Q.guess_food_type(
            name, str(payload.get("tags") or ""), category)
    # ★ 三级地理自洽：省份没给就从城市反查；县没给但 district 像区县就搬过来
    city = str(payload.get("city") or "").strip()
    province = str(payload.get("province") or "").strip()
    if not province and city:
        province = CITY_PROVINCE.get(city, "")
    payload["province"] = province
    county = str(payload.get("county") or "").strip()
    if not county and _looks_county(str(payload.get("district") or "")):
        county = str(payload["district"]).strip()
    payload["county"] = county
    rows = db.query("SELECT id FROM travel_places WHERE name=? AND category=?",
                    (name, category))
    if rows:
        pid = int(rows[0]["id"])
        # ★ 这次没抓到图 → 别把已有的图擦掉（老行可能是上一轮采到的）
        if not payload["image_url"]:
            old = db.query_one("SELECT image_url, image_source FROM"
                               " travel_places WHERE id=?", (pid,))
            if old:
                payload["image_url"] = str(old["image_url"] or "")
                payload["image_source"] = str(old["image_source"] or "")
        sets = ", ".join(f"{k}=?" for k in payload)
        db.execute(f"UPDATE travel_places SET {sets}, updated_at=? WHERE id=?",
                   (*payload.values(), now_, pid))
        return pid
    cols = ", ".join(payload)
    marks = ", ".join("?" for _ in payload)
    db.execute(f"INSERT INTO travel_places ({cols}, created_at, updated_at)"
               f" VALUES ({marks}, ?, ?)", (*payload.values(), now_, now_))
    row = db.query_one("SELECT id FROM travel_places WHERE name=? AND category=?",
                       (name, category))
    return int(row["id"])


def delete_place(pid: int) -> None:
    db.execute("DELETE FROM travel_places WHERE id=?", (pid,))


def count_places(category: str = "", city: str = "", keyword: str = "",
                 province: str = "", county: str = "") -> int:
    """按筛选条件数地点（给 API 返回的 ``total`` 用）。"""
    return len(list_places(category, city, keyword, limit=1000,
                           province=province, county=county))


def places_image_stats() -> dict[str, Any]:
    """配图覆盖率统计（验收/调试用）。"""
    try:
        rows = db.query("SELECT COUNT(*) n,"
                        " SUM(CASE WHEN image_url IS NOT NULL AND image_url<>''"
                        " THEN 1 ELSE 0 END) with_img FROM travel_places")
    except Exception:       # noqa: BLE001
        return {"total": 0, "with_image": 0, "without_image": 0, "rate": 0.0}
    total = int(rows[0]["n"] or 0) if rows else 0
    with_img = int(rows[0]["with_img"] or 0) if rows else 0
    return {"total": total, "with_image": with_img,
            "without_image": max(0, total - with_img),
            "rate": round(with_img / total, 4) if total else 0.0}


def places_count() -> dict[str, int]:
    rows = db.query("SELECT category, COUNT(*) n FROM travel_places"
                    " GROUP BY category ORDER BY n DESC")
    return {str(r["category"]): int(r["n"]) for r in rows}


# ================================================================
# 目标
# ================================================================
GOAL_FIELDS = ("name", "code", "duration_hours", "days", "start_hour",
               "end_hour", "categories", "needs_car", "needs_hotel", "pace",
               "budget_level", "template", "desc", "icon", "status")


def list_goals(active_only: bool = True) -> list[dict[str, Any]]:
    sql = "SELECT * FROM travel_goals"
    if active_only:
        sql += " WHERE status='active' OR status IS NULL OR status=''"
    sql += " ORDER BY id"
    return [_row(r) for r in db.query(sql)]


def get_goal(gid: int) -> dict[str, Any] | None:
    rows = db.query("SELECT * FROM travel_goals WHERE id=?", (gid,))
    return _row(rows[0]) if rows else None


def upsert_goal(data: dict[str, Any]) -> int:
    now_ = now()
    name = str(data.get("name") or "").strip()
    if not name:
        raise ValueError("目标名不能为空")
    payload = {k: data.get(k, "") for k in GOAL_FIELDS}
    payload["name"] = name
    payload["duration_hours"] = float(payload.get("duration_hours") or 0)
    payload["days"] = int(payload.get("days") or 1)
    payload["start_hour"] = float(payload.get("start_hour") or 0)
    payload["end_hour"] = float(payload.get("end_hour") or 24)
    payload["needs_car"] = 1 if payload.get("needs_car") else 0
    payload["needs_hotel"] = 1 if payload.get("needs_hotel") else 0
    if not str(payload.get("status") or "").strip():
        payload["status"] = "active"
    rows = db.query("SELECT id FROM travel_goals WHERE name=?", (name,))
    if rows:
        gid = int(rows[0]["id"])
        sets = ", ".join(f"{k}=?" for k in payload)
        db.execute(f"UPDATE travel_goals SET {sets}, updated_at=? WHERE id=?",
                   (*payload.values(), now_, gid))
        return gid
    cols = ", ".join(payload)
    marks = ", ".join("?" for _ in payload)
    db.execute(f"INSERT INTO travel_goals ({cols}, created_at, updated_at)"
               f" VALUES ({marks}, ?, ?)", (*payload.values(), now_, now_))
    row = db.query_one("SELECT id FROM travel_goals WHERE name=?", (name,))
    return int(row["id"])


def delete_goal(gid: int) -> None:
    db.execute("DELETE FROM travel_goals WHERE id=?", (gid,))


# ================================================================
# 方案
# ================================================================
PLAN_FIELDS = ("title", "goal_id", "date_from", "date_to", "companions",
               "vehicle_id", "timeline", "total_cost", "total_drive_km",
               "total_drive_min", "summary", "ai_comment", "status")


def create_plan(data: dict[str, Any]) -> int:
    now_ = now()
    payload = {k: data.get(k, "") for k in PLAN_FIELDS}
    payload["title"] = str(payload.get("title") or "未命名方案")
    for k in ("total_cost", "total_drive_km", "total_drive_min"):
        payload[k] = float(payload.get(k) or 0)
    if isinstance(payload.get("timeline"), (list, dict)):
        payload["timeline"] = json.dumps(payload["timeline"], ensure_ascii=False)
    cols = ", ".join(payload)
    marks = ", ".join("?" for _ in payload)
    db.execute(f"INSERT INTO travel_plans ({cols}, created_at, updated_at)"
               f" VALUES ({marks}, ?, ?)", (*payload.values(), now_, now_))
    row = db.query_one("SELECT id FROM travel_plans ORDER BY id DESC LIMIT 1")
    return int(row["id"])


def update_plan(plan_id: int, data: dict[str, Any]) -> None:
    payload = {k: data.get(k) for k in PLAN_FIELDS if k in data}
    if not payload:
        return
    if isinstance(payload.get("timeline"), (list, dict)):
        payload["timeline"] = json.dumps(payload["timeline"], ensure_ascii=False)
    sets = ", ".join(f"{k}=?" for k in payload)
    db.execute(f"UPDATE travel_plans SET {sets}, updated_at=? WHERE id=?",
               (*payload.values(), now(), plan_id))


def get_plan(plan_id: int) -> dict[str, Any] | None:
    rows = db.query("SELECT * FROM travel_plans WHERE id=?", (plan_id,))
    if not rows:
        return None
    d = _row(rows[0])
    d["items"] = list_plan_items(plan_id)
    return d


def list_plans(limit: int = 40) -> list[dict[str, Any]]:
    rows = db.query("SELECT * FROM travel_plans ORDER BY id DESC LIMIT ?", (limit,))
    return [_row(r) for r in rows]


def delete_plan(plan_id: int) -> None:
    db.execute("DELETE FROM travel_plan_items WHERE plan_id=?", (plan_id,))
    db.execute("DELETE FROM travel_plans WHERE id=?", (plan_id,))


def add_plan_item(plan_id: int, data: dict[str, Any]) -> int:
    now_ = now()
    payload = {
        "plan_id": plan_id,
        "place_id": data.get("place_id") or None,
        "seq": int(data.get("seq") or 0),
        "start_at": data.get("start_at", ""),
        "duration_min": int(data.get("duration_min") or 0),
        "title": str(data.get("title") or ""),
        "category": data.get("category", ""),
        "why": data.get("why", ""),
        "cost": float(data.get("cost") or 0),
        "drive_min": int(data.get("drive_min") or 0),
        "note": data.get("note", ""),
    }
    cols = ", ".join(payload)
    marks = ", ".join("?" for _ in payload)
    db.execute(f"INSERT INTO travel_plan_items ({cols}) VALUES ({marks})",
               tuple(payload.values()))
    row = db.query_one("SELECT id FROM travel_plan_items ORDER BY id DESC LIMIT 1")
    return int(row["id"])


def list_plan_items(plan_id: int) -> list[dict[str, Any]]:
    return [_row(r) for r in db.query(
        "SELECT * FROM travel_plan_items WHERE plan_id=? ORDER BY seq, id",
        (plan_id,))]


# ================================================================
# 爬取日志
# ================================================================
def add_crawl_log(city: str, categories: str, source: str, status: str,
                  found: int, saved: int, message: str,
                  started_at: str) -> int:
    db.execute("INSERT INTO travel_crawl_log (city, categories, source, status,"
               " found, saved, message, started_at, finished_at)"
               " VALUES (?,?,?,?,?,?,?,?,?)",
               (city, categories, source, status, found, saved, message,
                started_at, now()))
    row = db.query_one("SELECT id FROM travel_crawl_log ORDER BY id DESC LIMIT 1")
    return int(row["id"])


def list_crawl_log(limit: int = 20) -> list[dict[str, Any]]:
    return [_row(r) for r in db.query(
        "SELECT * FROM travel_crawl_log ORDER BY id DESC LIMIT ?", (limit,))]


# ================================================================
# 收藏
# ================================================================
def list_wishlist(companion_id: int = 0) -> list[dict[str, Any]]:
    if companion_id:
        rows = db.query("SELECT * FROM travel_wishlist WHERE companion_id=?"
                        " ORDER BY id DESC", (companion_id,))
    else:
        rows = db.query("SELECT * FROM travel_wishlist ORDER BY id DESC")
    out = []
    for r in rows:
        d = _row(r)
        p = get_place(int(d["place_id"])) if d.get("place_id") else None
        if p:
            d["place"] = p
        out.append(d)
    return out


def toggle_wishlist(place_id: int, companion_id: int = 0,
                    status: str = "want", rating: float = 0,
                    note: str = "") -> int:
    now_ = now()
    rows = db.query("SELECT id FROM travel_wishlist WHERE place_id=? AND"
                    " (companion_id=? OR companion_id IS NULL)",
                    (place_id, companion_id or None))
    if rows:
        wid = int(rows[0]["id"])
        db.execute("UPDATE travel_wishlist SET status=?, rating=?, note=?,"
                   " updated_at=? WHERE id=?",
                   (status, rating, note, now_, wid))
        return wid
    db.execute("INSERT INTO travel_wishlist (place_id, companion_id, status,"
               " rating, note, created_at, updated_at) VALUES (?,?,?,?,?,?,?)",
               (place_id, companion_id or None, status, rating, note, now_, now_))
    row = db.query_one("SELECT id FROM travel_wishlist ORDER BY id DESC LIMIT 1")
    return int(row["id"])


def remove_wishlist(wid: int) -> None:
    db.execute("DELETE FROM travel_wishlist WHERE id=?", (wid,))
