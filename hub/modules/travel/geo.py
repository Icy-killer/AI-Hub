"""出行游玩 · 省/市/县三级地理（2026-12-03）。

**为什么有这个模块**
------------------
用户原话：
> 「出行旅游的那个，不要设置区域地点了，我们是全国到处跑的，
>   你可以录入省、市、县，然后全网搜索周边情况」

原来的实现把「区域」写死成一堆固定下拉（佛山/顺德/大良/北滘…），
全国跑的时候根本用不了。这里换成**三级可录入**：

    省  →  市  →  县/区

每一级都：
1. **可手输**（不是只有下拉）
2. **有常用值联想**（内置常用省份 + 用户历史录入过的值）
3. **能解析成坐标**（用于「县周边 20km」的距离过滤）

**数据来源与诚实性**
------------------
- **百度地图 suggestion 接口**（``map.baidu.com/su``）—— 实测可用，
  返回 ``省$市$区县$POI名$类型码$uid`` 的层级串，是三级地理的主力来源。
- **OpenStreetMap Overpass** —— 免 key，能拿到 POI 的真实坐标与标签
  （``cuisine`` / ``phone`` / ``opening_hours`` / ``addr:street``）。
- **内置常用值表** —— 只是**联想候选**，不是检索结果；
  真正的地点信息一律来自上面的真实检索。

★ 本模块**不生成任何地点信息**。它只做「地名 → 层级 + 坐标」的解析。
地点的店名/地址/电话/评分/营业时间全部由 ``poi_search`` 从真实来源取。
"""
from __future__ import annotations

import json
import re
import urllib.parse
import urllib.request
from typing import Any

_UA = ("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
       "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0 Safari/537.36")

# ================================================================
# 1. 常用值（联想候选，不是检索结果）
# ================================================================
#: 全国省级行政区（联想用）
PROVINCES: list[str] = [
    "北京市", "天津市", "上海市", "重庆市",
    "河北省", "山西省", "辽宁省", "吉林省", "黑龙江省", "江苏省",
    "浙江省", "安徽省", "福建省", "江西省", "山东省", "河南省",
    "湖北省", "湖南省", "广东省", "海南省", "四川省", "贵州省",
    "云南省", "陕西省", "甘肃省", "青海省", "台湾省",
    "内蒙古自治区", "广西壮族自治区", "西藏自治区", "宁夏回族自治区",
    "新疆维吾尔自治区", "香港特别行政区", "澳门特别行政区",
]

#: 常用市（联想用）—— 出行高频目的地
CITIES: list[str] = [
    "北京市", "上海市", "天津市", "重庆市",
    "广州市", "深圳市", "佛山市", "东莞市", "珠海市", "中山市",
    "惠州市", "汕头市", "江门市", "湛江市", "肇庆市",
    "成都市", "绵阳市", "德阳市", "宜宾市", "乐山市", "自贡市", "泸州市",
    "西安市", "咸阳市", "宝鸡市", "渭南市", "汉中市", "榆林市",
    "杭州市", "宁波市", "温州市", "嘉兴市", "湖州市", "绍兴市", "金华市",
    "南京市", "苏州市", "无锡市", "常州市", "徐州市", "南通市",
    "长沙市", "株洲市", "湘潭市", "衡阳市", "岳阳市",
    "武汉市", "宜昌市", "襄阳市", "荆州市",
    "郑州市", "洛阳市", "开封市", "南阳市", "新乡市",
    "济南市", "青岛市", "烟台市", "潍坊市", "淄博市",
    "合肥市", "芜湖市", "黄山市",
    "福州市", "厦门市", "泉州市", "漳州市",
    "南昌市", "九江市", "赣州市", "景德镇市",
    "石家庄市", "唐山市", "保定市", "秦皇岛市",
    "太原市", "大同市", "临汾市",
    "昆明市", "大理白族自治州", "丽江市", "西双版纳傣族自治州",
    "贵阳市", "遵义市", "毕节市",
    "南宁市", "桂林市", "柳州市", "北海市",
    "海口市", "三亚市",
    "兰州市", "天水市", "敦煌市",
    "乌鲁木齐市", "喀什地区", "伊犁哈萨克自治州",
    "呼和浩特市", "包头市", "鄂尔多斯市",
    "银川市", "中卫市",
    "西宁市", "海西蒙古族藏族自治州",
    "拉萨市", "日喀则市",
    "沈阳市", "大连市", "鞍山市",
    "长春市", "吉林市", "延边朝鲜族自治州",
    "哈尔滨市", "齐齐哈尔市", "牡丹江市",
]

#: 常用县/区（联想用）—— 出行高频
COUNTIES: list[str] = [
    # 广东
    "顺德区", "南海区", "禅城区", "三水区", "高明区", "天河区", "越秀区",
    "海珠区", "荔湾区", "白云区", "黄埔区", "番禺区", "花都区", "南沙区",
    "罗湖区", "福田区", "南山区", "宝安区", "龙岗区", "龙华区", "坪山区",
    "光明区", "盐田区", "香洲区", "斗门区", "金湾区", "东凤镇", "小榄镇",
    "石岐街道", "东区街道", "南城街道", "东城街道",
    # 四川
    "锦江区", "青羊区", "金牛区", "武侯区", "成华区", "双流区", "郫都区",
    "新都区", "温江区", "龙泉驿区", "简阳市", "都江堰市", "彭州市",
    # 陕西
    "莲湖区", "新城区", "碑林区", "灞桥区", "未央区", "雁塔区", "长安区",
    "阎良区", "临潼区", "高陵区",
    # 其他高频
    "西湖区", "上城区", "拱墅区", "滨江区", "余杭区", "临平区", "钱塘区",
    "姑苏区", "虎丘区", "吴中区", "相城区", "吴江区",
    "玄武区", "秦淮区", "建邺区", "鼓楼区", "浦口区", "栖霞区", "雨花台区",
    "江岸区", "江汉区", "硚口区", "汉阳区", "武昌区", "青山山区",
    "历下区", "市中区", "槐荫区", "天桥区", "历城区",
    "思明区", "湖里区", "集美区", "海沧区", "同安区", "翔安区",
    "中山区", "西岗区", "沙河口区", "甘井子区", "旅顺口区", "金州区",
]

#: 省份别名 → 规范名（用户可能打「广东」「广东省」）
PROVINCE_ALIAS: dict[str, str] = {
    "北京": "北京市", "天津": "天津市", "上海": "上海市", "重庆": "重庆市",
    "广东": "广东省", "广东 province": "广东省",
    "四川": "四川省", "陕西": "陕西省", "山西": "山西省",
    "河北": "河北省", "河南": "河南省", "山东": "山东省",
    "江苏": "江苏省", "浙江": "浙江省", "安徽": "安徽省",
    "福建": "福建省", "江西": "江西省", "湖北": "湖北省",
    "湖南": "湖南省", "广西": "广西壮族自治区", "海南": "海南省",
    "云南": "云南省", "贵州": "贵州省", "甘肃": "甘肃省",
    "青海": "青海省", "内蒙古": "内蒙古自治区", "宁夏": "宁夏回族自治区",
    "新疆": "新疆维吾尔自治区", "西藏": "西藏自治区",
    "辽宁": "辽宁省", "吉林": "吉林省", "黑龙江": "黑龙江省",
    "香港": "香港特别行政区", "澳门": "澳门特别行政区",
    "台湾": "台湾省",
}

#: 城市名 → 省份（反查用；查不到就留空，不猜）
CITY_PROVINCE: dict[str, str] = {
    "北京": "北京市", "上海": "上海市", "天津": "天津市", "重庆": "重庆市",
    "广州": "广东省", "深圳": "广东省", "佛山": "广东省", "东莞": "广东省",
    "珠海": "广东省", "中山": "广东省", "惠州": "广东省", "汕头": "广东省",
    "江门": "广东省", "湛江": "广东省", "肇庆": "广东省", "茂名": "广东省",
    "梅州": "广东省", "汕尾": "广东省", "河源": "广东省", "阳江": "广东省",
    "清远": "广东省", "韶关": "广东省", "潮州": "广东省", "揭阳": "广东省",
    "云浮": "广东省", "英德": "广东省", "台山": "广东省", "开平": "广东省",
    "成都": "四川省", "绵阳": "四川省", "德阳": "四川省", "南充": "四川省",
    "宜宾": "四川省", "泸州": "四川省", "乐山": "四川省", "自贡": "四川省",
    "攀枝花": "四川省", "广元": "四川省", "遂宁": "四川省", "内江": "四川省",
    "眉山": "四川省", "雅安": "四川省", "资阳": "四川省", "西昌": "四川省",
    "西安": "陕西省", "咸阳": "陕西省", "宝鸡": "陕西省", "渭南": "陕西省",
    "汉中": "陕西省", "榆林": "陕西省", "延安": "陕西省", "安康": "陕西省",
    "商洛": "陕西省",
    "杭州": "浙江省", "宁波": "浙江省", "温州": "浙江省", "嘉兴": "浙江省",
    "湖州": "浙江省", "绍兴": "浙江省", "金华": "浙江省", "台州": "浙江省",
    "舟山": "浙江省", "丽水": "浙江省",
    "南京": "江苏省", "苏州": "江苏省", "无锡": "江苏省", "常州": "江苏省",
    "徐州": "江苏省", "南通": "江苏省", "扬州": "江苏省", "盐城": "江苏省",
    "泰州": "江苏省", "镇江": "江苏省", "淮安": "江苏省", "连云港": "江苏省",
    "宿迁": "江苏省",
    "长沙": "湖南省", "株洲": "湖南省", "湘潭": "湖南省", "衡阳": "湖南省",
    "岳阳": "湖南省", "常德": "湖南省", "张家界": "湖南省", "郴州": "湖南省",
    "武汉": "湖北省", "宜昌": "湖北省", "襄阳": "湖北省", "荆州": "湖北省",
    "黄石": "湖北省", "十堰": "湖北省", "孝感": "湖北省", "荆门": "湖北省",
    "郑州": "河南省", "洛阳": "河南省", "开封": "河南省", "南阳": "河南省",
    "新乡": "河南省", "安阳": "河南省", "许昌": "河南省", "平顶山": "河南省",
    "济南": "山东省", "青岛": "山东省", "烟台": "山东省", "潍坊": "山东省",
    "淄博": "山东省", "济宁": "山东省", "临沂": "山东省", "威海": "山东省",
    "聊城": "山东省", "德州": "山东省", "枣庄": "山东省",
    "合肥": "安徽省", "芜湖": "安徽省", "黄山": "安徽省", "蚌埠": "安徽省",
    "安庆": "安徽省", "扬州": "江苏省",
    "福州": "福建省", "厦门": "福建省", "泉州": "福建省", "漳州": "福建省",
    "莆田": "福建省", "龙岩": "福建省", "三明": "福建省", "宁德": "福建省",
    "南昌": "江西省", "九江": "江西省", "赣州": "江西省", "景德镇": "江西省",
    "上饶": "江西省", "吉安": "江西省", "萍乡": "江西省",
    "石家庄": "河北省", "唐山": "河北省", "保定": "河北省", "秦皇岛": "河北省",
    "廊坊": "河北省", "邯郸": "河北省", "邢台": "河北省", "张家口": "河北省",
    "承德": "河北省", "沧州": "河北省", "衡水": "河北省",
    "太原": "山西省", "大同": "山西省", "临汾": "山西省", "运城": "山西省",
    "长治": "山西省", "晋中": "山西省", "阳泉": "山西省",
    "昆明": "云南省", "大理": "云南省", "丽江": "云南省", "西双版纳": "云南省",
    "曲靖": "云南省", "玉溪": "云南省", "香格里拉": "云南省",
    "贵阳": "贵州省", "遵义": "贵州省", "毕节": "贵州省", "安顺": "贵州省",
    "南宁": "广西壮族自治区", "桂林": "广西壮族自治区", "柳州": "广西壮族自治区",
    "北海": "广西壮族自治区", "梧州": "广西壮族自治区", "阳朔": "广西壮族自治区",
    "海口": "海南省", "三亚": "海南省", "儋州": "海南省",
    "兰州": "甘肃省", "天水": "甘肃省", "敦煌": "甘肃省", "嘉峪关": "甘肃省",
    "西宁": "青海省", "海西": "青海省",
    "乌鲁木齐": "新疆维吾尔自治区", "喀什": "新疆维吾尔自治区",
    "伊犁": "新疆维吾尔自治区", "吐鲁番": "新疆维吾尔自治区",
    "呼和浩特": "内蒙古自治区", "包头": "内蒙古自治区",
    "鄂尔多斯": "内蒙古自治区", "呼伦贝尔": "内蒙古自治区",
    "银川": "宁夏回族自治区", "中卫": "宁夏回族自治区",
    "拉萨": "西藏自治区", "日喀则": "西藏自治区", "林芝": "西藏自治区",
    "沈阳": "辽宁省", "大连": "辽宁省", "鞍山": "辽宁省", "抚顺": "辽宁省",
    "锦州": "辽宁省", "营口": "辽宁省",
    "长春": "吉林省", "吉林": "吉林省", "延吉": "吉林省",
    "哈尔滨": "黑龙江省", "齐齐哈尔": "黑龙江省", "牡丹江": "黑龙江省",
    "伊春": "黑龙江省", "大庆": "黑龙江省",
}


# ================================================================
# 2. 低层 HTTP
# ================================================================
def _http_text(url: str, params: dict[str, Any] | None = None,
               timeout: int = 12, headers: dict[str, str] | None = None
               ) -> str:
    if params:
        url = f"{url}?{urllib.parse.urlencode(params)}"
    h = {"User-Agent": _UA, "Accept-Language": "zh-CN,zh;q=0.9"}
    if headers:
        h.update(headers)
    req = urllib.request.Request(url, headers=h)
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read().decode("utf-8", "replace")


# ================================================================
# 3. 百度 suggestion —— 三级地理主力解析源
# ================================================================
_BAIDU_SU = "https://map.baidu.com/su"


def _baidu_suggest(word: str, cid: str = "131",
                   limit: int = 12) -> list[dict[str, Any]]:
    """百度地图联想接口。

    实测返回格式（每条一串 ``$`` 分隔）::

        省$市$区县$名称$类型码$uid$

    例如 ``四川省$成都市$$成都市$75$df3970...``
    → province=四川省, city=成都市, district=（空，因为是市本身）

    失败返回空列表（不抛异常 —— 地理解析挂了不该拖垮检索）。
    """
    word = (word or "").strip()
    if not word:
        return []
    try:
        raw = _http_text(_BAIDU_SU, {
            "wd": word, "cid": cid, "type": "0", "pc_ver": "2"}, timeout=10)
    except Exception:       # noqa: BLE001
        return []
    try:
        data = json.loads(raw)
    except (ValueError, TypeError):
        return []
    out: list[dict[str, Any]] = []
    for s in (data.get("s") or []):
        if not isinstance(s, str):
            continue
        parts = s.split("$")
        if len(parts) < 5:
            continue
        province, city, district, name = parts[0], parts[1], parts[2], parts[3]
        uid = parts[5] if len(parts) > 5 else ""
        # ★ 只有当名称本身和查询词相关时才收（联想会带一堆无关的近邻）
        if name and word and word not in name and name not in word:
            continue
        out.append({
            "province": province.strip(),
            "city": city.strip(),
            "county": district.strip(),
            "name": name.strip(),
            "type_code": parts[4],
            "uid": uid,
            "raw": s,
        })
        if len(out) >= limit:
            break
    return out


# ================================================================
# 4. 层级解析
# ================================================================
_ADMIN_SUFFIX = ("特别行政区", "自治区", "省", "市", "区", "县", "旗", "盟")


def normalize_province(name: str) -> str:
    """把用户输入的省份名规范成带后缀的标准写法。"""
    n = (name or "").strip()
    if not n:
        return ""
    if n in PROVINCE_ALIAS:
        return PROVINCE_ALIAS[n]
    for p in PROVINCES:
        if n == p or n == p[:-1]:
            return p
    return n


def normalize_city(name: str) -> str:
    """市名规范化：``成都`` → ``成都市``（除非本来就是直辖市）。"""
    n = (name or "").strip()
    if not n:
        return ""
    n = n.replace("地区", "").replace("盟", "")
    for c in CITIES:
        if n == c or n == c[:-1]:
            return c
    if not n.endswith(("市", "盟", "地区")):
        n += "市"
    return n


def normalize_county(name: str) -> str:
    """区县名规范化：``锦江`` → ``锦江区``；``顺德`` → ``顺德区``。"""
    n = (name or "").strip()
    if not n:
        return ""
    for c in COUNTIES:
        if n == c or n == c[:-1]:
            return c
    return n


def resolve(province: str = "", city: str = "", county: str = ""
            ) -> dict[str, Any]:
    """把「省/市/县」三级输入解析成规范值 + 中心坐标。

    返回::

        {
          "ok": bool,
          "province": "四川省", "city": "成都市", "county": "锦江区",
          "label": "四川省 成都市 锦江区",
          "lat": 30.65, "lng": 104.06,
          "center_source": "OpenStreetMap" | "" ,
          "source_url": "https://...",
          "resolved_by": "baidu" | "static" | "",
          "message": "...",
        }

    ★ 坐标是真的：来自 OpenStreetMap Nominatim 的真实地理结果，
    解析不到就 ``lat/lng = 0`` 且 ``center_source = ""`` —— **不编坐标**。
    """
    p_raw = (province or "").strip()
    c_raw = (city or "").strip()
    d_raw = (county or "").strip()

    out: dict[str, Any] = {
        "ok": False, "province": "", "city": "", "county": "",
        "label": "", "lat": 0.0, "lng": 0.0,
        "center_source": "", "source_url": "", "resolved_by": "",
        "message": "",
    }

    # ---- 1. 优先用百度 suggestion 解析（能同时拿到三级 + 坐标线索）----
    probes: list[str] = []
    if d_raw:
        probes.append(f"{c_raw}{d_raw}" if c_raw else d_raw)
    if c_raw:
        probes.append(c_raw)
    if p_raw:
        probes.append(p_raw)

    for word in probes:
        for row in _baidu_suggest(word):
            got_p = row.get("province") or ""
            got_c = row.get("city") or ""
            got_d = row.get("county") or ""
            # 候选必须和用户输入对得上（省或市命中其一）
            if p_raw and got_p and p_raw not in got_p and got_p not in p_raw:
                continue
            if c_raw and got_c and c_raw not in got_c and got_c not in c_raw:
                continue
            if d_raw and got_d and d_raw not in got_d and got_d not in d_raw:
                continue
            out["province"] = normalize_province(got_p) or normalize_province(p_raw)
            out["city"] = normalize_city(got_c or c_raw)
            out["county"] = normalize_county(got_d or d_raw)
            out["resolved_by"] = "baidu"
            break
        if out["resolved_by"]:
            break

    # ---- 2. 百度没解析出来 → 用静态表补全 ----
    if not out["city"] and c_raw:
        out["city"] = normalize_city(c_raw)
    if not out["province"]:
        out["province"] = normalize_province(p_raw) or CITY_PROVINCE.get(
            (c_raw or "").rstrip("市"), "")
    if not out["county"] and d_raw:
        out["county"] = normalize_county(d_raw)

    if not (out["city"] or out["county"] or out["province"]):
        out["message"] = "没填地名"
        return out

    # ---- 3. 中心坐标（真实地理结果）----
    #    优先级：① 百度地图（浏览器渲染，实测最稳）→ ② OpenStreetMap
    query = out["county"] or out["city"] or out["province"]
    center = _baidu_center(query, out["city"], out["county"])
    if center:
        out["lat"] = center["lat"]
        out["lng"] = center["lng"]
        out["center_source"] = "百度地图"
        out["source_url"] = center.get("url") or ""
    else:
        center = _nominatim_center(query)
        if center:
            out["lat"] = center["lat"]
            out["lng"] = center["lng"]
            out["center_source"] = "OpenStreetMap"
            out["source_url"] = center["url"]
        else:
            out["message"] = "没查到该地区的坐标（只用来做距离过滤，不影响检索）"

    out["label"] = " ".join(x for x in (out["province"], out["city"],
                                        out["county"]) if x)
    out["ok"] = bool(out["city"] or out["county"])
    return out


def _baidu_center(query: str, city: str = "",
                  county: str = "") -> dict[str, Any] | None:
    """百度地图查行政区中心坐标。

    ★ 实测（2026-12-03）：Nominatim 在本机 10s 超时、Photon 连接拒绝，
      百度地图（浏览器渲染）最稳 —— 一次约 7 秒。
    """
    try:
        from . import baidu_map as BM
    except Exception:       # noqa: BLE001
        return None
    # ★ 实测：查「锦江区」这种纯行政区名有时会触发验证码，
    #   查「锦江区 区政府」稳定返回 —— 优先用带后缀的。
    attempts = []
    if county:
        attempts.append(f"{county} 区政府")
    if city:
        attempts.append(f"{city} 人民政府")
    attempts.append(query)
    for q in attempts:
        try:
            rows, _msg = BM.search_baidu_map_pw(q, city=city, county=county,
                                                limit=5)
        except Exception:   # noqa: BLE001
            rows = []
        for r in rows:
            if r.get("lat") and r.get("lng"):
                return {"lat": r["lat"], "lng": r["lng"],
                        "url": r.get("source_url") or "",
                        "name": r.get("name") or query}
    return None


def _nominatim_center(query: str) -> dict[str, Any] | None:
    """OpenStreetMap Nominatim —— 拿行政区中心坐标。

    ★ 实测：Nominatim 在本机偶尔 15s 超时（HTTP 000）。
    所以超时短（8s），失败就返回 None（上层会明确标「没查到坐标」）。
    """
    q = (query or "").strip()
    if not q:
        return None
    try:
        raw = _http_text(
            "https://nominatim.openstreetmap.org/search",
            {"q": q, "format": "jsonv2", "limit": 1, "accept-language": "zh"},
            timeout=8)
    except Exception:       # noqa: BLE001
        return None
    try:
        data = json.loads(raw)
    except (ValueError, TypeError):
        return None
    if not data:
        return None
    r = data[0]
    try:
        lat = float(r.get("lat"))
        lng = float(r.get("lon"))
    except (TypeError, ValueError):
        return None
    return {
        "lat": lat, "lng": lng,
        "url": f"https://www.openstreetmap.org/?mlat={lat}&mlon={lng}"
               f"#map=11/{lat}/{lng}",
        "display_name": str(r.get("display_name") or ""),
    }


# ================================================================
# 5. 联想（三级可输入的下拉建议）
# ================================================================
def suggest(level: str, keyword: str = "", limit: int = 12,
            history: list[str] | None = None) -> list[dict[str, Any]]:
    """按层级给联想候选。

    ``level`` ∈ ``province`` / ``city`` / ``county``。

    返回的每条都有 ``value``（要填进输入框的值）和 ``label``（显示），
    以及 ``source`` —— ``"history"``（用户历史录入过）/ ``"builtin"``（内置常用值）
    / ``"baidu"``（百度实时联想）。
    """
    kw = (keyword or "").strip()
    out: list[dict[str, Any]] = []
    seen: set[str] = set()

    def _add(value: str, source: str, extra: str = "") -> None:
        v = (value or "").strip()
        if not v or v in seen:
            return
        seen.add(v)
        out.append({"value": v, "label": extra or v, "source": source})
        if len(out) >= limit:
            raise StopIteration

    pool_map = {"province": PROVINCES, "city": CITIES, "county": COUNTIES}

    # ① 百度实时联想（用户已经敲了字 → 优先给真实世界的候选）
    #    ★ 排序：先给**行政区本身**（「四川省」「成都市」「锦江区」），
    #      再给 POI（「四川省人民医院」）。
    #      不然用户输入「四川」第一项是个医院 —— 选了就跑偏了。
    if kw:
        try:
            rows = _baidu_suggest(kw, limit=limit * 3)
            admin: list[dict[str, Any]] = []
            pois: list[dict[str, Any]] = []
            for row in rows:
                v = row.get("name") or ""
                if not v:
                    continue
                extra = " ".join(x for x in (row.get("province"),
                                            row.get("city"),
                                            row.get("county")) if x)
                # 行政区判定：名字本身以「省/市/区/县/镇/街道」结尾，
                # 或名字就是查询词本身
                is_admin = bool(re.search(r"(省|市|区|县|镇|街道|盟|旗)$", v)) \
                    or v == kw
                (admin if is_admin else pois).append(
                    {"value": v, "label": extra, "source": "baidu"})
            # ★ 内置常用值里**精确命中/前缀命中**的排最前
            #   （用户输入「四川」→ 先给「四川省」；「陕西」→ 先给「陕西省」）
            pool = pool_map.get(level, [])
            exact = [v for v in pool if v == kw]
            if not exact:
                exact = [v for v in pool if v.startswith(kw)][:3]
            for v in exact:
                try:
                    _add(v, "builtin")
                except StopIteration:
                    return out
            for it in admin + pois:
                try:
                    _add(it["value"], it["source"], it["label"])
                except StopIteration:
                    return out
        except Exception:       # noqa: BLE001
            pass

    # ② 用户历史录入过的（最贴近他常去的地方）
    for h in (history or []):
        try:
            _add(h, "history")
        except StopIteration:
            return out

    # ③ 内置常用值
    pool = pool_map.get(level, [])
    for v in pool:
        if kw and kw not in v:
            continue
        try:
            _add(v, "builtin")
        except StopIteration:
            return out
    if kw:
        # 没匹配到常用值 → 把用户原样输入作为候选（允许手输任意地名）
        try:
            _add(kw, "user")
        except StopIteration:
            pass
    return out


def history_values(level: str = "", limit: int = 30) -> list[str]:
    """从地点库里统计用户实际录入过的省/市/县（按出现次数倒序）。"""
    try:
        from hub import db
    except Exception:       # noqa: BLE001
        return []
    cols = {"province": "province", "city": "city", "county": "county"}
    col = cols.get(level)
    if not col:
        return []
    try:
        rows = db.query(
            f"SELECT {col} v, COUNT(*) n FROM travel_places"
            f" WHERE {col} <> '' GROUP BY {col} ORDER BY n DESC LIMIT ?",
            (limit,))
    except Exception:       # noqa: BLE001
        return []
    return [str(r["v"]) for r in rows]


# ================================================================
# 6. 距离工具
# ================================================================
def haversine(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    import math
    r = 6371.0
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp = math.radians(lat2 - lat1)
    dl = math.radians(lon2 - lon1)
    a = (math.sin(dp / 2) ** 2
         + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2)
    return 2 * r * math.asin(math.sqrt(a))


def geo_label(province: str = "", city: str = "", county: str = "") -> str:
    """省市区县的展示串（空值自动跳过）。"""
    return " ".join(x for x in (province, city, county) if x).strip()


def query_area(province: str = "", city: str = "", county: str = "",
               area: str = "") -> str:
    """拼检索用的地名串。

    ★ 顺序很重要：**县 > 市 > 省**（越细越准）。
    实测搜「成都 餐厅」会返回行政区名「成都市」，
    搜「成都 锦江区 餐厅」才出得来真实店铺。
    """
    bits = [x for x in (county, area, city, province) if x]
    return " ".join(bits)


# ================================================================
# 8. 省 → 市 → 区县 三级级联（真正的下拉选取）
# ================================================================
# ★ 2026-12-04：用户反馈「省、市、区都是输入搜索而不是下拉选取，
#   这就非常麻烦，甚至我输入了省，市，区居然还对不上」。
# → 用本地行政区划库做**级联下拉**，选出来的值天然对得上。
#
# 数据来源：modood/Administrative-divisions-of-China（pcas-code.json）
#   已预处理成 省 → 市 → 区县 三层，存在 data/divisions.json

_DIV_CACHE: dict[str, Any] | None = None


def _divisions() -> dict[str, Any]:
    """加载本地行政区划库（只加载一次）。"""
    global _DIV_CACHE
    if _DIV_CACHE is None:
        import json as _json
        from pathlib import Path as _Path
        f = _Path(__file__).parent / "data" / "divisions.json"
        try:
            _DIV_CACHE = _json.loads(f.read_text(encoding="utf-8"))
        except Exception:                    # noqa: BLE001
            _DIV_CACHE = {}
    return _DIV_CACHE


def list_provinces() -> list[str]:
    """所有省级行政区。"""
    return sorted(_divisions().keys())


def list_cities(province: str = "") -> list[str]:
    """某省下的所有市（直辖市返回自身）。"""
    d = _divisions()
    p = str(province or "").strip()
    if not p:
        return sorted({c["name"] for v in d.values() for c in v})
    # 容错：用户可能只写「广东」
    if p not in d:
        for k in d:
            if k.startswith(p) or p.startswith(k[:2]):
                p = k
                break
    return [c["name"] for c in d.get(p, [])]


def list_counties(city: str = "", province: str = "") -> list[str]:
    """某市下的所有区县。"""
    d = _divisions()
    c = str(city or "").strip()
    if not c:
        return []
    for pname, cities in d.items():
        for item in cities:
            if item["name"] == c:
                return list(item["districts"])
    # 容错：只写市名的一部分
    for pname, cities in d.items():
        for item in cities:
            if item["name"].startswith(c[:2]):
                return list(item["districts"])
    return []


def cascade(level: str, parent: str = "", province: str = "") -> list[dict[str, Any]]:
    """★ 级联下拉的统一入口。

    ``level``:
      - ``province`` → 全部省
      - ``city``     → 某省下的市（``parent`` 传省名）
      - ``county``   → 某市下的区县（``parent`` 传市名，``province`` 传省名）

    返回 ``[{"value": 名称, "label": 名称, "source": "local"}]``
    """
    if level == "province":
        names = list_provinces()
    elif level == "city":
        names = list_cities(parent or province)
    elif level == "county":
        names = list_counties(parent or city, province)
    else:
        names = []
    return [{"value": n, "label": n, "source": "local"} for n in names]


def normalize_admin(province: str = "", city: str = "",
                    county: str = "") -> dict[str, str]:
    """★ 2026-12-04：把用户填的省/市/区**规范化**成库里存在的标准名。

    用户说「我输入了省，市，区居然还对不上」——
    常见原因：写「广东」（缺「省」）、写「顺德」（该是「顺德区」）、
    市级直接写区名（县直管市）。这里统一对齐。
    """
    d = _divisions()
    p = str(province or "").strip()
    c = str(city or "").strip()
    x = str(county or "").strip()

    # ---- 省 ----
    if p:
        if p in d:
            pass
        else:
            hit = ""
            for k in d:
                if k.startswith(p) or p.startswith(k[:2]):
                    hit = k
                    break
            p = hit or p

    # ---- 市 ----
    if c:
        pool = list_cities(p) if p else list_cities("")
        if c not in pool:
            hit = ""
            # ① 「成都」→「成都市」（补后缀）
            for name in pool:
                if name.startswith(c) and len(name) - len(c) <= 3:
                    hit = name
                    break
            # ② 「成都市」写成「成都」以外的形式（去掉后缀再匹配）
            if not hit:
                for name in pool:
                    if c.startswith(name) and len(c) - len(name) <= 3:
                        hit = name
                        break
            # ③ 可能是「县直管市」—— 市名填的其实是区名
            if not hit:
                for name in pool:
                    if c in list_counties(name):
                        hit = name
                        break
            c = hit or c

    # ---- 区县 ----
    if x:
        pool = list_counties(c, p)
        if pool and x not in pool:
            hit = ""
            for name in pool:
                if name.startswith(x) or x.startswith(name[:2]):
                    hit = name
                    break
            x = hit or x

    return {"province": p, "city": c, "county": x}
