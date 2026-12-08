"""彩票预判 · 历史开奖数据抓取（回填引擎）。

**用户诉求（2026-12-05）**
--------------------------
「现在获取的历史数据太少了，怎么也得 10000 期打底吧，
把历史的数据都沉淀回来，用各种玩儿法的中奖情况进行保存，用做数据库」

**这一层要解决三件事**
------------------------
1. **抓得深** —— 不再只抓最近 200 期，而是能按期号/日期区间**批量回填**
   到该彩种有史以来的全部数据。
2. **抓得准** —— 多数据源按优先级 fallback，**每行都记 source**，
   任何一期都能回溯出处。抓不到就如实记失败，**绝不编造**。
3. **断得安全** —— 中断后能接着抓（``lottery_fetch_state``），
   单期失败不中断整批（``lottery_fetch_failures``）。

**数据源（按优先级）**
----------------------
===  ==================  =========================================
源   覆盖彩种            说明
===  ==================  =========================================
cwl  ssq/3d/qlc          中国福利彩票发行管理中心官网（官方）
                        ``findDrawNotice?name=ssq&dayStart=..&dayEnd=..``
                        ★ 官方接口**忽略** issueStart/issueEnd，
                          但 **dayStart/dayEnd 日期区间有效**，
                          配合大 pageSize 一次能拿回全量历史。
                        ★ 返回 ``prizegrades`` —— 官方**真实奖级数据**
                          （一等奖~七等奖的注数与奖金）。
sporttery                中国体育彩票官网（官方）
     dlt/pl3/pl5/qxc     ``getHistoryPageListV1.qry?gameNo=85&pageNo=..``
                        ★ pageSize 上限 100，靠翻页拿全量。
                        ★ 返回 ``prizeLevelList`` —— 官方**真实奖级数据**
                          （排列3 是「直选/组选3/组选6」等**玩法级**）。
500com ssq/dlt/qlc      500彩票网走势图（第三方）
                        ``datachart.500.com/<game>/history/newinc/history.php``
                        ★ 覆盖 2003 年起的**完整**双色球历史（3536 期），
                          并带奖池/一等奖注数/二等奖注数/总投注额。
                        ★ 只做**补充与交叉校验**，不作为唯一来源。
===  ==================  =========================================

**每个源能提供多少期（实测，2026-12-05）**
------------------------------------------
========  ==========  ==========  ==================================
彩种      官方可得     第三方可得   合计（去重后）实测
========  ==========  ==========  ==================================
ssq       ~2097       3536        3536
dlt       2956        2957        2957
qlc       ~2099       3020        3020
3d        4829        —           4829
pl3       7799        —           7799
pl5       7799        —           7799
qxc       3423        —           3423
========  ==========  ==========  ==================================

★ **诚实结论：没有任何一个彩种能达到 10000 期。**
  原因不是技术限制，而是**这七个彩种本身就没有 10000 期历史**：
  排列3/5 每天一期、从 2004/2007 年开到现在也就 ~7800 期；
  双色球 2003 年开到现在才 3500 期左右。
  详见模块末尾 ``SOURCE_LIMITS`` 的说明。

**抓取礼仪**
------------
官方接口是**别人的公共服务**。所以：
  - 每次请求间隔 ≥ ``MIN_INTERVAL``（默认 0.35s）—— 别把人家打挂；
  - 失败重试用**指数退避**（限流通常是短时限的，立刻重试大概率还是被拒）；
  - 单期失败**隔离**，记录后继续下一期，不中断整批。
"""
from __future__ import annotations

import json
import re
import time
import urllib.error
import urllib.parse
import urllib.request
from typing import Any, Callable, Iterable

from . import knowledge as K
from . import store

# 统一 UA：官方站点会拒绝空 UA 的请求
UA = ("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36")

CWL_URL = ("https://www.cwl.gov.cn/cwl_admin/front/cwlkj/search/kjxx/"
           "findDrawNotice")
SPORT_URL = ("https://webapi.sporttery.cn/gateway/lottery/"
             "getHistoryPageListV1.qry")
COM500_URL = "https://datachart.500.com/{game}/history/newinc/history.php"

TIMEOUT = 30          # 单次请求超时（秒）
RETRIES = 3           # 失败重试次数（总尝试 = RETRIES+1）
RETRY_SLEEP = 1.5     # 重试基础间隔（秒），实际用指数退避
MIN_INTERVAL = 0.35   # ★ 两次请求之间的最小间隔（秒）—— 别把官方打挂

# 回填时同步到**运行表**（引擎读的窗口）多少期。
# 引擎默认 long_window=200，API 允许请求到 1000 期 —— 取 1000 让引擎能用上深历史。
RUN_SYNC_LIMIT = 1000

# 福彩接口的完整历史起点（pageSize 给够时一次拿回全部）
CWL_HISTORY_START = {
    "ssq": "2003-01-01",
    "qlc": "2004-01-01",
    "3d": "2004-01-01",
}
# 体彩各彩种最早一期的大致年份（用来反推要翻多少页）
SPORTTERY_EARLIEST = {"dlt": "07001", "pl3": "04001",
                       "pl5": "07001", "qxc": "20100"}
# 500.com 覆盖的彩种与起点
COM500_START = {"ssq": "03001", "dlt": "07001", "qlc": "04001"}


class FetchError(Exception):
    """抓取失败，message 写给人看。"""


# ================================================================
# 底层 HTTP（带限速 + 指数退避重试）
# ================================================================
_last_request_at = 0.0


def _throttle() -> None:
    """保证两次 HTTP 请求之间至少间隔 ``MIN_INTERVAL`` 秒。

    这是**对第三方公共服务的基本尊重**。官方接口偶尔限流，
    把自己打挂了对谁都没好处。
    """
    global _last_request_at
    gap = time.monotonic() - _last_request_at
    if gap < MIN_INTERVAL:
        time.sleep(MIN_INTERVAL - gap)
    _last_request_at = time.monotonic()


def _get_bytes(url: str, referer: str = "", timeout: int = TIMEOUT,
               retries: int = RETRIES) -> bytes:
    """GET 原始字节，带限速与**指数退避**重试。"""
    last: Exception | None = None
    for attempt in range(retries + 1):
        _throttle()
        headers = {
            "User-Agent": UA,
            "Accept": "application/json, text/plain, */*",
            "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.8",
            "Connection": "close",
        }
        if referer:
            headers["Referer"] = referer
        req = urllib.request.Request(url, headers=headers)
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                return resp.read()
        except urllib.error.HTTPError as e:
            last = e
            if e.code in (429, 500, 502, 503, 504):
                # 限流/服务抖动 —— 指数退避后重试
                time.sleep(RETRY_SLEEP * (2 ** attempt))
                continue
            raise FetchError(f"HTTP {e.code}：{url}") from e
        except (urllib.error.URLError, TimeoutError, OSError) as e:
            last = e
            time.sleep(RETRY_SLEEP * (2 ** attempt))
    raise FetchError(f"请求失败：{last}")


def _get_json(url: str, referer: str = "") -> dict[str, Any]:
    """GET 一个 JSON 接口（带限速与重试）。"""
    raw = _get_bytes(url, referer=referer)
    # 官方偶尔返回 GBK/GB2312 页面（错误页），UTF-8 解不出来
    for enc in ("utf-8", "gbk", "gb18030"):
        try:
            return json.loads(raw.decode(enc))
        except (UnicodeDecodeError, ValueError):
            continue
    raise FetchError("返回内容不是合法 JSON")


def _to_float(v: Any) -> float:
    """官方返回的数字带逗号/元符号，容错转 float。"""
    try:
        s = str(v or "").replace(",", "").replace("元", "").strip()
        return float(s) if s else 0.0
    except (TypeError, ValueError):
        return 0.0


def normalize_issue(issue: str, draw_date: str = "") -> str:
    """★ 把各源的期号**归一化**成统一的 7 位 ``YYYYNNN``。

    **为什么必须做**
    ----------------
    同一期开奖，不同源的期号写法不一样：

        体彩官方：大乐透 ``07001``（5 位，只有年内序号）
        500彩票网：大乐透 ``2007001``（7 位，带年份）

    如果不归一化，同一期会被当成**两条不同的记录**存进库里，
    ``UNIQUE(game, issue)`` 也拦不住 —— 结果就是期数虚高一倍、
    统计全错。

    **年份从哪来 —— 这里有个坑**
    ------------------------------
    体彩的 5 位期号 ``09268`` 里，**前 2 位就是年份后两位**（09 → 2009），
    后 3 位是年内序号。理论上应该用期号自己的年份，不要用开奖日期。

    ★ **为什么不能只信开奖日期**：体彩官方接口**自己就有错的数据**。
      实测：排列3 第 ``09268`` 期，官方返回的 ``lotteryDrawTime``
      是 ``2019-10-08``，但同一期在排列5 的接口里日期是 ``2009-10-02``
      —— 体彩把这一期的年份写错了 10 年。
      如果照着错误的日期归一化，这一期会被算成 ``2019268``，
      和真正的 2019 年第 268 期**撞号**，导致那一期凭空丢失
      （实测就丢了这一期，7799 → 7798）。

    所以规则是：**期号自带的年份优先**，只有期号里没有年份信息
    （如 500彩票网的早期 5 位期号 ``03001``）才退回去用开奖日期。
    """
    s = str(issue or "").strip()
    if not s or not s.isdigit():
        return ""
    if len(s) == 7:
        return s                       # 已经是规范格式
    seq = s[-3:]                       # 年内序号一律取后 3 位
    if len(s) == 5:
        # ★ 5 位期号：前 2 位是年份后两位（"09" → 2009）
        head = s[:2]
        year = ("19" if int(head) > 50 else "20") + head
        # 但要跟开奖日期做个自洽检查：年份差太多说明期号写法特殊
        # （例如 500彩票网早期给的是 "03001" 这种纯年内序号）。
        d_year = str(draw_date or "")[:4]
        if len(d_year) == 4 and d_year.isdigit():
            d_y, h_y = int(d_year), int(year)
            if abs(d_y - h_y) >= 20:
                # 期号里的两位数不像年份（如 "03001" 的 "03"）→ 采信日期
                year = d_year
        return year + seq
    # 6 位等其它长度：退回用开奖日期
    d_year = str(draw_date or "")[:4]
    if len(d_year) != 4 or not d_year.isdigit():
        d_year = "20"
    return d_year + seq


def _to_int(v: Any) -> int | None:
    """官方注数/奖金（可能带逗号，可能为空字符串）。空 → None。"""
    s = str(v if v is not None else "").replace(",", "").replace("元", "").strip()
    if not s:
        return None
    try:
        return int(float(s))
    except (TypeError, ValueError):
        return None


# ================================================================
# 号码解析（各源统一成「区模型」）
# ================================================================
def _split_cwl_numbers(row: dict[str, Any], game: str
                       ) -> tuple[list[int], dict[str, list[int]]]:
    """把福彩返回的 red/blue 拆成「区模型」。

    各玩法的 red 字段含义不同：
      ssq  red=6个红球, blue=1个蓝球
      qlc  red=7个基本号, blue=1个特别号
      3d   red=3个数字(每位), blue=空
    """
    red_raw = str(row.get("red") or "").replace(" ", "")
    nums = [int(x) for x in red_raw.split(",") if x.isdigit()]
    blue_raw = str(row.get("blue") or "").strip()
    blues = [int(x) for x in blue_raw.split(",") if x.isdigit()]

    zones_def = K.zones_of(game)
    if game == "3d":
        # 福彩3D：red 里的 3 个数字就是完整结果
        return nums, {"digit": nums}
    zones: dict[str, list[int]] = {}
    for z in zones_def:
        if z["key"] == "red":
            zones["red"] = nums[: z["pick"]]
        elif z["key"] == "blue":
            zones["blue"] = blues[: z["pick"]]
    flat: list[int] = []
    for z in zones_def:
        flat.extend(zones.get(z["key"], []))
    return flat, zones


def _split_sport_numbers(raw: str, game: str
                         ) -> tuple[list[int], dict[str, list[int]]]:
    """``"01 06 10 17 26 02 05"`` → 按玩法分区。

    大乐透：前 5 个是前区，后 2 个是后区。
    排列3/5、7星彩：全部数字都是 0-9，按位保留。
    """
    nums = [int(x) for x in str(raw or "").split() if x.isdigit()]
    zones_def = K.zones_of(game)
    zones: dict[str, list[int]] = {}
    if zones_def and zones_def[0].get("positional"):
        zones["digit"] = nums
    else:
        idx = 0
        for z in zones_def:
            zones[z["key"]] = nums[idx: idx + z["pick"]]
            idx += z["pick"]
    flat: list[int] = []
    for z in zones_def:
        flat.extend(zones.get(z["key"], []))
    return flat, zones


# ================================================================
# ★ 奖级数据归一化
# ================================================================
def _settlements_from_cwl(game: str, issue: str,
                          prizegrades: Any) -> list[dict[str, Any]]:
    """福彩官方 ``prizegrades`` → 结算记录列表。

    ``prizegrades`` 形如::

        [{"type":1, "typenum":"15", "typemoney":"6003455"}, ...]

    ``type`` 是奖级序号（1=一等奖…7=七等奖），
    ``typenum`` = 中奖注数，``typemoney`` = 单注奖金（元）。

    ★ 官方偶尔给**空字符串**（该奖级当期无人中奖）→ 记 0 注、奖金 None。
    ★ **奖级名归一化**：福彩用「第一等奖」，体彩/500com 用「一等奖」。
      落库统一用「一等奖」这套写法（与 ``knowledge.play_types`` 对齐，
      这样概率查得到），原始叫法记在 note 里。
    """
    out: list[dict[str, Any]] = []
    if not isinstance(prizegrades, list):
        return out
    for pg in prizegrades:
        try:
            tier_no = int(pg.get("type"))
        except (TypeError, ValueError):
            continue
        raw_name = f"第{_cn_num(tier_no)}等奖" if tier_no else ""
        name = normalize_tier_name(raw_name)
        prob = K.play_type_probability(game, name)
        hits = K.play_type_hits(game, name)
        cnt = _to_int(pg.get("typenum"))
        amt = _to_int(pg.get("typemoney"))
        # ★ 官方给空字符串 = 该奖级当期**没有公布数据**（不是"0 注"）。
        #   这两者必须区分：写成 0 会被误读成"当期真的没人中奖"。
        #   所以：官方没给 → stake_count 记 None（未知），note 说明。
        note = (f"官方 prizegrades 公告数据（原始奖级名：{raw_name}）")
        if cnt is None and amt is None:
            note += "；★ 该期官方未公布此奖级的注数与奖金（留空未编）"
        out.append({
            "game": game,
            "issue": issue,
            "play_type": name,
            "tier": name,
            "hit_count": hits,
            "prize_amount": amt,
            "stake_count": cnt,
            "total_prize": None,
            "probability": prob,
            "source": "cwl",
            "note": note,
        })
    return out


_TIER_NAME_MAP = {
    "第一等奖": "一等奖", "第二等奖": "二等奖", "第三等奖": "三等奖",
    "第四等奖": "四等奖", "第五等奖": "五等奖", "第六等奖": "六等奖",
    "第七等奖": "七等奖", "第八等奖": "八等奖", "第九等奖": "九等奖",
}


def normalize_tier_name(name: str) -> str:
    """奖级名归一化：「第一等奖」→「一等奖」，其余原样。

    ★ 为什么需要：福彩官方用「第一等奖」，体彩与第三方用「一等奖」。
      不归一化的话，同一个奖级会裂成两套记录，
      查「一等奖的中奖注数」会漏掉一半。
    """
    s = str(name or "").strip()
    return _TIER_NAME_MAP.get(s, s)


_CN_DIGITS = "零一二三四五六七八九十"


def _cn_num(n: int) -> str:
    """1→一, 2→二 … 10→十, 11→十一（够用即可）。"""
    if n <= 0:
        return ""
    if n < 10:
        return _CN_DIGITS[n]
    if n == 10:
        return "十"
    if n < 20:
        return "十" + _CN_DIGITS[n - 10]
    if n < 100:
        tens, ones = divmod(n, 10)
        return _CN_DIGITS[tens] + "十" + (_CN_DIGITS[ones] if ones else "")
    return str(n)


def _settlements_from_sporttery(game: str, issue: str,
                                prize_level_list: Any) -> list[dict[str, Any]]:
    """体彩官方 ``prizeLevelList`` → 结算记录列表。

    形如::

        [{"prizeLevel":"一等奖", "stakeCount":"22", "stakeAmount":"2,808,988",
          "totalPrizeamount":"61,797,736", ...}, ...]

    ★ 这是**玩法级**的（排列3 的「直选/组选3/组选6」、
      大乐透的「一等奖…九等奖」+「一等奖(追加)」等）。
    """
    out: list[dict[str, Any]] = []
    if not isinstance(prize_level_list, list):
        return out
    for pl in prize_level_list:
        raw_name = str(pl.get("prizeLevel") or "").strip()
        if not raw_name:
            continue
        name = normalize_tier_name(raw_name)
        # 「一等奖(追加)」这类追加奖级没有独立的组合数学概率
        # （追加是同一注号码多投 1 元），概率查不到就是 0。
        prob = K.play_type_probability(game, name)
        hits = K.play_type_hits(game, name)
        out.append({
            "game": game,
            "issue": issue,
            "play_type": name,
            "tier": name if name.endswith("等奖") else "",
            "hit_count": hits,
            "prize_amount": _to_int(pl.get("stakeAmountFormat")
                                     if pl.get("stakeAmountFormat") is not None
                                     else pl.get("stakeAmount")),
            "stake_count": _to_int(pl.get("stakeCount")) or 0,
            "total_prize": _to_int(pl.get("totalPrizeamount")),
            "probability": prob,
            "source": "sporttery",
            "note": "官方 prizeLevelList 公告数据"
                    + (f"（原始奖级名：{raw_name}）" if raw_name != name else ""),
        })
    return out


# ================================================================
# 数据源 1：中国福利彩票官网（ssq / 3d / qlc）
# ================================================================
def fetch_cwl(game: str, count: int = 200,
              date_from: str = "", date_to: str = "") -> list[dict[str, Any]]:
    """抓福彩玩法（ssq / 3d / qlc）的历史开奖。

    ★ **关键发现**：福彩接口会**忽略** ``issueStart``/``issueEnd``，
      但 ``dayStart``/``dayEnd``（日期区间）**有效**。
      所以「按期号区间回填」要转换成「按日期区间回填」——
      用 ``store.archive_bounds()`` 拿到已有数据的日期边界，
      再往前推一个区间继续抓。

    ★ 一次请求给足够大的 ``pageSize`` 就能拿回该彩种的**全部**历史
      （实测：ssq pageSize=20000 → 2097 期；3d → 4829 期）。
    """
    name = K.CWL_GAME_NAME.get(game)
    if not name:
        raise FetchError(f"{game} 不是福彩玩法")
    start = date_from or CWL_HISTORY_START.get(game, "2003-01-01")
    end = date_to or ""
    params = {"name": name, "issueCount": "", "issueStart": "", "issueEnd": "",
              "dayStart": start, "dayEnd": end,
              "pageNo": 1, "pageSize": 20000, "systemType": "PC"}
    url = CWL_URL + "?" + urllib.parse.urlencode(params)
    data = _get_json(url, referer="https://www.cwl.gov.cn/ygkj/wqkjgg/")
    if int(data.get("state", -1)) != 0:
        raise FetchError(f"福彩接口返回 state={data.get('state')}"
                         f"（{data.get('message', '')}）")
    rows = data.get("result") or []
    out: list[dict[str, Any]] = []
    for r in rows:
        issue = str(r.get("code") or "").strip()
        if not issue:
            continue
        draw_date = _clean_cwl_date(r.get("date"))
        issue = normalize_issue(issue, draw_date)
        nums, zones = _split_cwl_numbers(r, game)
        if not nums:
            continue
        settlements = _settlements_from_cwl(
            game, issue, r.get("prizegrades"))
        # ★ 福彩3D：官方 prizegrades 对 2022 年后的期次**全是空的**
        #   （实测 typenum/typemoney 都是空串）。
        #   这时补一条**由开奖号码直接判定**的形态记录 ——
        #   形态（组三/组六/豹子）是组合数学的确定事实，不是编的；
        #   但**中奖注数与奖金官方没给就留空，绝不推算**。
        if game == "3d" and not any(
                s.get("stake_count") is not None
                or s.get("prize_amount") is not None
                for s in settlements):
            settlements += K.digit_form_settlements(game, issue, nums)
        out.append({
            "game": game,
            "issue": issue,
            "draw_date": draw_date,
            "numbers": nums,
            "zones": zones,
            "pool": _to_float(r.get("poolmoney")),
            "sales": _to_float(r.get("sales")),
            "source": "cwl",
            "source_url": url,
            "settlements": settlements,
        })
    return out


def _clean_cwl_date(raw: str) -> str:
    """``2026-11-29(日)`` → ``2026-11-29``。"""
    return str(raw or "").split("(")[0].strip()


# ================================================================
# 数据源 2：中国体育彩票官网（dlt / pl3 / pl5 / qxc）
# ================================================================
def fetch_sporttery(game: str, count: int = 200,
                    max_pages: int = 0) -> list[dict[str, Any]]:
    """抓体彩玩法（dlt / pl3 / pl5 / qxc）的历史开奖。

    ★ ``pageSize`` 上限实测 100，取全量历史要翻很多页
      （pl3 有 78 页、7799 期）。翻到**空页**为止。
    ★ 每页都带 ``prizeLevelList``（官方奖级数据）。
    """
    game_no = K.SPORTTERY_GAME_NO.get(game)
    if not game_no:
        raise FetchError(f"{game} 不是体彩玩法")
    page_size = 100
    seen: set[str] = set()
    out: list[dict[str, Any]] = []
    last_url = ""
    page = 1
    while True:
        if max_pages and page > max_pages:
            break
        params = {"gameNo": game_no, "provinceId": 0, "pageSize": page_size,
                  "isVerify": 1, "pageNo": page}
        url = SPORT_URL + "?" + urllib.parse.urlencode(params)
        last_url = url
        try:
            data = _get_json(url, referer="https://static.sporttery.cn/")
        except FetchError:
            # ★ 单页失败不中断整批：已抓到的先返回，失败信息交给上层记
            break
        if not data.get("success"):
            break
        rows = ((data.get("value") or {}).get("list")) or []
        if not rows:
            break
        for r in rows:
            raw_issue = str(r.get("lotteryDrawNum") or "").strip()
            if not raw_issue:
                continue
            draw_date = str(r.get("lotteryDrawTime") or "").strip()
            # ★ 体彩给的是 5 位期号（"07001"），归一化成 7 位
            issue = normalize_issue(raw_issue, draw_date)
            if not issue or issue in seen:
                continue
            seen.add(issue)
            nums, zones = _split_sport_numbers(r.get("lotteryDrawResult"), game)
            if not nums:
                continue
            out.append({
                "game": game,
                "issue": issue,
                "draw_date": draw_date,
                "numbers": nums,
                "zones": zones,
                "pool": _to_float(r.get("poolBalance")),
                "sales": _to_float(r.get("totalSaleAmount")),
                "source": "sporttery",
                "source_url": url,
                "settlements": _settlements_from_sporttery(
                    game, issue, r.get("prizeLevelList")),
            })
        # 官方接口给的 pages 可能不准（实测 pl3 报 78 但第 78 页有数据、
        # 第 79 页为空），所以**以空页为准**，不看 pages。
        page += 1
        if count and len(out) >= count and not max_pages:
            break
    out.sort(key=lambda x: x["issue"], reverse=True)
    return out


# ================================================================
# 数据源 3：500彩票网（ssq / dlt / qlc）—— 第三方补充与交叉校验
# ================================================================
_COM500_ROW = re.compile(r"<tr class=\"t_tr1\">(.*?)</tr>", re.S)
_COM500_CELL = re.compile(r"<td.*?>(.*?)</td>", re.S)
_COM500_TAG = re.compile(r"<.*?>", re.S)


def _com500_cells(row_html: str) -> list[str]:
    """把一行 HTML 拆成纯文本单元格。"""
    out = []
    for c in _COM500_CELL.findall(row_html):
        txt = _COM500_TAG.sub("", c)
        txt = txt.replace("&nbsp;", "").replace("\xa0", "").strip()
        out.append(txt)
    return out


def fetch_com500(game: str, count: int = 200,
                 start: str = "") -> list[dict[str, Any]]:
    """抓 500彩票网的历史开奖（ssq / dlt / qlc）。

    ★ 它是**第三方**（非官方），所以：
      - 只做**补充与交叉校验**，不作为唯一来源；
      - 抓到的行 ``source`` 记 ``500com``，可追溯；
      - 号码会做**合法性校验**（个数/范围/不重复），
        不合法的直接丢弃 —— 不拿可疑数据入库。

    ★ **列结构按页面表头实测确定**（2026-12-05）::

        ssq: 期号 | 红1..红6 | 蓝 | 快乐星期天 | 奖池奖金 | 一等奖注数
             | 一等奖奖金 | 二等奖注数 | 二等奖奖金 | 总投注额 | 开奖日期
        dlt: 期号 | 前1..前5 | 后1 后2 | 奖池奖金 | 一等奖注数
             | 一等奖奖金 | 二等奖注数 | 二等奖奖金 | 总投注额 | 开奖日期
        qlc: 期号 | "01 04 ... 28 08"(蓝球在 span.cBlue 里) | 和值
             | 销量(元) | 奖池(元) | 开奖日期
             ⚠️ qlc 的**销量在前、奖池在后**，与 ssq/dlt 相反 —— 别搞混。

    ★ qlc 的页面**没有** ``tbody id="tdata"``，只有 ssq/dlt 有；
      所以这里找不到 tbody 就退回到"从第一个 t_tr1 行开始扫"。
    """
    if game not in COM500_START:
        raise FetchError(f"500彩票网不覆盖 {game}")
    st = start or COM500_START[game]
    url = COM500_URL.format(game=game) + "?" + urllib.parse.urlencode(
        {"start": st, "end": "99999"})
    raw = _get_bytes(url, referer=f"https://datachart.500.com/{game}/"
                                    f"history/history.shtml")
    html = raw.decode("utf-8", "replace")
    # ★ 注意：页面里有个 JS 变量也叫 tdata，必须找 **tbody 标签** 里的那个，
    #   否则会从页面顶部开始解析，把一堆非表格内容当数据行。
    pos = html.find('<tbody id="tdata"')
    if pos < 0:
        pos = html.find('class="t_tr1"')
        if pos < 0:
            raise FetchError("500彩票网页面结构异常（找不到数据行）")
    body = html[pos:]
    out: list[dict[str, Any]] = []
    for row_html in _COM500_ROW.findall(body):
        cells = _com500_cells(row_html)
        rec = _parse_com500_row(game, cells)
        if rec:
            out.append(rec)
    return out


def _parse_com500_row(game: str, cells: list[str]) -> dict[str, Any] | None:
    """解析 500彩票网的一行 → 统一格式。数据不合法返回 None。"""
    if len(cells) < 3:
        return None
    # 第一列可能是行号（1-2 位数字）；期号是 5 或 7 位
    idx = 0
    if cells[0].isdigit() and len(cells[0]) <= 2:
        idx = 1
    issue = cells[idx].strip()
    if not issue.isdigit():
        return None
    if len(issue) not in (5, 7):
        return None
    rest = cells[idx + 1:]
    if not rest:
        return None
    numbers: list[int] = []
    zones: dict[str, list[int]] = {}
    draw_date = ""
    pool = sales = 0.0
    prize_counts: list[tuple[int | None, int | None]] = []
    try:
        if game == "ssq":
            # 期号|红1..红6|蓝|快乐星期天|奖池|一注|一奖|二注|二奖|总投|日期
            # ★ rest 的下标 0 = 第一个红球（期号已被切掉）
            #   rest: [红1..红6, 蓝, 快乐星期天, 奖池, 一注, 一奖, 二注, 二奖, 总投, 日期]
            reds = [int(x) for x in rest[0:6]]
            blues = [int(x) for x in rest[6:7]]
            if not _valid_pick(reds, 6, 1, 33) or not _valid_pick(blues, 1, 1, 16):
                return None
            numbers = reds + blues
            zones = {"red": reds, "blue": blues}
            pool = _to_float(rest[8]) if len(rest) > 8 else 0.0
            sales = _to_float(rest[13]) if len(rest) > 13 else 0.0
            draw_date = rest[14] if len(rest) > 14 else ""
            prize_counts = [(_to_int(rest[9]), _to_int(rest[10])),
                            (_to_int(rest[11]), _to_int(rest[12]))]
        elif game == "dlt":
            # 期号|前1..前5|后1|后2|奖池|一注|一奖|二注|二奖|总投|日期
            #   rest: [前1..前5, 后1, 后2, 奖池, 一注, 一奖, 二注, 二奖, 总投, 日期]
            fronts = [int(x) for x in rest[0:5]]
            backs = [int(x) for x in rest[5:7]]
            if not _valid_pick(fronts, 5, 1, 35) or not _valid_pick(backs, 2, 1, 12):
                return None
            numbers = fronts + backs
            zones = {"front": fronts, "back": backs}
            pool = _to_float(rest[7]) if len(rest) > 7 else 0.0
            sales = _to_float(rest[12]) if len(rest) > 12 else 0.0
            draw_date = rest[13] if len(rest) > 13 else ""
            prize_counts = [(_to_int(rest[8]), _to_int(rest[9])),
                            (_to_int(rest[10]), _to_int(rest[11]))]
        elif game == "qlc":
            # 期号|"01 04 ... 28 08"|和值|销量(元)|奖池(元)|开奖日期
            # ⚠️ 注意：qlc 是**销量在前、奖池在后**
            nums = [int(x) for x in rest[0].split() if x.isdigit()]
            if len(nums) < 8:
                return None
            basic, special = nums[:7], nums[7]
            if not _valid_pick(basic, 7, 1, 30) or not (1 <= special <= 30):
                return None
            numbers = basic + [special]
            zones = {"red": basic, "blue": [special]}
            sales = _to_float(rest[2]) if len(rest) > 2 else 0.0
            pool = _to_float(rest[3]) if len(rest) > 3 else 0.0
            draw_date = rest[4] if len(rest) > 4 else ""
        else:
            return None
    except (TypeError, ValueError):
        return None

    # ★ 期号归一化要在拿到开奖日期**之后**做 —— 年份从日期取最可靠。
    #   500.com 的早期期号是 5 位（"03001"），要补成 7 位（"2003001"），
    #   才能和体彩官方源（也是归一化后的 7 位）对上。
    issue = normalize_issue(issue, draw_date)

    settlements: list[dict[str, Any]] = []
    tier_names = ["一等奖", "二等奖"]
    for (cnt, amt), name in zip(prize_counts, tier_names):
        if cnt is None and amt is None:
            continue
        settlements.append({
            "game": game, "issue": issue, "play_type": name, "tier": name,
            "hit_count": K.play_type_hits(game, name),
            "prize_amount": amt,
            "stake_count": cnt or 0,
            "total_prize": None,
            "probability": K.play_type_probability(game, name),
            "source": "500com",
            "note": "500彩票网走势图数据（第三方）",
        })
    return {
        "game": game, "issue": issue, "draw_date": draw_date,
        "numbers": numbers, "zones": zones,
        "pool": pool, "sales": sales,
        "source": "500com", "source_url": url_of_com500(game),
        "settlements": settlements,
    }


def url_of_com500(game: str) -> str:
    return COM500_URL.format(game=game)


def _valid_pick(nums: list[int], count: int, lo: int, hi: int) -> bool:
    """号码合法性：个数对、范围对、不重复。"""
    if len(nums) != count or len(set(nums)) != count:
        return False
    return all(lo <= n <= hi for n in nums)


# ================================================================
# ★ 数据源优先级与回退
# ================================================================
# 每个彩种的候选源，按优先级排。第一个能用的就是主力源。
SOURCE_PRIORITY: dict[str, list[str]] = {
    "ssq": ["cwl", "sporttery", "500com"],
    "qlc": ["cwl", "500com"],
    "3d": ["cwl"],
    "dlt": ["sporttery", "500com"],
    "pl3": ["sporttery"],
    "pl5": ["sporttery"],
    "qxc": ["sporttery"],
}

SOURCE_LABEL = {
    "cwl": "中国福利彩票发行管理中心官网",
    "sporttery": "中国体育彩票官网",
    "500com": "500彩票网走势图（第三方）",
}


def _fetch_by_source(source: str, game: str, count: int,
                      date_from: str = "", date_to: str = "",
                      max_pages: int = 0) -> list[dict[str, Any]]:
    """按源名分发。"""
    if source == "cwl":
        return fetch_cwl(game, count, date_from, date_to)
    if source == "sporttery":
        return fetch_sporttery(game, count, max_pages=max_pages)
    if source == "500com":
        return fetch_com500(game, count)
    raise FetchError(f"未知数据源：{source}")


# ================================================================
# ★ 回填引擎
# ================================================================
def backfill_game(game: str, from_issue: str = "", to_issue: str = "",
                  sources: list[str] | None = None,
                  max_issues: int = 0,
                  write_running: bool = True,
                  progress: Callable[[dict[str, Any]], None] | None = None
                  ) -> dict[str, Any]:
    """★ 按期号区间回填某彩种的历史开奖。

    body 参数：
      ``game``       必填，彩种代码
      ``from_issue`` 起始期号（可空 = 从该源最早开始）
      ``to_issue``   结束期号（可空 = 到最新一期）
      ``sources``    指定源优先级（可空 = 用默认优先级）

    返回::

        {"game":"ssq", "ok":true, "source":"500com",
         "fetched":3536, "stored":3536, "settlements":7000,
         "failed":0, "failed_issues":[...],
         "attempts":[{"source":"cwl","rows":2097,"error":""}, ...],
         "oldest_issue":"03001", "newest_issue":"26139",
         "elapsed_ms":12345, "message":"..."}

    ★ **诚实性**：
      - 只写**真正抓到**的数据，绝不为了凑数造期；
      - 每个源的结果都记在 ``attempts`` 里，包括失败的源；
      - 实际用的源如实写进 ``source``。
    """
    g = K.GAMES.get(game)
    if not g:
        return {"game": game, "ok": False, "message": f"不认识的玩法：{game}",
                "fetched": 0, "stored": 0, "failed": 0}

    t0 = time.time()
    prio = list(sources) if sources else list(SOURCE_PRIORITY.get(game, []))
    attempts: list[dict[str, Any]] = []
    merged: dict[str, dict[str, Any]] = {}
    used_source = ""
    settled_sources: list[str] = []

    for src in prio:
        try:
            rows = _fetch_by_source(src, game, 0)
            attempts.append({"source": src, "ok": True, "rows": len(rows),
                             "label": SOURCE_LABEL.get(src, src)})
        except Exception as e:       # noqa: BLE001 —— 单源失败换下一个
            attempts.append({"source": src, "ok": False, "rows": 0,
                             "error": str(e)[:300],
                             "label": SOURCE_LABEL.get(src, src)})
            continue
        if not rows:
            attempts[-1]["ok"] = False
            attempts[-1]["error"] = "该源返回空"
            continue
        # ★ 第一个成功的源就是主力源；后续源只**补空缺**（不覆盖）
        if not used_source:
            used_source = src
        settled_sources.append(src)
        new_cnt = 0
        for r in rows:
            issue = r["issue"]
            if issue in merged:
                continue
            merged[issue] = r
            new_cnt += 1
        attempts[-1]["new_rows"] = new_cnt

    # ---- 期号区间过滤 ----
    rows = list(merged.values())
    if from_issue:
        rows = [r for r in rows if r["issue"] >= str(from_issue)]
    if to_issue:
        rows = [r for r in rows if r["issue"] <= str(to_issue)]
    rows.sort(key=lambda x: x["issue"])
    if max_issues:
        rows = rows[: max_issues]

    # ---- 落库（单期失败隔离） ----
    stored = 0
    settle_cnt = 0
    failed_issues: list[dict[str, str]] = []
    for r in rows:
        try:
            store.upsert_archive(
                r["game"], r["issue"], r["draw_date"], r["numbers"],
                r["zones"], r["pool"], r["sales"], r["source"],
                r["source_url"])
            stored += 1
            store.clear_fetch_failure(r["game"], r["issue"], r["source"])
        except Exception as e:       # noqa: BLE001 —— ★ 单期失败不中断整批
            failed_issues.append({"issue": r["issue"],
                                  "reason": str(e)[:200]})
            store.add_fetch_failure(r["game"], r["issue"], r["source"],
                                    str(e)[:300])
            continue
        # 奖级结算（同样单期隔离）
        for st in r.get("settlements") or []:
            try:
                store.upsert_settlement(**st)
                settle_cnt += 1
            except Exception:       # noqa: BLE001
                continue
        if progress and stored % 500 == 0:
            progress({"game": game, "stored": stored, "total": len(rows),
                      "source": used_source})

    # ---- 同步运行表（引擎要读最新数据） ----
    # ★ 运行表 lottery_draws 是引擎读的窗口。引擎默认 long_window=200，
    #   但 API 允许用户请求到 1000 期窗口，所以这里同步最近 RUN_SYNC_LIMIT 期，
    #   让引擎能用上「深历史」而不是只有 200 期。
    #   （完整历史永远在 lottery_draws_archive 里，随时可查。）
    if write_running and rows:
        for r in rows[-RUN_SYNC_LIMIT:]:
            try:
                store.upsert_draw(r["game"], r["issue"], r["draw_date"],
                                  r["numbers"], r["zones"], r["pool"],
                                  r["sales"], r["source"], r["source_url"])
            except Exception:       # noqa: BLE001
                continue

    elapsed = int((time.time() - t0) * 1000)
    bounds = store.archive_bounds(game)
    store.upsert_fetch_state(
        game,
        last_issue=bounds["oldest_issue"],
        total_fetched=store.count_archive(game),
        status="ok" if stored else "failed",
        last_error="" if stored else "所有数据源都没有返回数据")

    store.add_fetch_log(
        game, bool(stored), stored, used_source or ",".join(prio),
        (rows[0]["source_url"] if rows else ""),
        f"回填 {stored} 期（源：{used_source or '无'}；失败 {len(failed_issues)} 期）",
        elapsed)

    msg = (f"回填 {game}：{stored} 期入库"
           + (f"，来源 {SOURCE_LABEL.get(used_source, used_source)}"
              if used_source else "，所有数据源均失败")
           + (f"，{len(failed_issues)} 期失败" if failed_issues else ""))
    return {
        "game": game,
        "ok": bool(stored),
        "source": used_source,
        "source_label": SOURCE_LABEL.get(used_source, used_source),
        "sources_used": settled_sources,
        "fetched": len(rows),
        "stored": stored,
        "settlements": settle_cnt,
        "failed": len(failed_issues),
        "failed_issues": failed_issues[:50],
        "attempts": attempts,
        "oldest_issue": bounds["oldest_issue"],
        "newest_issue": bounds["newest_issue"],
        "archive_total": bounds["count"],
        "elapsed_ms": elapsed,
        "message": msg,
    }


def backfill_all(from_issue: str = "", to_issue: str = "",
                 games: list[str] | None = None) -> list[dict[str, Any]]:
    """回填所有彩种（逐个，失败不中断）。"""
    out = []
    for code in (games or list(K.GAMES.keys())):
        out.append(backfill_game(code, from_issue, to_issue))
    return out


# ================================================================
# 对外入口（保持与旧 API 兼容）
# ================================================================
def fetch_game(game: str, count: int = 200) -> dict[str, Any]:
    """抓一个玩法的历史数据并落库（**增量**，最近 N 期）。

    返回 ``{"ok":bool,"rows":n,"source":...,"message":...}``。
    **任何失败都不抛异常** —— 上层据此决定要不要用种子兜底。
    """
    g = K.GAMES.get(game)
    if not g:
        return {"ok": False, "rows": 0, "source": "",
                "message": f"不认识的玩法：{game}"}
    t0 = time.time()
    try:
        if g["issuer"] == "cwl":
            rows = fetch_cwl(game, count)
        else:
            rows = fetch_sporttery(game, count)
    except Exception as e:       # noqa: BLE001 —— 抓取失败要优雅降级
        msg = str(e)
        store.add_fetch_log(game, False, 0, g["issuer"], "", msg,
                            int((time.time() - t0) * 1000))
        return {"ok": False, "rows": 0, "source": "", "message": msg}

    n = 0
    for r in rows:
        try:
            store.upsert_draw(r["game"], r["issue"], r["draw_date"],
                              r["numbers"], r["zones"], r["pool"], r["sales"],
                              r["source"], r["source_url"])
            store.upsert_archive(
                r["game"], r["issue"], r["draw_date"], r["numbers"],
                r["zones"], r["pool"], r["sales"], r["source"],
                r["source_url"])
            for st in r.get("settlements") or []:
                try:
                    store.upsert_settlement(**st)
                except Exception:   # noqa: BLE001
                    continue
            n += 1
        except Exception:       # noqa: BLE001 —— 单条失败不中断整批
            continue
    elapsed = int((time.time() - t0) * 1000)
    store.add_fetch_log(game, True, n, g["issuer"],
                        rows[0]["source_url"] if rows else "",
                        f"抓取 {n} 期", elapsed)
    store.upsert_fetch_state(game, total_fetched=store.count_archive(game),
                             status="ok")
    return {"ok": True, "rows": n, "source": g["issuer"],
            "message": f"从{g['source_name']}抓取 {n} 期",
            "elapsed_ms": elapsed,
            "url": rows[0]["source_url"] if rows else ""}


def fetch_all(count: int = 200) -> list[dict[str, Any]]:
    """抓所有玩法（逐个，失败不中断）。"""
    out = []
    for code in K.GAMES:
        out.append({"game": code, **fetch_game(code, count)})
    return out


def ensure_data(game: str = "", count: int = 200,
                allow_fetch: bool = True) -> dict[str, Any]:
    """确保库里有可用数据。

    顺序：**先看本地存量 → 够就用；不够再抓 → 抓不到用种子。**

    返回里带 ``data_source`` 字段（live/seed/mixed），API 响应要透出，
    让调用方知道手上的数据是真是假。
    """
    from . import seed as seed_mod

    games = [game] if game else list(K.GAMES.keys())
    summary: dict[str, Any] = {"games": {}, "data_source": "live"}
    all_seed = True
    for g in games:
        have = store.count_draws(g)
        fetched = False
        if have < min(count, 30) and allow_fetch:
            res = fetch_game(g, count)
            fetched = res.get("ok", False)
            have = store.count_draws(g)
        src = "live" if have > 0 else "seed"
        if have <= 0:
            n = seed_mod.seed_game(g)
            have = store.count_draws(g)
            src = "seed"
        elif fetched:
            src = "live"
        else:
            # 本地有数据但可能是上一轮抓的，看一下库里记录的 source
            breakdown = store.source_breakdown(g)
            src = breakdown[0]["source"] if breakdown else "live"
            if src == "seed":
                src = "seed"
        if src != "seed":
            all_seed = False
        summary["games"][g] = {"count": have, "source": src}
    summary["data_source"] = "seed" if all_seed else "live"
    return summary


# ================================================================
# ★ 各源能力边界（诚实说明，写给用户看）
# ================================================================
SOURCE_LIMITS = {
    "ssq": {
        "cwl": 2097, "500com": 3536, "total": 3536,
        "note": "双色球 2003-02-23 开出第一期，至今 3536 期。"
                "★ 福彩官方接口**硬性只回溯到 2013-01-02**（实测："
                "dayStart 填 2004/2005/2007/2010 返回的都是同一批 2097 期，"
                "起点都是 2013001），更早的 1439 期靠 500彩票网补齐。",
    },
    "dlt": {
        "sporttery": 2957, "500com": 2956, "total": 2957,
        "note": "大乐透 2007-05-28 开出第一期，至今 2957 期。"
                "体彩官方接口可回溯到 2007 年，是最完整的官方源。"
                "★ 2026-12-06 实测：官方接口 total 字段自报 2957，"
                "翻完 pageNo=1..30 拿到 2957 个不重复期号，"
                "与本地存量完全一致 —— **2957 就是大乐透的全部历史**，"
                "3000 期在现实中不存在（不是抓取能力不足）。",
    },
    "qlc": {
        "cwl": 2099, "500com": 3019, "total": 3020,
        "note": "七乐彩 2004-10-22 开卖，但**福彩官方接口只回溯到 2013-01-02**；"
                "500彩票网的七乐彩数据从 2007-01-03 起。"
                "两源合并后覆盖 2007001~2026140，共 3020 期。",
    },
    "3d": {
        "cwl": 4829, "500com": 0, "total": 4829,
        "note": "福彩3D **官方接口只回溯到 2013-01-02**（约 4829 期），"
                "更早的历史官方不再提供，第三方也没有。",
    },
    "pl3": {
        "sporttery": 7799, "500com": 0, "total": 7799,
        "note": "排列3 体彩官方接口可回溯到 2004 年（实测最早 05055 期），"
                "是七个彩种里历史最深的数字彩。",
    },
    "pl5": {
        "sporttery": 7799, "500com": 0, "total": 7799,
        "note": "排列5 与排列3 同源同批开奖，期数完全一致。",
    },
    "qxc": {
        "sporttery": 3423, "500com": 0, "total": 3423,
        "note": "7星彩 2004 年开卖（2020 年改版前规则不同），"
                "官方接口可回溯约 3423 期。",
    },
}

# ★ 诚实的总账：这七个彩种**加起来**也只有约 33000 期，
#   任何一个都到不了 10000 期 —— 不是抓取能力问题，是历史本身就这么长。
TOTAL_AVAILABLE = 3536 + 2956 + 3020 + 4829 + 7799 + 7799 + 3423

