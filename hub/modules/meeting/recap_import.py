"""会议录音模块 · 外部纪要导入（微信输入法 / 微信读书 纪要分享链接）。

背景
----
用户手上的会议纪要不一定来自本模块的录音。比如微信输入法/微信读书的
「录音纪要」分享出来的是一个链接：

    https://r.qq.com/wetype/voicerecorder?share_token=shr-xxxx

这个模块负责把这类链接**抓回来 → 解析成结构化纪要 → 落进本模块的纪要库**，
落盘格式与本地录音生成的纪要完全一致（`纪要/<base>.html/.md/.txt` + `_meta/<base>.data.json`），
因此导入后可以在纪要库里看到、能换 10 种风格重渲染、能导出。

接口（微信侧）
--------------
1) 分享页（拿元信息）
       GET https://r.qq.com/wetype/voicerecorder?share_token=<TOKEN>
   → Nuxt 页面，HTML 里有 `window.__NUXT__=(function(a,b,c,d){...})(...)`。
   ★ 这个 `__NUXT__` 是 **IIFE 形式**（不是纯 JSON），必须用 node 求值后再读 JSON。

2) 纪要正文（★ 真正的内容）
       GET https://r.qq.com/wetype/api/getVoiceRecorderFrame?share_token=<TOKEN>
       Referer: https://r.qq.com/wetype/voicerecorder?share_token=<TOKEN>
   → 返回一段 HTML 片段（含完整纪要正文），是**视觉稿**（div/span + class），
     所以解析必须看 HTML 结构，只 strip 标签会丢层级。

诚实声明
--------
解析是**规则匹配**，不是语义理解：
  · 能识别出来的（待办 / 决策 / 时间节点 / 责任人 / 指标）会填进结构化字段；
  · 识别不出来的内容**原样保留**在 `text` 与 `sections` 里，不猜、不编。
  · 每条结构化条目都带 `source` 字段标明它来自哪条原文，
    UI 上也能看出哪些是"识别出来的"、哪些是"原文保留"。
"""
from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request
from html.parser import HTMLParser
from typing import Any

# ---------------------------------------------------------------------------
# 常量
# ---------------------------------------------------------------------------
WECHAT_HOSTS = ("r.qq.com", "wetype.weixin.qq.com")
SHARE_PAGE = "https://r.qq.com/wetype/voicerecorder"
FRAME_API = "https://r.qq.com/wetype/api/getVoiceRecorderFrame"

UA = ("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36")

HTTP_TIMEOUT = 25

SOURCE_LABEL = "微信纪要"

# 识别线索（★ 措辞来自实测样本，不是凭空想的）
RE_TODO = re.compile(
    r"(待测|待测试|待定|未定|待推进|待共创|需同步|缺位|暂不可|暂未|"
    r"后续(?:再|待|补|明确|打磨|碰)|需提前|需与|需要时|再确认|待评估|"
    r"待支持|还没|尚未|未提到|待建档|建档时|后续再|再补入|后续打磨)")
RE_DECISION = re.compile(
    r"(口径|确认|拍板|定为|按.{0,12}要求|达成共识|会上共识|按财务|"
    r"定为|统一拉通|已与.{0,10}拉通|以.{0,10}为准|为准|拍定|敲定|"
    r"改[为是]|不再|不得|必须|前提是)")
RE_DATE = re.compile(
    r"(\d{4}\s*/\s*\d{1,2}\s*/\s*\d{1,2}|\d{4}\s*年\s*\d{1,2}\s*月\s*\d{1,2}\s*日|"
    r"\d{1,2}\s*月\s*\d{1,2}\s*日|\d{1,2}\s*/\s*\d{1,2}(?!\d)|"
    r"\d{1,2}月\d{1,2}号|\d{1,2}\s*月)")
# 责任人：后缀「工/哥/总」，或显式角色词
# ★ 中文没有词边界，正则会一路吞掉动词（"需提前与磊哥同步" → "前与磊哥"）。
#   所以先按常见连接词/动词切开，再从每段里取「2-3 字 + 工/哥/总」的尾巴。
RE_OWNER_SUFFIX = re.compile(r"([\u4e00-\u9fa5]{2,3}(?:工|哥|总))")
# 名字前面的常见连接词/动词 —— 命中即从这个词处断开
RE_OWNER_BREAK = re.compile(
    r"(与|和|跟|同|叫|请|找|约|由|给|向|对|让|由|至|至|自|从|到|在|是|为|"
    r"需|要|会|可|能|应|该|其|此|该|及|并|而|则|后|前|中|上|下|的|了|着|过|"
    r"提前|后续|同步|协商|沟通|确认|汇报|反馈|对接|负责|牵头|安排|通知|"
    r"经理|组长|主管|leader|"
    r"各位|大家|项目|产品|业务|渠道|内容|包装|传播|设计|技术|财务|销售)")
RE_OWNER_ROLE = re.compile(
    r"(项目经理|负责人|产品经理|业务负责人|渠道负责人|对接人)")

# ★ 机构/地名尾巴误报（"邯郸工厂" → "邯郸工"）—— 直接排除
_OWNER_STOP = {
    "工厂", "邯郸工", "武汉工", "总装", "电工", "钳工", "车工", "钳工",
    "竣工", "施工", "工程", "总计", "全国", "王国", "章国", "工会", "职工",
    "木工", "电工", "人工", "员工", "劳工", "技工", "普工", "临时工",
}

# 「时间轴」节点里的日期（形如 3 月 5 日 / 2027/1/30）
RE_DUE = re.compile(
    r"(\d{4}\s*/\s*\d{1,2}\s*/\s*\d{1,2}|\d{1,2}\s*月\s*\d{1,2}\s*日|"
    r"\d{1,2}\s*/\s*\d{1,2}(?!\d)|\d{1,2}月\d{1,2}号)")


# ---------------------------------------------------------------------------
# 工具
# ---------------------------------------------------------------------------
def _err(msg: str) -> dict:
    return {"ok": False, "error": str(msg)}


def extract_share_token(url_or_token: str) -> str:
    """从分享链接或裸 token 里取出 share_token。

    失败抛 ValueError（调用方转成友好提示）。
    ★ 域名检查要**放在最前面**：非微信链接哪怕带了 share_token，
      也应该明确报「只支持微信链接」，而不是走到后面去报「没有纪要内容」。
    """
    s = str(url_or_token or "").strip()
    if not s:
        raise ValueError("链接为空")
    # 裸 token
    if s.startswith("shr-") and "?" not in s and "://" not in s:
        return s
    # ① 域名检查（★ 先做）
    if "://" in s:
        host = urllib.parse.urlparse(s).netloc.lower()
        if not any(host == h or host.endswith("." + h) for h in WECHAT_HOSTS):
            raise ValueError("目前只支持微信输入法/微信读书的纪要链接")
    # ② 取 token
    m = re.search(r"share_token=([^&#\s]+)", s)
    if m:
        return m.group(1)
    m = re.search(r"(shr-[A-Za-z0-9_\-]+)", s)
    if m:
        return m.group(1)
    raise ValueError("链接里找不到 share_token，请确认是完整的分享链接")


def _http_get(url: str, referer: str = "") -> tuple[int, str]:
    """GET 一个 URL，返回 (status, text)。网络异常抛 URLError。"""
    req = urllib.request.Request(url)
    req.add_header("User-Agent", UA)
    req.add_header("Accept", "text/html,application/xhtml+xml,*/*")
    req.add_header("Accept-Language", "zh-CN,zh;q=0.9")
    if referer:
        req.add_header("Referer", referer)
    with urllib.request.urlopen(req, timeout=HTTP_TIMEOUT) as resp:
        raw = resp.read()
        charset = "utf-8"
        try:
            ctype = resp.headers.get("Content-Type", "")
            m = re.search(r"charset=([\w\-]+)", ctype)
            if m:
                charset = m.group(1)
        except Exception:
            pass
        for enc in (charset, "utf-8", "gbk", "gb18030"):
            try:
                return int(resp.status), raw.decode(enc, errors="replace")
            except (LookupError, UnicodeDecodeError):
                continue
        return int(resp.status), raw.decode("utf-8", errors="replace")


def _parse_nuxt(page_html: str) -> dict:
    """从分享页 HTML 里取出 `window.__NUXT__` 的 data[0]。

    ★ `__NUXT__` 是 IIFE 形式（`function(a,b,c,d){return {...}}(...)`），
      不是纯 JSON → 写临时 js 文件用 node 求值，再读 JSON。
    """
    m = re.search(r"window\.__NUXT__\s*=\s*(.*?);?\s*</script>", page_html, re.S)
    if not m:
        return {}
    expr = m.group(1).strip()
    if not expr:
        return {}

    # ① 优先：node 求值（能处理 IIFE）
    data = _nuxt_via_node(expr)
    if data:
        return data

    # ② 兜底：python 端自己展开 IIFE（形如 fn(a,b){return {..}}(1,2)）
    return _nuxt_via_python(expr)


def _nuxt_via_node(expr: str) -> dict:
    """用 node 执行 Nuxt 的 IIFE，拿到 data[0]。"""
    try:
        with tempfile.TemporaryDirectory() as td:
            js = os.path.join(td, "nuxt.js")
            with open(js, "w", encoding="utf-8") as f:
                f.write("const d = " + expr + ";\n"
                        "console.log(JSON.stringify(d && d.data ? d.data[0] : d));")
            r = subprocess.run(["node", js], capture_output=True, text=True,
                               timeout=25)
            if r.returncode != 0 or not r.stdout.strip():
                return {}
            return json.loads(r.stdout) or {}
    except Exception:
        return {}


def _nuxt_via_python(expr: str) -> dict:
    """node 不可用时的兜底：把 IIFE 展开成 JSON。

    Nuxt 的形式：`function(a,b,c,d){return {...}}(1,2,3,4)` —— 对象里
    `a:1` 这类占位会被实参替换。
    """
    try:
        m = re.match(r"^function\s*\(([^)]*)\)\s*\{(.*)\}\s*\((.*)\)\s*;?$",
                     expr, re.S)
        if not m:
            return {}
        params = [p.strip() for p in m.group(1).split(",") if p.strip()]
        body = m.group(2)
        args_raw = m.group(3)
        # 拆实参（顶层逗号切分，忽略字符串/括号内的逗号）
        args, buf, depth, q = [], "", 0, ""
        for ch in args_raw:
            if q:
                buf += ch
                if ch == q:
                    q = ""
                continue
            if ch in "\"'":
                q = ch
                buf += ch
                continue
            if ch in "([{":
                depth += 1
            elif ch in ")]}":
                depth -= 1
            if ch == "," and depth == 0:
                args.append(buf.strip())
                buf = ""
            else:
                buf += ch
        if buf.strip():
            args.append(buf.strip())
        mapping = {}
        for i, p in enumerate(params):
            if i < len(args):
                try:
                    mapping[p] = json.loads(args[i])
                except Exception:
                    mapping[p] = args[i]
        # 把 a:1 换成占位实参
        def sub(mt):
            key, val = mt.group(1), mt.group(2).strip()
            if key in mapping:
                return json.dumps(mapping[key], ensure_ascii=False)
            return mt.group(0)
        body2 = re.sub(r"(?<![A-Za-z0-9_$])([A-Za-z0-9_$]+)\s*:\s*"
                        r"(true|false|null|-?\d+(?:\.\d+)?)",
                        sub, body)
        obj = json.loads(body2)
        data = obj.get("data")
        if isinstance(data, list) and data:
            return data[0] if isinstance(data[0], dict) else {}
        return obj if isinstance(obj, dict) else {}
    except Exception:
        return {}


# ---------------------------------------------------------------------------
# HTML 结构解析
# ---------------------------------------------------------------------------
class _TextNode:
    """纯文本节点（放在 children 里以保持文档顺序）。"""

    __slots__ = ("tag", "attrs", "children", "parent", "_s")

    def __init__(self, s: str):
        self.tag = "#text"
        self.attrs = {}
        self.children: list = []
        self.parent = None
        self._s = s

    def cls(self) -> str:
        return ""

    def has_class(self, name: str) -> bool:
        return False

    def text_content(self) -> str:
        return self._s

    def text(self) -> str:
        return self._s

    def find_all(self, pred) -> list:
        return []

    def find(self, pred):
        return None

    def walk(self):
        yield self


class _Node:
    """极简 DOM 节点。

    ★ 文本也进 `children`（用 `_TextNode` 表示），这样**文档顺序**天然保留。
      早期版本把文本塞在 `self.text` 一个字段里，结果
      `<li><strong>标签</strong> —— 说明</li>` 会拼成
      `—— 说明 标签`（标签跑到末尾），拆分就错了。
    """

    __slots__ = ("tag", "attrs", "children", "parent")

    def __init__(self, tag: str, attrs: dict | None = None):
        self.tag = tag
        self.attrs = attrs or {}
        self.children: list["_Node"] = []
        self.parent: "_Node | None" = None

    @property
    def text(self) -> str:
        """本节点**直接**拥有的文本（不含子节点）。"""
        return "".join(c.text_content() for c in self.children
                       if c.tag == "#text")

    def cls(self) -> str:
        return str(self.attrs.get("class") or "")

    def has_class(self, name: str) -> bool:
        return name in self.cls().split()

    def inner_text(self, sep: str = "") -> str:
        out = [c.text_content() for c in self.children]
        return sep.join(x for x in out if x)

    def text_content(self) -> str:
        """按 DOM 顺序拼文本（相邻文本块之间补空格）。"""
        parts: list[str] = []
        for c in self.children:
            t = c.text_content()
            if t:
                parts.append(t)
        return _norm_space(" ".join(parts))

    def find_all(self, pred) -> list["_Node"]:
        out: list[_Node] = []
        if pred(self):
            out.append(self)
        for c in self.children:
            out.extend(c.find_all(pred))
        return out

    def find(self, pred):
        for n in self.find_all(pred):
            return n
        return None

    def walk(self):
        yield self
        for c in self.children:
            yield from c.walk()

    def has_tag(self, tag: str) -> bool:
        return any(n.tag == tag for n in self.walk())


_VOID = {"area", "base", "br", "col", "embed", "hr", "img", "input",
         "link", "meta", "param", "source", "track", "wbr"}


class _DomParser(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.root = _Node("#root")
        self.cur = self.root
        self.skip_depth = 0

    def handle_starttag(self, tag, attrs):
        if tag in ("script", "style", "template"):
            self.skip_depth += 1
            return
        if self.skip_depth:
            return
        n = _Node(tag, {k: (v if v is not None else "") for k, v in attrs})
        n.parent = self.cur
        self.cur.children.append(n)
        if tag not in _VOID:
            self.cur = n

    def handle_startendtag(self, tag, attrs):
        if tag in ("script", "style", "template") or self.skip_depth:
            return
        n = _Node(tag, {k: (v if v is not None else "") for k, v in attrs})
        n.parent = self.cur
        self.cur.children.append(n)

    def handle_endtag(self, tag):
        if tag in ("script", "style", "template"):
            self.skip_depth = max(0, self.skip_depth - 1)
            return
        if self.skip_depth:
            return
        node = self.cur
        while node is not self.root and node.tag != tag:
            node = node.parent
        if node is not self.root and node.parent is not None:
            self.cur = node.parent

    def handle_data(self, data):
        if self.skip_depth:
            return
        t = data.strip()
        if not t:
            return
        # ★ 文本进 children（保持文档顺序），不塞进节点的单一 text 字段
        n = _TextNode(t)
        n.parent = self.cur
        self.cur.children.append(n)


def _norm_space(s: str) -> str:
    return re.sub(r"\s+", " ", str(s or "")).strip()


def _parse_dom(html_text: str) -> _Node:
    p = _DomParser()
    try:
        p.feed(html_text or "")
        p.close()
    except Exception:
        pass
    return p.root


def _body_of(html_text: str) -> str:
    m = re.search(r"<body[^>]*>(.*?)</body>", html_text or "", re.S | re.I)
    if m:
        return m.group(1)
    return html_text or ""


# ---------------------------------------------------------------------------
# 识别逻辑
# ---------------------------------------------------------------------------
def _detect_owner(text: str) -> str:
    """从一段文本里找责任人。

    ★ 只在**明确的人名模式**上认（「X工/X哥/X总」），
      角色词单独出现不算（会误伤）。
    ★ 中文没有词边界：「需提前与磊哥同步」正则会一路吞成「前与磊哥」。
      所以先按连接词/动词把候选切成短片段，再从片段尾部取人名。
    ★ 「（王工）」这种括号里的形式最可靠 —— 优先认它。
    """
    s = str(text or "")
    if not s:
        return ""

    # ① 括号里的尊称：（王工）（李工）
    for m in re.finditer(r"[（(]\s*([\u4e00-\u9fa5]{1,3}(?:工|哥|总))\s*[）)]",
                         s):
        return m.group(1)

    best = ""
    for m in RE_OWNER_SUFFIX.finditer(s):
        cand = m.group(1)
        # 从候选里砍掉前面的连接词尾巴：「前与磊哥」→「磊哥」
        cand = RE_OWNER_BREAK.split(cand)[-1]
        if len(cand) < 2:
            continue
        if re.match(r"^\d", cand):
            continue
        # ★ 排除地名/机构名尾巴（"邯郸工厂" → "邯郸工"）
        if cand in _OWNER_STOP:
            continue
        if not best or len(cand) < len(best):
            best = cand
        if len(cand) == 2:
            break
    if best:
        return best
    m = RE_OWNER_ROLE.search(s)
    if m:
        return m.group(1)
    return ""


def _detect_due(text: str) -> str:
    s = str(text or "")
    m = RE_DUE.search(s)
    return _norm_space(m.group(1)) if m else ""


def _detect_date_nodes(text: str) -> str:
    m = RE_DATE.search(str(text or ""))
    return _norm_space(m.group(1)) if m else ""


def _looks_todo(text: str) -> bool:
    return bool(RE_TODO.search(str(text or "")))


def _looks_decision(text: str) -> bool:
    return bool(RE_DECISION.search(str(text or "")))


def _is_todo_heading(text: str) -> bool:
    """标题本身是不是一个待办（如「除菌率暂不可宣传，多项待测」）。"""
    t = _norm_space(text)
    return bool(RE_TODO.search(t))


def _is_decision_heading(text: str) -> bool:
    t = _norm_space(text)
    return bool(re.search(r"(共识|拍板|定了|口径|定为|原则|战略)", t))


# ---------------------------------------------------------------------------
# 主解析
# ---------------------------------------------------------------------------
def parse_recap_html(html_text: str) -> dict:
    """把纪要 HTML 片段解析成结构化数据。

    返回::

        {title, subtitle, summary, sections:[{heading, items:[...]}],
         todos:[{task, owner, due, source}], decisions:[{content, owner, source}],
         metrics:[{label, value, unit}], tables:[{title, header, rows}],
         timeline:[{date, label}], owners:[...], text}

    ★ 识别不出来就放原文，不猜日期和责任人。
    ★ 每条结构化条目带 `source`（原文出处），便于界面区分"识别"与"原文"。
    """
    html_text = html_text or ""
    body_html = _body_of(html_text)
    root = _parse_dom(body_html)

    out: dict[str, Any] = {
        "title": "", "subtitle": "", "summary": "", "sections": [],
        "todos": [], "decisions": [], "metrics": [], "tables": [],
        "timeline": [], "owners": [], "text": "",
        "notes": [],
    }

    # ── 标题 / 副标题 / 摘要 ──
    h1 = root.find(lambda n: n.tag == "h1")
    if h1:
        out["title"] = _norm_space(h1.text_content())
    eyebrow = root.find(lambda n: n.has_class("eyebrow"))
    if eyebrow:
        out["subtitle"] = _norm_space(eyebrow.text_content())
    hero_sub = root.find(lambda n: n.has_class("hero-sub"))
    if hero_sub:
        out["summary"] = _norm_space(hero_sub.text_content())
    hero_note = root.find(lambda n: n.has_class("hero-note"))
    if hero_note:
        out["notes"].append(_norm_space(hero_note.text_content()))

    if not out["title"]:
        # 退而求其次：页面的 <title> 或第一个 h2
        m = re.search(r"<title[^>]*>(.*?)</title>", html_text, re.S | re.I)
        if m:
            out["title"] = _norm_space(re.sub(r"<[^>]+>", "", m.group(1)))
        else:
            h2 = root.find(lambda n: n.tag == "h2")
            if h2:
                out["title"] = _norm_space(h2.text_content())

    # ── 章节 ──
    # 结构：section.part（编号章节）> section.card（卡片，h3.t 是标题）
    part_title = ""
    for sec in root.find_all(lambda n: n.tag == "section" and n.has_class("part")):
        head = sec.find(lambda n: n.has_class("part-head"))
        if head:
            h = head.find(lambda n: n.tag == "h2")
            if h:
                part_title = _norm_space(h.text_content())
        for card in sec.find_all(lambda n: n.tag == "section" and n.has_class("card")):
            heading = ""
            h3 = card.find(lambda n: n.tag == "h3")
            if h3:
                heading = _norm_space(h3.text_content())
            items = _collect_card_items(card)
            if heading or items:
                out["sections"].append({
                    "heading": heading,
                    "group": part_title,
                    "items": items,
                    "source": heading or (part_title or ""),
                })

    # 顶层 section.mod（不进 part 的模块）
    for sec in root.find_all(lambda n: n.tag == "section" and n.has_class("mod")):
        if any(sec is p or sec in p.find_all(lambda x: True)
               for p in root.find_all(lambda n: n.tag == "section"
                                      and n.has_class("part"))):
            continue
        heading = ""
        h3 = sec.find(lambda n: n.tag == "h3")
        if h3:
            heading = _norm_space(h3.text_content())
        items = _collect_card_items(sec)
        if heading or items:
            out["sections"].append({
                "heading": heading, "group": "", "items": items,
                "source": heading,
            })

    # ── 时间节点（timeline 组件 + 正文里的日期）──
    seen_date = set()
    for fig in root.find_all(lambda n: n.tag == "figure" and n.has_class("tl")):
        for node in fig.find_all(lambda n: n.has_class("tl-node")):
            d_el = node.find(lambda n: n.has_class("tl-date"))
            l_el = node.find(lambda n: n.has_class("tl-label"))
            date = _norm_space(d_el.text_content()) if d_el else ""
            label = _norm_space(l_el.text_content()) if l_el else ""
            if not date and not label:
                continue
            key = date + "|" + label
            if key in seen_date:
                continue
            seen_date.add(key)
            out["timeline"].append({
                "date": date, "label": label,
                "owner": _detect_owner(label),
                "source": _norm_space(node.text_content()),
            })

    # ── 表格 ──
    for tbl in root.find_all(lambda n: n.tag == "table"):
        thead = tbl.find(lambda n: n.tag == "thead")
        header = []
        if thead:
            for th in thead.find_all(lambda n: n.tag == "th"):
                header.append(_norm_space(th.text_content()))
        rows = []
        tbody = tbl.find(lambda n: n.tag == "tbody")
        body_rows = tbody.find_all(lambda n: n.tag == "tr") if tbody \
            else tbl.find_all(lambda n: n.tag == "tr")
        for tr in body_rows:
            cells = [_norm_space(td.text_content())
                     for td in tr.find_all(lambda n: n.tag == "td")]
            if any(cells):
                rows.append(cells)
        if header or rows:
            out["tables"].append({"header": header, "rows": rows})

    # ── 指标（kv 对：标签 + 值）──
    for kv in root.find_all(lambda n: n.has_class("kv")):
        spans = kv.find_all(lambda n: n.tag in ("span", "b"))
        if len(spans) >= 2:
            label = _norm_space(spans[0].text_content())
            value = _norm_space(spans[1].text_content())
            if label and value:
                out["metrics"].append({"label": label, "value": value,
                                        "unit": "", "source": label})
    # pc-price：日销 ¥5699
    for pp in root.find_all(lambda n: n.has_class("pc-price")):
        for sp in pp.find_all(lambda n: n.tag == "span"):
            bs = sp.find_all(lambda n: n.tag == "b")
            txt = _norm_space(sp.text_content())
            if not bs or not txt:
                continue
            label = txt.replace(_norm_space(bs[0].text_content()), "", 1)
            label = _norm_space(label).strip("：:· ")
            value = _norm_space(bs[0].text_content())
            if label and value:
                out["metrics"].append({"label": label, "value": value,
                                        "unit": "", "source": label})

    # ── 待办 / 决策（从 sections 的 items 里识别）──
    for sec in out["sections"]:
        heading = sec.get("heading") or ""
        group = sec.get("group") or ""
        h_todo = _is_todo_heading(heading)
        h_dec = _is_decision_heading(heading)
        for it in sec["items"]:
            text = it.get("text") or ""
            if not text:
                continue
            label = it.get("label") or ""
            src = "%s｜%s" % (group, heading) if heading else group
            # ★ 待办/决策的**主句**优先用小标题（如"除菌率宣传受限"），
            #   说明文字放 task_detail —— 否则长说明会把待办标题淹没。
            head = label or text
            if it.get("kind") == "rlist_item" or h_todo:
                if _looks_todo(text) or _looks_todo(label) or h_todo:
                    out["todos"].append({
                        "task": head,
                        "detail": text if text != head else "",
                        "owner": _detect_owner(text) or _detect_owner(label)
                                 or _detect_owner(heading),
                        "due": _detect_due(text) or _detect_due(label)
                               or _detect_due(heading),
                        "source": src,
                        "section": heading,
                    })
                    continue
            if h_dec or _looks_decision(text) or _looks_decision(label):
                if _looks_decision(text) or _looks_decision(label) or h_dec:
                    out["decisions"].append({
                        "content": head,
                        "detail": text if text != head else "",
                        "owner": _detect_owner(text) or _detect_owner(label)
                                 or _detect_owner(heading),
                        "source": src,
                        "section": heading,
                    })
                    continue

    # 决策/共识卡片：class="insight"（ilab 会上共识）
    for ins in root.find_all(lambda n: n.has_class("insight")):
        lab = ins.find(lambda n: n.has_class("ilab"))
        body = _norm_space(ins.text_content())
        lab_t = _norm_space(lab.text_content()) if lab else ""
        if body:
            out["decisions"].append({
                "content": body,
                "detail": "",
                "owner": "",
                "source": lab_t or "insight",
                "section": lab_t,
            })

    # fork-goal（目标：…）→ 决策（例：首年量提到 ≥5 万套）
    for fg in root.find_all(lambda n: n.has_class("fork-goal")):
        body = _norm_space(fg.text_content())
        if body and not any(body == d["content"] for d in out["decisions"]):
            out["decisions"].append({
                "content": body, "detail": "", "owner": _detect_owner(body),
                "source": "方案目标", "section": "方案目标",
            })

    # followup（跟进：…）→ 待办
    for fu in root.find_all(lambda n: n.has_class("followup")):
        ftext = _norm_space(fu.text_content())
        if not ftext:
            continue
        if not any(ftext == x["task"] for x in out["todos"]):
            out["todos"].append({
                "task": ftext, "owner": _detect_owner(ftext),
                "due": _detect_due(ftext), "source": "跟进", "section": "跟进",
            })

    # opt（可选路径）→ 待办（待共创确定）
    # ★ 注意变量名：不能用外层遗留的 `t`，否则去重比较会误判（同名变量污染）
    for opt in root.find_all(lambda n: n.has_class("opt")):
        badge = opt.find(lambda n: n.has_class("obadge"))
        strong = opt.find(lambda n: n.tag == "strong")
        op = opt.find(lambda n: n.tag == "p")
        if not strong:
            continue
        label = _norm_space(strong.text_content())
        badge_t = _norm_space(badge.text_content()) if badge else ""
        desc = _norm_space(op.text_content()) if op else ""
        task = "路径%s %s" % (badge_t, label) if badge_t else label
        if desc:
            task = task + "：" + desc
        if not any(task == x["task"] for x in out["todos"]):
            out["todos"].append({
                "task": task, "owner": "", "due": "",
                "source": "可选路径", "section": "可选路径",
            })

    # ── 章节标题本身也可能就是一条决策 ──
    #   例：卡片标题「京东复用：一机两名上量」—— 标题就是结论。
    #   只在标题带明确决策措辞时才算，避免把普通标题全塞进决策列表。
    for sec in out["sections"]:
        heading = sec.get("heading") or ""
        if not heading or len(heading) < 5:
            continue
        if _is_decision_heading(heading) and not any(
                d["content"] == heading for d in out["decisions"]):
            out["decisions"].append({
                "content": heading, "detail": "", "owner": "",
                "source": sec.get("group") or "章节标题",
                "section": heading,
            })

    # ── 责任人汇总 ──
    owners: list[str] = []
    for bucket in (out["todos"], out["decisions"], out["timeline"]):
        for it in bucket:
            o = str(it.get("owner") or "")
            if o and o not in owners:
                owners.append(o)
    for it in out["sections"]:
        for sub in it.get("items") or []:
            o = _detect_owner(sub.get("text") or "")
            if o and o not in owners:
                owners.append(o)
    # 指标里也可能带责任人（"邯郸工厂 · 王伟斌（王工）"）
    for m in out["metrics"]:
        o = _detect_owner(str(m.get("value") or ""))
        if o and o not in owners:
            owners.append(o)
    # 章节标题里也可能带责任人
    for sec in out["sections"]:
        o = _detect_owner(sec.get("heading") or "")
        if o and o not in owners:
            owners.append(o)
    out["owners"] = owners

    # ── 全文（原文保留）──
    out["text"] = _extract_plain_text(root, out)

    # ── 统计 ──
    out["stats"] = {
        "sections": len(out["sections"]),
        "todos": len(out["todos"]),
        "decisions": len(out["decisions"]),
        "timeline": len(out["timeline"]),
        "metrics": len(out["metrics"]),
        "tables": len(out["tables"]),
        "owners": len(out["owners"]),
        "chars": len(out["text"]),
    }
    return out


def _collect_card_items(card: _Node) -> list[dict]:
    """把一张卡片里的内容块抽成 item 列表（保留原文）。

    ★ `<li><strong>标签</strong> —— 说明</li>` 要拆成 label + text，
      否则标签和说明会黏成一坨（"—— 说明 标签"）。
    """
    items: list[dict] = []
    for li in card.find_all(lambda n: n.tag == "li"):
        strong = li.find(lambda n: n.tag == "strong")
        label = _norm_space(strong.text_content()) if strong else ""
        raw = _norm_space(li.text_content())
        text = raw
        if label and text.startswith(label):
            text = text[len(label):].strip()
        text = text.strip("—－-· 　")
        if not text and not label:
            continue
        kind = "rlist_item" if (li.parent and li.parent.has_class("rlist")) \
            else "li"
        items.append({"kind": kind, "label": label, "text": text or label})
    for p in card.find_all(lambda n: n.tag == "p"):
        if p.has_class("srow"):
            strong = p.find(lambda n: n.tag == "strong")
            label = _norm_space(strong.text_content()) if strong else ""
            rest = _norm_space(p.text_content())
            if label and rest.startswith(label):
                rest = rest[len(label):].strip("—－- ")
            items.append({"kind": "srow", "label": label, "text": rest})
            continue
        if p.has_class("lead") or p.has_class("tnote") or p.has_class("sublab"):
            txt = _norm_space(p.text_content())
            if txt:
                items.append({"kind": "note", "text": txt})
            continue
        if p.has_class("mchip"):
            txt = _norm_space(p.text_content())
            if txt:
                items.append({"kind": "chip", "text": txt})
            continue
    return items


def _extract_plain_text(root: _Node, out: dict) -> str:
    """抽一份可读的纯文本（原文保留）。"""
    lines: list[str] = []
    if out.get("title"):
        lines.append(out["title"])
    if out.get("subtitle"):
        lines.append(out["subtitle"])
    if out.get("summary"):
        lines.append(out["summary"])
    for sec in out.get("sections") or []:
        if sec.get("group"):
            lines.append("## " + sec["group"])
        if sec.get("heading"):
            lines.append("### " + sec["heading"])
        for it in sec.get("items") or []:
            t = it.get("text") or ""
            if it.get("label") and t:
                t = "%s：%s" % (it["label"], t)
            if t:
                lines.append("- " + t)
    for tl in out.get("timeline") or []:
        lines.append("- %s %s" % (tl.get("date", ""), tl.get("label", "")))
    for tb in out.get("tables") or []:
        if tb.get("header"):
            lines.append("| " + " | ".join(tb["header"]) + " |")
        for r in tb.get("rows") or []:
            lines.append("| " + " | ".join(r) + " |")
    for n in out.get("notes") or []:
        lines.append(n)
    return "\n".join(lines).strip()


# ---------------------------------------------------------------------------
# 抓取
# ---------------------------------------------------------------------------
def fetch_wechat_recap(share_url_or_token: str) -> dict:
    """抓取微信输入法/微信读书的纪要。

    返回 ``{ok, title, source, created_at, cover_url, html, text, error}``。
    ★ 失败返回 ok:False + 明确原因，不抛栈。
    """
    res: dict[str, Any] = {
        "ok": False, "title": "", "source": SOURCE_LABEL,
        "created_at": "", "cover_url": "", "html": "", "text": "",
        "error": "", "share_token": "",
    }
    try:
        token = extract_share_token(share_url_or_token)
    except ValueError as e:
        res["error"] = str(e)
        return res
    res["share_token"] = token

    share_url = "%s?share_token=%s" % (SHARE_PAGE, token)

    # ① 分享页 → 元信息
    meta: dict = {}
    try:
        status, page = _http_get(share_url)
        if status != 200:
            res["error"] = "分享页返回 %d，链接可能已失效" % status
            return res
        meta = _parse_nuxt(page)
    except urllib.error.HTTPError as e:
        res["error"] = "分享页返回 %d，链接可能已失效" % e.code
        return res
    except Exception as e:
        res["error"] = "读取分享页失败：%s" % (str(e)[:160] or e.__class__.__name__)
        return res

    if meta:
        if not meta.get("hasRecap", True):
            res["error"] = "该链接没有纪要内容（可能未生成或已删除）"
            return res
        status_v = str(meta.get("status") or "")
        if status_v and status_v != "complete":
            res["error"] = "纪要尚未生成完成（status=%s）" % status_v
            return res
        if meta.get("ok") is False:
            res["error"] = str(meta.get("errorMessage") or "链接已失效或纪要不可用")
            return res
        res["title"] = str(meta.get("recapTitle") or "")
        res["cover_url"] = str(meta.get("coverUrl") or "")
        ct = meta.get("createTimeMs")
        if ct:
            try:
                res["created_at"] = time.strftime(
                    "%Y-%m-%d %H:%M:%S", time.localtime(float(ct) / 1000.0))
            except Exception:
                res["created_at"] = str(ct)

    # ② 正文 API
    try:
        status, frame = _http_get(
            "%s?share_token=%s" % (FRAME_API, token), referer=share_url)
        if status != 200:
            res["error"] = "纪要正文接口返回 %d" % status
            return res
    except urllib.error.HTTPError as e:
        res["error"] = "纪要正文接口返回 %d" % e.code
        return res
    except Exception as e:
        res["error"] = "读取纪要正文失败：%s" % (str(e)[:160] or e.__class__.__name__)
        return res

    if not frame or len(frame) < 200:
        res["error"] = "纪要正文为空，链接可能已失效"
        return res
    if 'data-recap-state="error"' in frame or 'data-recap-state="empty"' in frame:
        res["error"] = "纪要正文状态异常，链接可能已失效"
        return res

    res["html"] = frame
    res["ok"] = True
    if not res["title"]:
        parsed = parse_recap_html(frame)
        res["title"] = parsed.get("title") or ""
        res["text"] = parsed.get("text") or ""
    return res


# ---------------------------------------------------------------------------
# 导入
# ---------------------------------------------------------------------------
def import_recap(url: str, *, style: str | None = None,
                selected: dict | None = None) -> dict:
    """端到端：抓取 → 解析 → 存进本模块的纪要库 → 返回纪要 base。

    落盘格式与本地录音生成的纪要一致（``纪要/<base>.html/.md/.txt`` +
    ``_meta/<base>.data.json``），因此能在纪要库里看到、能换风格重渲染。

    ``selected`` 可选：``{"todos": [idx...], "decisions": [idx...]}``
    —— 用户在预览界面勾选要导入的项；未提供时全部导入。
    """
    out: dict[str, Any] = {
        "ok": False, "base": "", "title": "", "todos": 0, "decisions": 0,
        "warnings": [], "source": SOURCE_LABEL, "error": "",
    }

    fetched = fetch_wechat_recap(url)
    if not fetched.get("ok"):
        out["error"] = fetched.get("error") or "抓取失败"
        out["warnings"].append(out["error"])
        return out

    parsed = parse_recap_html(fetched.get("html") or "")
    if not parsed.get("sections") and not parsed.get("text"):
        out["error"] = "解析不出纪要内容"
        out["warnings"].append(out["error"])
        return out

    todos = parsed.get("todos") or []
    decisions = parsed.get("decisions") or []
    if selected:
        ti = selected.get("todos")
        di = selected.get("decisions")
        if isinstance(ti, list):
            todos = [todos[i] for i in ti
                     if isinstance(i, int) and 0 <= i < len(todos)]
        if isinstance(di, list):
            decisions = [decisions[i] for i in di
                         if isinstance(i, int) and 0 <= i < len(decisions)]

    # ── 组装成模块内部的 payload 结构 ──
    # 目标结构与 summarize() 产出的保持一致（parts/blocks/todos/decisions/...），
    # 这样 render.render_minutes 能直接渲染，store 也能直接写库。
    title = (parsed.get("title") or fetched.get("title") or "导入纪要").strip()
    created = fetched.get("created_at") or ""
    meta_date = created[:10] if created else time.strftime("%Y-%m-%d")

    blocks = _to_blocks(parsed, todos, decisions)
    new_items = {"todos": todos, "decisions": decisions}

    payload: dict[str, Any] = {
        "title": title,
        "meeting_type": "导入纪要",
        "topic": parsed.get("subtitle") or "",
        "summary": parsed.get("summary") or "",
        "meta_date": meta_date,
        "key_points": [],
        "risks": [],
        "modules": [],
        "diagrams": [],
        "blocks": blocks,
        "todos": todos,
        "decisions": decisions,
        "metrics": parsed.get("metrics") or [],
        "timeline": parsed.get("timeline") or [],
        "parts": [],
        "_meta_extra": "来源：%s（外部纪要导入）%s" % (
            SOURCE_LABEL, ("· " + created) if created else ""),
        "_source": SOURCE_LABEL,
        "_share_token": fetched.get("share_token") or "",
        "_imported_at": int(time.time()),
        "_external": True,
    }

    # ── 落盘（复用 server 里的 save_outputs / doc_basename）──
    try:
        import server as srv  # 延迟导入，避免循环依赖
    except Exception as e:
        out["error"] = "无法载入模块服务端：%s" % str(e)[:160]
        return out

    try:
        base = srv.doc_basename(payload)

        # ★ 同 base 再导入时（用户只勾了部分条目），**不要**把上次导入的
        #   内容冲掉 —— 合并去重，否则「先全量导入、再勾选导入」会把纪要掏空。
        prev = srv._load_payload(base) or {}
        if prev and prev.get("_source") == SOURCE_LABEL:
            for key, idkey in (("todos", "task"), ("decisions", "content")):
                old = prev.get(key) or []
                if not old:
                    continue
                have = {str(x.get(idkey) or "") for x in new_items[key]}
                for o in old:
                    if not isinstance(o, dict):
                        continue
                    ident = str(o.get(idkey) or "")
                    if ident and ident not in have:
                        new_items[key].append(o)
                        have.add(ident)
            payload["todos"] = new_items["todos"]
            payload["decisions"] = new_items["decisions"]
            payload["blocks"] = _to_blocks(parsed, payload["todos"],
                                           payload["decisions"])

        sty = srv.styles.get_style(style or srv.config.get("html_style"))
        variant = srv._pick_variant(0)
        payload["_style"] = sty
        payload["_variant"] = variant

        text = parsed.get("text") or ""
        html = srv.render.render_minutes(payload, text,
                                        payload.get("_meta_extra", ""),
                                        doc_name=base, style=sty,
                                        variant=variant)
        md = srv.render.render_markdown(payload, text)
        outdir = srv.config.ensure_output_dir()
        with open(os.path.join(outdir, base + ".txt"), "w",
                  encoding="utf-8") as f:
            f.write(text)
        srv.save_outputs(payload, html, md, base)

        out.update({
            "ok": True, "base": base, "title": title,
            "todos": len(payload.get("todos") or []),
            "decisions": len(payload.get("decisions") or []),
            "source": SOURCE_LABEL,
            "style": sty, "style_label": srv.styles.style_label(sty),
            "html_path": os.path.join(outdir, base + ".html"),
            "sections": len(parsed.get("sections") or []),
            "timeline": len(parsed.get("timeline") or []),
            "metrics": len(parsed.get("metrics") or []),
            "owners": parsed.get("owners") or [],
        })
        if parsed.get("notes"):
            out["warnings"].extend(parsed["notes"][:3])
    except Exception as e:
        out["error"] = "落盘失败：%s" % (str(e)[:200] or e.__class__.__name__)
        out["warnings"].append(out["error"])
    return out


def _dec_text(d: dict) -> str:
    """决策条目的展示文本 = 结论 + 原文说明。

    ★ 渲染器的 decision 组件只有 content 一个正文位（note 会被渲染成
      一个小徽章，塞长文本会挤爆）→ 所以说明直接接在结论后面。
    """
    c = str(d.get("content") or "").strip()
    detail = str(d.get("detail") or "").strip()
    if detail and detail != c:
        return "%s：%s" % (c, detail) if c else detail
    return c


def _to_blocks(parsed: dict, todos: list, decisions: list) -> list[dict]:
    """把解析结果转成 render 认识的 block 结构。"""
    blocks: list[dict] = []

    if todos:
        blocks.append({
            "type": "todo", "title": "待办事项",
            "items": [{"task": t.get("task", ""), "owner": t.get("owner", ""),
                       "deadline": t.get("due", ""),
                       "priority": "中",
                       "note": t.get("source", "")}
                      for t in todos],
        })
    if decisions:
        blocks.append({
            "type": "decision", "title": "决策事项",
            "items": [{"content": _dec_text(d),
                       "owner": d.get("owner", ""),
                       "note": d.get("source", "")}
                      for d in decisions],
        })
    tl = parsed.get("timeline") or []
    if tl:
        blocks.append({
            "type": "timeline", "title": "时间节点",
            "items": [{"title": t.get("label", ""), "date": t.get("date", ""),
                       "text": t.get("source", "")} for t in tl],
        })
    mets = parsed.get("metrics") or []
    if mets:
        blocks.append({
            "type": "metrics", "title": "关键指标",
            "items": [{"label": m.get("label", ""), "value": m.get("value", ""),
                       "unit": m.get("unit", "")} for m in mets],
        })
    for tb in parsed.get("tables") or []:
        blocks.append({
            "type": "table", "title": "对照表",
            "header": tb.get("header") or [],
            "rows": tb.get("rows") or [],
        })
    # 章节正文（原文保留）
    for sec in parsed.get("sections") or []:
        items = sec.get("items") or []
        if not items:
            continue
        blocks.append({
            "type": "text", "title": sec.get("heading") or sec.get("group") or "纪要",
            "body": "\n".join(
                ("%s：%s" % (it["label"], it["text"])) if it.get("label")
                else it.get("text", "")
                for it in items),
            "note": sec.get("group", ""),
        })
    return blocks


def preview_recap(url: str) -> dict:
    """抓取 + 解析的预览（★ 不落盘）。"""
    out: dict[str, Any] = {"ok": False, "error": ""}
    fetched = fetch_wechat_recap(url)
    if not fetched.get("ok"):
        out["error"] = fetched.get("error") or "抓取失败"
        out["source"] = fetched.get("source", SOURCE_LABEL)
        return out
    parsed = parse_recap_html(fetched.get("html") or "")
    out.update({
        "ok": True,
        "title": parsed.get("title") or fetched.get("title", ""),
        "subtitle": parsed.get("subtitle", ""),
        "summary": parsed.get("summary", ""),
        "created_at": fetched.get("created_at", ""),
        "cover_url": fetched.get("cover_url", ""),
        "source": SOURCE_LABEL,
        "share_token": fetched.get("share_token", ""),
        "sections": parsed.get("sections") or [],
        "todos": parsed.get("todos") or [],
        "decisions": parsed.get("decisions") or [],
        "timeline": parsed.get("timeline") or [],
        "metrics": parsed.get("metrics") or [],
        "tables": parsed.get("tables") or [],
        "owners": parsed.get("owners") or [],
        "notes": parsed.get("notes") or [],
        "text": parsed.get("text") or "",
        "stats": parsed.get("stats") or {},
    })
    return out


if __name__ == "__main__":
    import sys
    u = sys.argv[1] if len(sys.argv) > 1 else ""
    r = fetch_wechat_recap(u)
    if not r.get("ok"):
        print("FAIL:", r.get("error"))
        raise SystemExit(1)
    p = parse_recap_html(r["html"])
    print(json.dumps({k: v for k, v in p.items() if k != "text"},
                     ensure_ascii=False, indent=1))
