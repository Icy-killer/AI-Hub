#!/usr/bin/env python3
"""批量出图 + 内存管理（本机 128G 内存，ComfyUI 加载 fp8+USO 很吃内存）

用法：
  python3 batch.py --jobs jobs.json
  # jobs.json: [{"name":"C1","ref":"refs_crop/ref19_face.jpg","prompt":"...","size":"1024x1024","steps":25}, ...]
"""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import time
import urllib.error
import urllib.request

COMFY = os.environ.get("COMFY_URL", "http://127.0.0.1:8188")
HERE = os.path.dirname(os.path.abspath(__file__))


def comfy_post(path: str, payload: dict | None = None, timeout: int = 60) -> str:
    data = json.dumps(payload or {}).encode()
    req = urllib.request.Request(
        COMFY + path, data=data, headers={"Content-Type": "application/json"}, method="POST"
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.read().decode()
    except urllib.error.HTTPError as e:
        return f"HTTP {e.code}: " + e.read().decode("utf-8", "replace")[:300]


def free_memory():
    """卸载模型并释放内存"""
    comfy_post("/free", {"unload_models": True, "free_memory": True})


def wait_idle(max_wait: int = 900) -> bool:
    t0 = time.time()
    while time.time() - t0 < max_wait:
        try:
            with urllib.request.urlopen(COMFY + "/queue", timeout=20) as r:
                q = json.loads(r.read())
            if not q.get("queue_running") and not q.get("queue_pending"):
                return True
        except Exception:
            pass
        time.sleep(5)
    return False


def mem_free_pages() -> int:
    try:
        out = subprocess.run(["vm_stat"], capture_output=True, text=True).stdout
        for line in out.splitlines():
            if "Pages free" in line:
                return int(line.split(":")[1].strip().rstrip("."))
    except Exception:
        pass
    return -1


def run_job(job: dict) -> bool:
    name = job.get("name", "job")
    out = job.get("out", f"output/{name}.png")
    out = out if os.path.isabs(out) else os.path.join(HERE, out)
    cmd = [
        sys.executable, os.path.join(HERE, "gen.py"),
        "--prompt", job["prompt"],
        "--size", job.get("size", "1024x1024"),
        "--steps", str(job.get("steps", 25)),
        "--guidance", str(job.get("guidance", 3.5)),
        "--out", out,
    ]
    if job.get("ref"):
        cmd += ["--uso-image", job["ref"] if os.path.isabs(job["ref"]) else os.path.join(HERE, job["ref"])]
    if job.get("lora"):
        cmd += ["--lora", job["lora"], "--lora-strength", str(job.get("lora_strength", 0.5))]
    if job.get("seed"):
        cmd += ["--seed", str(job["seed"])]
    print(f"\n=== [{name}] === free_pages={mem_free_pages()}", flush=True)
    r = subprocess.run(cmd, capture_output=True, text=True)
    tail = (r.stdout or "")[-600:] + (r.stderr or "")[-600:]
    print(tail.strip()[-900:], flush=True)
    return r.returncode == 0 and os.path.exists(out)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--jobs", required=True)
    ap.add_argument("--no-free", action="store_true", help="不释放内存")
    args = ap.parse_args()

    jobs = json.load(open(args.jobs))
    if isinstance(jobs, dict):
        jobs = jobs["jobs"]

    ok = 0
    for i, job in enumerate(jobs):
        if i > 0 and not args.no_free:
            print("[batch] 释放内存...", flush=True)
            free_memory()
            wait_idle()
            time.sleep(3)
        if run_job(job):
            ok += 1
        else:
            print(f"[batch] 失败: {job.get('name')}", flush=True)
    print(f"\n[batch] 完成 {ok}/{len(jobs)}", flush=True)
    return 0 if ok == len(jobs) else 1


if __name__ == "__main__":
    sys.exit(main())
