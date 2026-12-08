#!/usr/bin/env python3
"""mac-gm.com 浏览器会话（★ 用浏览器发请求，★ 绕开直接 HTTP 被拒连的问题）。

★★ 为什么需要这个
------------------
★ 2026-12-07 实测：★ 用 urllib / curl 直接打 ``www.mac-gm.com``
   **会被直接拒连**（ERR_CONNECTION_REFUSED —— ★ 连浏览器也一样，
   ★ 说明是 IP 级别的频次封禁），★ 但**浏览器里打开同一个网址是好的**。

★ ⇒ ★ 所以把「发请求」这件事交给**同一个浏览器标签页**去做：
   ★ 在页面里用 ``fetch()`` 调站点自己的接口（★ 同源，★ 带完整浏览器指纹），
   ★ 返回结果交给 Python。

★★ 安全红线
------------
   - ★ **凭据只在本机内存流转**（★ 不写盘、不打日志、不外传）
   - ★ 只把**验证码图片**发给 OCR 模型（★ 绝不外传账号密码 / Cookie）
   - ★ 本模块**只读**：★ 不注册、不下单、不支付、不改站内数据
"""
from __future__ import annotations

import base64
import json
import os
import socket
import struct
import sys
import time
import urllib.request
from typing import Any

BASE = "https://www.mac-gm.com"
LOGIN_URL = BASE + "/member/index.php?u=public-login"
CAPTCHA_URL = BASE + "/index.php?u=public-verify-name-logincode"
DOWNCODE_URL = BASE + "/index.php?u=public-verify-name-down_code-r-{rand}"
PANLOAD_URL = BASE + "/index.php?u=panload-index"


# ================================================================
# 极简 CDP 客户端
# ================================================================
class Browser:
    """★ 驱动一个已开着的 Chrome（★ 靠 ``--remote-debugging-port``）。

    ★ 用法：★ 先起 Chrome
        ``"/Applications/Google Chrome.app/Contents/MacOS/Google Chrome" \\
           --remote-debugging-port=9455 --user-data-dir=/tmp/cdp-macgm …``
    """

    def __init__(self, port: int = 9455) -> None:
        self.port = port
        self._s: Any = None
        self._id = 0

    # ---- 低层 ----
    def _send(self, m: dict) -> None:
        d = json.dumps(m).encode()
        mk = os.urandom(4)
        ln = len(d)
        hh = (bytes([0x81, 0x80 | ln]) if ln < 126
              else bytes([0x81, 0x80 | 126]) + struct.pack(">H", ln))
        self._s.send(hh + mk + bytes(b ^ mk[i % 4] for i, b in enumerate(d)))

    def _recv(self) -> dict:
        hh = self._s.recv(2)
        ln = hh[1] & 0x7F
        if ln == 126:
            ln = struct.unpack(">H", self._s.recv(2))[0]
        elif ln == 127:
            ln = struct.unpack(">Q", self._s.recv(8))[0]
        d = b""
        while len(d) < ln:
            c = self._s.recv(min(65536, ln - len(d)))
            if not c:
                break
            d += c
        return json.loads(d) if d else {}

    def cmd(self, method: str, params: dict, wait: int = 40) -> dict | None:
        self._id += 1
        i = self._id
        self._send({"id": i, "method": method, "params": params})
        t0 = time.time()
        while time.time() - t0 < wait:
            self._s.settimeout(max(0.5, wait - (time.time() - t0)))
            try:
                msg = self._recv()
            except Exception:      # noqa: BLE001
                break
            if msg.get("id") == i:
                return msg
        return None

    def connect(self, *, new_tab: bool = True) -> "Browser":
        """★ 连浏览器。

        ★ ``new_tab=True``（★ 默认）⇒ ★ **自己开一个标签页**
          （★ 不跟爬虫抢同一个 tab —— ★ 否则两边互相打断）
        """
        tabs = json.loads(urllib.request.urlopen(
            f"http://127.0.0.1:{self.port}/json", timeout=10).read())
        page = None
        if new_tab:
            # ★ 新建标签页
            try:
                req = urllib.request.Request(
                    f"http://127.0.0.1:{self.port}/json/new?about:blank",
                    method="PUT")
                page = json.loads(urllib.request.urlopen(req, timeout=10).read())
            except Exception:      # noqa: BLE001
                page = None
        if not page:
            page = next((t for t in tabs if t.get("type") == "page"), None)
        if not page:
            raise RuntimeError("没有可用的浏览器标签页")
        rest = page["webSocketDebuggerUrl"].split("://", 1)[1]
        hp, path = rest.split("/", 1)
        h, p = hp.split(":")
        self._s = socket.create_connection((h, int(p)), timeout=60)
        key = base64.b64encode(os.urandom(16)).decode()
        self._s.send((f"GET /{path} HTTP/1.1\r\nHost: {hp}\r\nUpgrade: websocket\r\n"
                      f"Connection: Upgrade\r\nSec-WebSocket-Key: {key}\r\n"
                      f"Sec-WebSocket-Version: 13\r\n\r\n").encode())
        self._s.recv(4096)
        self.cmd("Page.enable", {})
        self.cmd("Runtime.enable", {})
        return self

    # ---- 高层 ----
    def goto(self, url: str, wait: int = 5) -> None:
        self.cmd("Page.navigate", {"url": url})
        time.sleep(wait)

    def eval(self, expr: str, wait: int = 30) -> Any:
        r = self.cmd("Runtime.evaluate",
                     {"expression": expr, "returnByValue": True,
                      "awaitPromise": True}, wait)
        if not r:
            return None
        try:
            res = r["result"]
            if "exceptionDetails" in res:
                return None
            return res["result"].get("value")
        except Exception:      # noqa: BLE001
            return None

    # ---- ★ 用页面内的 fetch 发请求（★ 同源 / 带完整浏览器指纹）----
    def fetch(self, url: str, *, method: str = "GET",
              body: dict[str, str] | None = None,
              as_text: bool = True, wait: int = 40) -> Any:
        """★ 在页面里 fetch 一个同源地址。

        :param as_text: True → 返回文本；False → 返回 base64（二进制）
        """
        payload = {
            "url": url, "method": method,
            "body": json.dumps(body or {}, ensure_ascii=False),
            "asText": bool(as_text),
        }
        expr = (
            "(async()=>{const p=" + json.dumps(json.dumps(payload, ensure_ascii=False))
            + ";const o=JSON.parse(p);"
            "try{const r=await fetch(o.url,{method:o.method,"
            "headers:o.method==='POST'?{'Content-Type':'application/x-www-form-urlencoded'}:{},"
            "body:o.method==='POST'?o.body:undefined,credentials:'include',"
            "redirect:'follow'});"
            "if(o.asText){const t=await r.text();return JSON.stringify({ok:r.ok,status:r.status,body:t});}"
            "const b=await r.arrayBuffer();const u=new Uint8Array(b);let s='';"
            "for(let i=0;i<u.length;i++)s+=String.fromCharCode(u[i]);"
            "return JSON.stringify({ok:r.ok,status:r.status,b64:btoa(s)});}"
            "catch(e){return JSON.stringify({ok:false,status:0,body:String(e)});}})()"
        )
        raw = self.eval(expr, wait)
        if not raw:
            return None
        try:
            d = json.loads(raw)
        except (ValueError, TypeError):
            return None
        if not d.get("ok"):
            return None
        if as_text:
            return d.get("body") or ""
        b64 = d.get("b64") or ""
        try:
            return base64.b64decode(b64)
        except Exception:      # noqa: BLE001
            return b""

    def fetch_img(self, selector: str, wait: int = 40) -> bytes:
        """★ 取页面里某个 ``<img>`` 的二进制内容（★ 同源 fetch）。

        ★ ★ 关键：★ 验证码是**绑 session** 的 ⇒ ★ 必须用**页面里那张图**
        的 src 去取，★ 这样才跟表单提交同一个会话。
        """
        src = self.eval(
            f"(()=>{{const i=document.querySelector({json.dumps(selector)});"
            "return i?i.src:''})()")
        if not src:
            return b""
        raw = self.eval(
            f"(async()=>{{try{{const r=await fetch({json.dumps(src)},"
            "{credentials:'include'});const b=await r.arrayBuffer();"
            "const u=new Uint8Array(b);let s='';"
            "for(let i=0;i<u.length;i++)s+=String.fromCharCode(u[i]);"
            "return btoa(s);}}catch(e){{return '';}}}})()", wait)
        if not raw:
            return b""
        try:
            return base64.b64decode(raw)
        except Exception:      # noqa: BLE001
            return b""

    def submit_form(self, selector: str, fields: dict[str, str],
                    wait: int = 40) -> str:
        """★ ★ 用页面里**真实的 <form>** 提交（★ ★ 这是能登录成功的关键）。

        ★ 为什么不用裸 fetch：★ 站点的登录接口**绑 session + FORM_HASH**，
        ★ 用页面里的 FormData 提交才带得全上下文。
        ★ 直接 fetch 裸 URL 会返回「失败！请刷新再试！」。
        """
        flds = json.dumps(fields, ensure_ascii=False)
        expr = (
            f"(async()=>{{const f=document.querySelector({json.dumps(selector)});"
            f"if(!f)return '';const o={flds};"
            "const fd=new FormData(f);"
            "for(const k in o)fd.set(k,o[k]);"
            "try{const r=await fetch(f.action,{method:'POST',"
            "body:new URLSearchParams(fd),credentials:'include',redirect:'follow'});"
            "return await r.text();}catch(e){return String(e);}}})()"
        )
        return str(self.eval(expr, wait) or "")


# ================================================================
# 验证码 OCR（★ 云端视觉模型）
# ================================================================
#: ★ 候选模型（★ 按顺序试）
OCR_MODELS = ("qwen-vl-ocr", "qwen3.5-ocr")
OCR_PROVIDER = "bailian"


def solve_captcha(raw: bytes) -> str:
    """★ 读验证码（★ 只把图片发给模型）。

    ★ **绝不**外传账号密码 / Cookie。
    """
    if not raw:
        return ""
    try:
        from hub import ai
    except Exception:      # noqa: BLE001
        return ""
    b64 = base64.b64encode(raw).decode()
    prompt = ("这是一张登录验证码图片（由数字或字母组成，可能有干扰线）。"
              "请只输出图片里的字符本身，★ 不要任何解释、不要引号、"
              "★ 不要空格。字符个数与图片里一致。")
    import asyncio
    for model in OCR_MODELS:
        try:
            coro = ai.ai.chat(
                [{"role": "user", "content": prompt,
                  "images": [{"data": b64, "media_type": "image/png"}]}],
                provider_id=OCR_PROVIDER, model=model,
                temperature=0.0, max_tokens=32, timeout=60)
            res = asyncio.run(coro)
            txt = str(getattr(res, "text", "") or "").strip()
            import re as _re
            clean = _re.sub(r"[^0-9A-Za-z]", "", txt)
            if clean:
                return clean
        except Exception:      # noqa: BLE001
            continue
    return ""


# ================================================================
# 登录
# ================================================================
def _form_hash(html: str) -> str:
    import re
    m = re.search(r'name="FORM_HASH"\s+value="([^"]+)"', html)
    if m:
        return m.group(1)
    m = re.search(r'value="([^"]+)"[^>]*name="FORM_HASH"', html)
    return m.group(1) if m else ""


def already_logged_in(br: Browser) -> bool:
    """★ 检查浏览器里是不是**已经登录**了（★ 同一个 Chrome 共享 cookie）。

    ★ ★ 意义：★ 登录一次之后，★ 后续所有请求都直接用这个会话，
    ★ **不用反复登录**（★ 也就不会被限流）。
    """
    try:
        br.goto(BASE + "/member/", 6)
        txt = str(br.eval("document.body.innerText") or "")
    except Exception:      # noqa: BLE001
        return False
    if "退出" in txt:
        return True
    # ★ 有些情况显示的是用户名而不是「退出」
    return "用户名" in txt and "会员权益" in txt


def login(user: str, password: str, *, tries: int = 4,
          verbose: bool = True, port: int = 9455) -> tuple[Browser, bool, str]:
    """★ 用浏览器登录。返回 ``(浏览器, ok, 说明)``。

    ★ ★ 流程（★ 实测走通）：
        1. 打开登录页
        2. ★ **用页面里那张验证码图的 src** 取图（★ 绑 session，★ 不能另取）
        3. 云端 OCR 读验证码
        4. ★ **用页面里真实的 <form> 提交**（★ 带上 FORM_HASH 与 session）

    ★ ★ 先查「是不是已经登录了」⇒ ★ 已经登录就直接用（★ 省掉验证码）
    """
    br = Browser(port).connect()
    if already_logged_in(br):
        return br, True, "浏览器里已经是登录状态（直接复用）"
    for attempt in range(1, tries + 1):
        br.goto(LOGIN_URL, 8)
        if not br.eval("!!document.querySelector('form')"):
            # ★ 可能被限流跳到别的页 ⇒ ★ 再试一次
            if verbose:
                print(f"  第 {attempt} 次：登录页没渲染出来，等一下重试")
            time.sleep(4)
            continue
        img = br.fetch_img('img[src*="logincode"]')
        if not img:
            return br, False, "取不到验证码图片"
        cap = solve_captcha(img)
        if not cap:
            if verbose:
                print(f"  第 {attempt} 次：验证码没识别出来，重试")
            continue
        if verbose:
            print(f"  第 {attempt} 次：验证码识别为 {len(cap)} 位")
        body = br.submit_form("form", {
            "username": user, "password": password,
            "code": cap, "submit": "登录"})
        ok, reason = judge_login(body or "")
        if ok:
            return br, True, "登录成功"
        if verbose:
            print(f"  第 {attempt} 次：{reason}")
        if "验证码" in reason or "刷新" in reason:
            # ★ 验证码错了 / session 失效 ⇒ ★ 重新加载页面换一张
            continue
        return br, False, reason
    return br, False, "多次尝试后仍未登录成功"


def judge_login(body: str) -> tuple[bool, str]:
    """★ 判定登录结果（★ 站点返回 JSON）。"""
    import re
    txt = str(body or "").strip()
    if txt.startswith("{"):
        try:
            d = json.loads(txt)
            err = d.get("err")
            msg = str(d.get("msg") or d.get("message") or "")
            if err in (0, "0", False, None) and ("成功" in msg or d.get("name")):
                return True, msg or "登录成功"
            return False, msg or f"err={err}"
        except Exception:      # noqa: BLE001
            pass
    if "退出" in txt or "logout" in txt.lower():
        return True, "登录成功"
    for pat in (r"验证码[^<\"]{0,30}", r"密码[^<\"]{0,30}",
                r"用户名[^<\"]{0,30}", r"登录失败[^<\"]{0,30}"):
        m = re.search(pat, txt)
        if m:
            return False, m.group(0)
    return False, "登录失败"


if __name__ == "__main__":
    u = os.environ.get("MACGM_USER", "")
    p = os.environ.get("MACGM_PASS", "")
    if not u or not p:
        print("需要 MACGM_USER / MACGM_PASS")
        raise SystemExit(2)
    br, ok, msg = login(u, p)
    print(("OK  " if ok else "FAIL ") + msg)
    raise SystemExit(0 if ok else 1)
