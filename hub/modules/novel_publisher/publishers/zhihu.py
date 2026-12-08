"""知乎发布器。

★ 用户原话：「知乎是选择回答回复+1～2 张配图」
→ 知乎**不是发帖，是回答/回复某个问题**。

流程：
  1. 搜索相关问题（`GET https://www.zhihu.com/api/v4/search_v3` + cookie）
  2. 用户从候选里**选一个**（或自己填问题 URL）
  3. 生成回答正文 + 1~2 张配图
  4. 发布

★ ★ 知乎的自动化发布**风险最高**（反爬严格）→ 默认：
  - ``default_real_publish = False``
  - 真发布做成**可选开关**（``options.allow_real_publish=True``）
  - 优先做「准备 + 预览 + 复制正文 / 导出」，让用户手动贴。
"""
from __future__ import annotations

import json
import re
import urllib.error
import urllib.parse
import urllib.request
from typing import Any

from hub import credentials as CRED
from hub.modules.novel_publisher.publishers.base import (BasePublisher,
                                                          PlatformError)

ZHIHU_HOME = "https://www.zhihu.com"
SEARCH_API = "https://www.zhihu.com/api/v4/search_v3"

_UA = ("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
       "AppleWebKit/537.36 (KHTML, like Gecko) "
       "Chrome/122.0.0.0 Safari/537.36")


class ZhihuPublisher(BasePublisher):
    key = "zhihu"
    label_name = "知乎"
    #: ★ 反爬严格 → 默认不真发
    default_real_publish = False
    title_limit = 100
    body_limit = 20000
    image_limit = 2         # ★ 用户原话：回答 + 1~2 张配图

    # ── 检查 ───────────────────────────────────────────
    def check(self, task: dict[str, Any], opts: dict[str, Any]) -> list[str]:
        problems = super().check(task, opts)
        # ★ 知乎必须选一个问题
        if not (opts.get("question_url") or opts.get("question_id")):
            problems.append(
                "还没选问题 —— 知乎是「回答/回复」某个问题，不是发帖。"
                "请先搜索并选一个问题，或自己填问题链接。")
        cookie = CRED.get_site_cookie("zhihu")
        if not cookie:
            problems.append(
                "没有知乎登录态（COOKIE_ZHIHU）—— 去登录中心扫码登录后再发。")
        images = [p for p in (task.get("images") or []) if p]
        if len(images) > self.image_limit:
            problems.append(
                f"知乎回答最多 {self.image_limit} 张配图，当前 {len(images)} 张")
        return problems

    # ── 准备 ───────────────────────────────────────────
    def prepare(self, task: dict[str, Any], opts: dict[str, Any]) -> dict[str, Any]:
        """整理成「可以直接贴进知乎回答框」的形态。"""
        body = str(task.get("body") or "").strip()
        images = list(task.get("images") or [])[: self.image_limit]
        q = opts.get("question_url") or ""
        return {
            "ok": True,
            "question_url": q,
            "question_id": str(opts.get("question_id") or ""),
            "answer_body": body,
            "images": images,
            "summary": (f"回答正文 {len(body)} 字 + {len(images)} 张配图，"
                        "已可复制粘贴到知乎回答框"),
        }

    # ── 预览 ───────────────────────────────────────────
    def preview(self, task: dict[str, Any], opts: dict[str, Any]) -> dict[str, Any]:
        info = super().preview(task, opts)
        info["question_url"] = opts.get("question_url") or ""
        info["clipboard"] = str(task.get("body") or "")
        info["images"] = list(task.get("images") or [])[: self.image_limit]
        info["problems"] = self.check(task, opts)
        info["can_publish"] = not info["problems"]
        info["real_publish_allowed"] = bool(opts.get("allow_real_publish"))
        info["risk_note"] = (
            "知乎反爬严格，自动化发布有封号风险。"
            "默认只做「准备 + 预览 + 复制正文」，"
            "真发布需要你在选项里显式打开。")
        return info

    # ── 搜索问题 ───────────────────────────────────────
    def search_questions(self, keyword: str, limit: int = 8) -> dict[str, Any]:
        """搜知乎相关问题。★ 返回候选列表让用户选。"""
        keyword = str(keyword or "").strip()
        if not keyword:
            return {"ok": False, "questions": [],
                    "error": "搜索词是空的"}
        cookie = CRED.get_site_cookie("zhihu")
        if not cookie:
            return {"ok": False, "questions": [],
                    "error": "没有知乎登录态（COOKIE_ZHIHU）—— "
                             "搜知乎问题需要登录态，未登录时搜索接口会返回游客数据。"
                             "请去登录中心扫码登录。"}
        params = {
            "t": "general",
            "q": keyword,
            "correction": "1",
            "offset": "0",
            "limit": str(int(limit)),
            "filter_fields": "".join([
                "", "author", "answer_count", "follower_count",
                "is_normal,excerpt,highlight,comment_count,created_time,"
                "updated_time,url,type,object,answer_count",
            ]),
            "search_hash_id": "",
        }
        url = SEARCH_API + "?" + urllib.parse.urlencode(params)
        req = urllib.request.Request(url, headers={
            "Cookie": cookie,
            "User-Agent": _UA,
            "Referer": "https://www.zhihu.com/search",
            "Accept": "application/json",
        })
        try:
            with urllib.request.urlopen(req, timeout=20) as r:
                body = r.read().decode("utf-8", errors="replace")
        except urllib.error.HTTPError as e:
            raw = e.read().decode("utf-8", errors="replace")
            raise PlatformError(
                f"知乎搜索接口返回 HTTP {e.code}：{raw[:400]}") from e
        except urllib.error.URLError as e:
            raise PlatformError(f"连不上知乎：{e.reason}") from e

        try:
            data = json.loads(body)
        except (TypeError, ValueError) as e:
            raise PlatformError(
                f"知乎搜索返回的不是 JSON（可能被反爬拦截）：{body[:300]}") from e

        out: list[dict[str, Any]] = []
        for item in (data.get("data") or []):
            obj = item.get("object") or {}
            if not isinstance(obj, dict):
                continue
            title = str(obj.get("title") or obj.get("name") or "").strip()
            if not title:
                continue
            qid = str(obj.get("id") or "")
            out.append({
                "id": qid,
                "title": title,
                "url": (f"{ZHIHU_HOME}/question/{qid}" if qid
                        else str(obj.get("url") or "")),
                "answer_count": obj.get("answer_count"),
                "follower_count": obj.get("follower_count"),
                "excerpt": str(obj.get("excerpt") or "")[:200],
            })
            if len(out) >= int(limit):
                break
        return {"ok": True, "questions": out, "keyword": keyword}

    # ── 发布 ───────────────────────────────────────────
    def publish(self, task: dict[str, Any], opts: dict[str, Any]) -> dict[str, Any]:
        """真发布回答。★ 必须显式 allow_real_publish=True。"""
        if not opts.get("allow_real_publish"):
            raise PlatformError(
                "知乎真发布默认关闭（反爬严格、有封号风险）。"
                "请在发布选项里勾选「允许真实发布」，"
                "或改用「复制正文 + 手动发布」。")
        problems = self.check(task, opts)
        if problems:
            raise PlatformError("发布前检查没通过：" + "；".join(problems))
        raise PlatformError(
            "知乎的自动化回答发布还没有实现（接口有签名校验，反爬严格）。"
            "现在能做的是：准备好正文和配图，复制到剪贴板，"
            "在知乎问题页手动粘贴发布。"
            "★ 这是有意为之 —— 不做一个大概率被拦、还可能封号的自动点击。")

    # ── 回读 ───────────────────────────────────────────
    def readback(self, task: dict[str, Any], opts: dict[str, Any]) -> dict[str, Any]:
        return {
            "ok": True,
            "url": str(task.get("published_url") or ""),
            "id": str(task.get("published_id") or ""),
            "note": "知乎走手动发布，没有自动回读",
        }


_QUESTION_ID_RE = re.compile(r"/question/(\d+)")


def question_id_from_url(url: str) -> str:
    m = _QUESTION_ID_RE.search(str(url or ""))
    return m.group(1) if m else ""
