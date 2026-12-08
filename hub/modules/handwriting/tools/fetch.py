#!/usr/bin/env python3
"""Download a large file from npm using parallel range requests.

The npm CDN on this network is slow for single large transfers but honours
HTTP range requests, so we fetch the file in chunks concurrently and stitch
them back together.
"""

from __future__ import annotations

import argparse
import concurrent.futures as cf
import os
import sys
import time
import urllib.request

UA = "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) handwriting-lab/1.0"


def _head(url: str) -> tuple[int, bool]:
    req = urllib.request.Request(url, method="HEAD", headers={"User-Agent": UA})
    with urllib.request.urlopen(req, timeout=60) as r:
        size = int(r.headers.get("Content-Length") or 0)
        ranges = r.headers.get("Accept-Ranges", "")
    return size, ("bytes" in ranges.lower())


def _fetch_range(url: str, start: int, end: int, retries: int = 5) -> bytes:
    last: Exception | None = None
    for attempt in range(retries):
        try:
            req = urllib.request.Request(
                url,
                headers={
                    "User-Agent": UA,
                    "Range": f"bytes={start}-{end}",
                    "Accept-Encoding": "identity",
                },
            )
            with urllib.request.urlopen(req, timeout=120) as r:
                data = r.read()
            expected = end - start + 1
            if len(data) == expected:
                return data
            last = IOError(f"short read {len(data)}/{expected}")
        except Exception as exc:  # noqa: BLE001
            last = exc
        time.sleep(1.5 * (attempt + 1))
    raise IOError(f"range {start}-{end} failed: {last}")


def download(url: str, dest: str, workers: int = 8, chunk: int = 1 << 20) -> bool:
    try:
        size, supports_ranges = _head(url)
    except Exception as exc:  # noqa: BLE001
        print(f"HEAD failed: {exc}", file=sys.stderr)
        return False

    if not size:
        print("no content-length; falling back to single GET", file=sys.stderr)
        supports_ranges = False

    os.makedirs(os.path.dirname(os.path.abspath(dest)) or ".", exist_ok=True)

    if not supports_ranges or size <= chunk:
        print(f"single GET ({size} bytes)...")
        req = urllib.request.Request(url, headers={"User-Agent": UA})
        try:
            with urllib.request.urlopen(req, timeout=900) as r:
                data = r.read()
        except Exception as exc:  # noqa: BLE001
            print(f"failed: {exc}", file=sys.stderr)
            return False
        with open(dest, "wb") as fh:
            fh.write(data)
        print(f"wrote {dest} ({len(data)} bytes)")
        return True

    total = (size + chunk - 1) // chunk
    print(f"parallel download: {size} bytes in {total} chunks × {workers} workers")

    parts: list[bytes | None] = [None] * total
    done = 0
    started = time.time()

    def task(i: int) -> tuple[int, bytes]:
        start = i * chunk
        end = min(start + chunk, size) - 1
        return i, _fetch_range(url, start, end)

    with cf.ThreadPoolExecutor(max_workers=workers) as pool:
        for i, data in pool.map(task, range(total)):
            parts[i] = data
            done += 1
            if done % 5 == 0 or done == total:
                pct = done * 100 // total
                elapsed = time.time() - started
                rate = done * chunk / max(elapsed, 1e-6) / 1e6
                print(f"  {done}/{total} ({pct}%) {rate:.1f} MB/s", flush=True)

    with open(dest, "wb") as fh:
        for part in parts:
            fh.write(part or b"")
    actual = os.path.getsize(dest)
    print(f"wrote {dest} ({actual} bytes)")
    return actual == size


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("url")
    ap.add_argument("dest")
    ap.add_argument("--workers", type=int, default=8)
    ap.add_argument("--chunk", type=int, default=1 << 20)
    args = ap.parse_args()
    return 0 if download(args.url, args.dest, args.workers, args.chunk) else 1


if __name__ == "__main__":
    raise SystemExit(main())
