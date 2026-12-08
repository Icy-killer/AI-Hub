#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
ima 知识库 OpenAPI 客户端 —— 直接上传 .md 文件入库（不写笔记）。
流程：create_media 申请 media_id + 预签名直传 → PUT 文件二进制 → add_knowledge 入库。
"""
import json
import os
import time
import urllib.request
import urllib.error

import config as CFG

BASE = "https://ima.qq.com/openapi"

# md 的 MIME 必须是 text/markdown（不能用 octet-stream，会签名失败）
MIME_BY_EXT = {
    ".md": "text/markdown", ".markdown": "text/markdown",
    ".txt": "text/plain", ".pdf": "application/pdf",
    ".docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    ".html": "text/html",
}


def _post(path, payload, timeout=60):
    cid, akey = CFG.ima_creds()
    if not cid or not akey:
        raise RuntimeError("未配置 ima OpenAPI 凭证（~/.config/ima/client_id 与 api_key）。")
    req = urllib.request.Request(
        BASE + path, data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
        method="POST",
        headers={
            "Content-Type": "application/json",
            "ima-openapi-clientid": cid,
            "ima-openapi-apikey": akey,
        })
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return json.loads(r.read().decode("utf-8", "replace"))
    except urllib.error.HTTPError as e:
        body = e.read().decode("utf-8", "replace")
        raise RuntimeError("ima HTTP %d: %s" % (e.code, body[:300]))


def available():
    """是否已配置 ima OpenAPI 凭证。"""
    try:
        cid, akey = CFG.ima_creds()
        return bool(cid and akey)
    except Exception:
        return False


def list_kbs():
    """列出可写入的知识库。"""
    try:
        d = _post("/wiki/v1/get_addable_knowledge_base_list", {"cursor": "", "limit": 50})
        if d.get("code") != 0:
            return {"ok": False, "error": d.get("msg") or "获取知识库失败", "kbs": []}
        items = (d.get("data") or {}).get("addable_knowledge_base_list") or []
        return {"ok": True, "kbs": [{"id": i.get("id"), "name": i.get("name")} for i in items]}
    except Exception as e:
        return {"ok": False, "error": str(e), "kbs": []}


def _cos_put(cred, data, content_type, timeout=180):
    """
    用 STS 临时凭证把文件 PUT 到腾讯云 COS（纯标准库，不依赖 SDK）。
    签名：COS XML API 的 Authorization 头（q-sign-algorithm=sha1…）。
    """
    import hashlib
    import hmac
    from urllib.parse import quote

    bucket = cred["bucket_name"]
    region = cred.get("region") or "ap-shanghai"
    key = cred["cos_key"].lstrip("/")
    host = "%s.cos.%s.myqcloud.com" % (bucket, region)
    path = "/" + key

    now = int(time.time())
    sign_time = "%d;%d" % (now - 60, now + 900)
    sign_key = hmac.new(cred["secret_key"].encode(), sign_time.encode(),
                        hashlib.sha1).hexdigest()

    # 参与签名的 header：小写名 → 原值。x-cos-security-token 必须一起签
    hdrs = {
        "content-length": str(len(data)),
        "content-type": content_type,
        "host": host,
    }
    token = cred.get("token") or ""
    if token:
        hdrs["x-cos-security-token"] = token

    def _enc(s):
        return quote(str(s), safe="-_.~")

    names = sorted(hdrs)
    hdr_list = ";".join(names)                                   # HeaderList 用 ;
    http_headers = "&".join("%s=%s" % (k, _enc(hdrs[k])) for k in names)  # HeaderString 用 &
    url_param_list = ""
    http_params = ""

    # HttpString = Method \n Path \n QueryString \n HeaderString \n
    http_string = "put\n%s\n%s\n%s\n" % (path, http_params, http_headers)
    sha1_http = hashlib.sha1(http_string.encode("utf-8")).hexdigest()
    string_to_sign = "sha1\n%s\n%s\n" % (sign_time, sha1_http)
    signature = hmac.new(sign_key.encode(), string_to_sign.encode("utf-8"),
                         hashlib.sha1).hexdigest()

    authorization = ("q-sign-algorithm=sha1&q-ak=%s&q-sign-time=%s&q-key-time=%s"
                     "&q-header-list=%s&q-url-param-list=%s&q-signature=%s") % (
        cred["secret_id"], sign_time, sign_time, hdr_list, url_param_list, signature)

    headers = {
        "Content-Type": content_type,
        "Content-Length": str(len(data)),
        "Authorization": authorization,
        "Host": host,
    }
    if token:
        headers["x-cos-security-token"] = token

    url = "https://%s%s" % (host, quote(path, safe="/-_.~"))
    req = urllib.request.Request(url, data=data, method="PUT", headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.status
    except urllib.error.HTTPError as e:
        body = e.read().decode("utf-8", "replace")
        raise RuntimeError("COS 上传失败 HTTP %d: %s" % (e.code, body[:400]))


def upload_md(title, markdown, kb_id=None, local_path=None):
    """
    把 Markdown 作为 .md 文件上传进 ima 知识库。
    title      : 文件名（不含扩展名）→ 最终 name = title + ".md"
    markdown   : 文件内容（local_path 为空时用它落盘）
    kb_id      : 目标知识库，默认取配置的「工作学习」
    local_path : 已有 .md 文件路径（优先使用，保证与导出文件完全一致）
    返回 {ok, media_id, kb_id, kb_name, title, file_name, size}
    """
    kb_id = kb_id or CFG.get("ima_kb_id")
    if not kb_id:
        raise RuntimeError("未设置 ima 知识库 ID，请到设置页选择。")

    file_name = title if title.lower().endswith(".md") else title + ".md"

    if local_path and os.path.exists(local_path):
        with open(local_path, "rb") as f:
            data = f.read()
    else:
        data = markdown.encode("utf-8")

    if not data.strip():
        raise RuntimeError("内容为空，无法上传。")

    ext = os.path.splitext(file_name)[1].lower()
    mime = MIME_BY_EXT.get(ext)
    if not mime:
        raise RuntimeError("ima 不支持该文件类型：%s" % ext)

    # ① 申请 media
    step1 = _post("/wiki/v1/create_media", {
        "knowledge_base_id": kb_id,
        "file_name": file_name,
        "file_ext": ext.lstrip("."),
        "file_size": len(data),
        "content_type": mime,
        "apply_upload_mode": 1,
    })
    if step1.get("code") != 0:
        raise RuntimeError("申请上传失败：%s" % (step1.get("msg") or step1))
    d1 = step1.get("data") or {}
    media_id = d1.get("media_id")
    if not media_id:
        raise RuntimeError("申请上传失败：未返回 media_id")

    # ② 上传：优先预签名直传，其次 COS 凭证
    upload_url = d1.get("upload_url") or {}
    cred = d1.get("cos_credential") or {}

    exp = cred.get("expired_time")
    if exp and time.time() > float(exp) - 10:
        raise RuntimeError("COS 凭证已过期，请重试。")

    if upload_url.get("presigned_url"):
        _put_presigned(upload_url, data)
    elif cred.get("cos_key"):
        _cos_put(cred, data, mime)
    else:
        raise RuntimeError("create_media 未返回可用的上传凭证：%s" %
                           json.dumps(d1, ensure_ascii=False)[:300])

    # ④ 入库（media_type 必填：1=文件，缺失会报误导性的「参数错误 220001」）
    step3 = _post("/wiki/v1/add_knowledge", {
        "knowledge_base_id": kb_id,
        "media_id": media_id,
        "media_type": 1,
    })
    if step3.get("code") != 0:
        raise RuntimeError("入库失败：%s" % (step3.get("msg") or step3))

    # kb_name 要按实际目标 kb_id 查，不能读配置默认值（否则传别的库也会显示成默认库）
    kb_name = ""
    try:
        for k in (list_kbs().get("kbs") or []):
            if k.get("id") == kb_id:
                kb_name = k.get("name") or ""
                break
    except Exception:
        pass
    if not kb_name and kb_id == CFG.get("ima_kb_id"):
        kb_name = CFG.get("ima_kb_name", "")

    return {"ok": True, "media_id": media_id, "kb_id": kb_id,
            "kb_name": kb_name, "title": title,
            "file_name": file_name, "size": len(data)}
