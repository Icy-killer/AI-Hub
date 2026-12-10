#!/usr/bin/env python3
"""★ 用 AList API 添加一个存储（★ ★ ★ 百度网盘 / 阿里云盘）★ ★ ★

用法：
  python3 add_alist_storage.py baidu <refresh_token> [mount_path]
  python3 add_alist_storage.py aliyun <refresh_token> [mount_path]

★ ★ ★ 百度网盘用 AList **内置的 client_id/secret**（★ ★ ★ v3.66 自带，★★ ★ ★
★ ★ ★ 所以**不需要**用户自己去百度开放平台注册应用）★★ ★ ★
"""
import json
import sys
import urllib.request

BASE = "http://127.0.0.1:5244"
TOKEN = open("/tmp/alist_token.txt").read().strip()

# ★ AList v3.66 BaiduNetdisk 驱动的内置 client（★ ★ ★ 官方默认值）★★ ★ ★
BAIDU_CLIENT_ID = "hq9yQ9w9kR4YHj1kyYafLygVocobh7Sf"
BAIDU_CLIENT_SECRET = "YH2VpZcFJHYNnV6vLfHQXDBhcE7ZChyE"


def api(path, payload=None, method="POST"):
    r = urllib.request.Request(
        BASE + path,
        data=json.dumps(payload).encode() if payload is not None else None,
        method=method)
    r.add_header("Content-Type", "application/json")
    r.add_header("Authorization", TOKEN)
    try:
        with urllib.request.urlopen(r, timeout=60) as x:
            return json.loads(x.read())
    except urllib.error.HTTPError as e:
        return {"code": e.code, "message": e.read().decode()[:400]}
    except Exception as e:
        return {"code": 500, "message": str(e)[:300]}


def add_baidu(refresh_token, mount="/百度网盘"):
    addition = {
        "refresh_token": refresh_token,
        "root_folder_path": "/",
        "order_by": "name",
        "order_direction": "asc",
        "download_api": "official",
        "client_id": BAIDU_CLIENT_ID,
        "client_secret": BAIDU_CLIENT_SECRET,
        "custom_crack_ua": "netdisk",
        "upload_thread": "3",
        "upload_api": "official",
    }
    return api("/api/admin/storage/create", {
        "mount_path": mount,
        "driver": "BaiduNetdisk",
        "cache_expiration": 30,
        "status": "work",
        "addition": json.dumps(addition, ensure_ascii=False),
        "remark": "百度网盘",
        "disabled": False,
        "disable_index": True,
        "enable_sign": False,
        "order_by": "name",
        "order_direction": "asc",
        "extract_folder": "",
        "web_proxy": False,
        "webdav_policy": "302_redirect",
        "down_proxy_url": "",
        "down_proxy_sign": True,
        "proxy_range": False,
    })


def add_aliyun(refresh_token, mount="/阿里云盘"):
    addition = {
        "drive_type": "resource",
        "root_folder_id": "root",
        "refresh_token": refresh_token,
        "order_by": "name",
        "order_direction": "ASC",
        "oauth_token_url": "https://api.alistgo.com/alist/ali_open",
        "client_id": "",
        "client_secret": "",
        "remove_way": "trash",
        "rapid_upload": False,
        "internal_upload": False,
        "livp_download_format": "jpeg",
        "AccessToken": "",
    }
    return api("/api/admin/storage/create", {
        "mount_path": mount,
        "driver": "AliyundriveOpen",
        "cache_expiration": 30,
        "status": "work",
        "addition": json.dumps(addition, ensure_ascii=False),
        "remark": "阿里云盘 Open",
        "disabled": False,
        "disable_index": True,
        "enable_sign": False,
        "order_by": "name",
        "order_direction": "asc",
        "extract_folder": "",
        "web_proxy": False,
        "webdav_policy": "302_redirect",
        "down_proxy_url": "",
        "down_proxy_sign": True,
        "proxy_range": False,
    })


if __name__ == "__main__":
    if len(sys.argv) < 3:
        print(__doc__)
        sys.exit(1)
    kind, tok = sys.argv[1], sys.argv[2]
    mount = sys.argv[3] if len(sys.argv) > 3 else None
    if kind == "baidu":
        r = add_baidu(tok, mount or "/百度网盘")
    elif kind == "aliyun":
        r = add_aliyun(tok, mount or "/阿里云盘")
    else:
        print("未知类型：%s（只支持 baidu / aliyun）" % kind)
        sys.exit(1)
    print(json.dumps(r, ensure_ascii=False, indent=2)[:1500])
