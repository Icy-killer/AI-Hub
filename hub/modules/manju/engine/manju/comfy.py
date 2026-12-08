"""ComfyUI HTTP 客户端。

只依赖标准库，通过 /prompt + /history + /upload/image 与实例通信。
节点接口针对 ComfyUI 0.43 校验过（0.43 起 WanImageToVideo 输出改为三口，
SaveVideo 前必须过 CreateVideo）。
"""
from __future__ import annotations

import json
import time
import urllib.error
import urllib.request
import uuid
from pathlib import Path
from typing import Any

from . import config


class ComfyError(RuntimeError):
    pass


class ComfyClient:
    def __init__(self, api: str | None = None) -> None:
        self.api = (api or config.COMFY_API).rstrip("/")

    # ------------------------------------------------------------ 基础

    def _get(self, path: str, timeout: int = 30) -> Any:
        with urllib.request.urlopen(self.api + path, timeout=timeout) as r:
            return json.loads(r.read())

    def health(self) -> dict[str, Any]:
        try:
            s = self._get("/system_stats", timeout=8)
            return {
                "ok": True,
                "comfyui_version": s.get("system", {}).get("comfyui_version"),
                "devices": [d.get("name") for d in s.get("devices", [])],
                "argv": s.get("system", {}).get("argv", []),
            }
        except Exception as e:  # noqa: BLE001
            return {"ok": False, "error": str(e)}

    def object_info(self, node: str | None = None) -> Any:
        try:
            return self._get(f"/object_info/{node}", timeout=60)
        except Exception:  # noqa: BLE001
            return {}

    def list_options(self, node: str, input_name: str) -> list[str]:
        """返回某节点某输入的合法取值列表（模型文件名等）。

        ComfyUI 会把模型按子目录组织（如 `LoRAs/Wan22-Turbo/xxx.safetensors`），
        写死文件名容易失效，这里动态解析。
        """
        info = self.object_info(node)
        # /object_info/<node> 返回的是 {节点名: {...}} 包装
        if isinstance(info, dict) and node in info:
            info = info[node]
        if not isinstance(info, dict):
            return []
        spec = (info.get("input", {}) or {}).get("required", {}) or {}
        spec.update((info.get("input", {}) or {}).get("optional", {}) or {})
        values = spec.get(input_name)
        if isinstance(values, list) and values and isinstance(values[0], list):
            return [str(v) for v in values[0]]
        return []

    def resolve_model(self, node: str, input_name: str, wanted: str) -> str | None:
        """在可用列表里找一个匹配 wanted 的条目（支持基名匹配与子目录匹配）。"""
        options = self.list_options(node, input_name)
        if not options:
            return None
        if wanted in options:
            return wanted
        base = wanted
        for opt in options:
            if opt == wanted or opt.endswith("/" + wanted) or Path(opt).name == wanted:
                return opt
        # 宽松匹配：忽略大小写与连字符
        key = wanted.lower().replace("-", "").replace("_", "")
        for opt in options:
            if key in opt.lower().replace("-", "").replace("_", ""):
                return opt
        return None

    def resolve_models(self, specs: list[tuple[str, str, str]]
                       ) -> dict[tuple[str, str], str]:
        """批量解析模型名。

        specs: [(node, input_name, wanted), ...]
        返回 {(node, input_name): resolved}；解析不到的会给出清晰报错。
        """
        out: dict[tuple[str, str], str] = {}
        for node, input_name, wanted in specs:
            resolved = self.resolve_model(node, input_name, wanted)
            if resolved is None:
                options = self.list_options(node, input_name)
                raise ComfyError(
                    f"ComfyUI 里找不到 {node}.{input_name} = {wanted!r}。"
                    + (f"可用值：{options}" if options else "（该节点没有可选值）"))
            out[(node, input_name)] = resolved
        return out

    # ------------------------------------------------------------ 上传

    def upload_image(self, path: Path) -> str:
        path = Path(path)
        boundary = "----manju" + uuid.uuid4().hex
        data = (
            f"--{boundary}\r\n"
            f'Content-Disposition: form-data; name="image"; filename="{path.name}"\r\n'
            f"Content-Type: image/png\r\n\r\n"
        ).encode("utf-8") + path.read_bytes() + f"\r\n--{boundary}--\r\n".encode("utf-8")
        req = urllib.request.Request(
            self.api + "/upload/image", data=data,
            headers={"Content-Type": f"multipart/form-data; boundary={boundary}"})
        with urllib.request.urlopen(req, timeout=300) as r:
            return json.loads(r.read()).get("name", path.name)

    # ------------------------------------------------------------ 队列

    def queue(self, workflow: dict[str, Any]) -> str:
        payload = json.dumps({"prompt": workflow}).encode("utf-8")
        req = urllib.request.Request(
            self.api + "/prompt", data=payload,
            headers={"Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(req, timeout=180) as r:
                data = json.loads(r.read())
        except urllib.error.HTTPError as e:
            body = e.read().decode(errors="replace")
            raise ComfyError(f"ComfyUI 拒绝工作流 (HTTP {e.code})：\n{_pretty_errors(body)}") from e
        pid = data.get("prompt_id")
        if not pid:
            raise ComfyError(f"提交失败：{json.dumps(data, ensure_ascii=False)[:600]}")
        return pid

    def wait(self, prompt_id: str, timeout: int = 14400,
             poll: int = 8, on_progress=None) -> dict[str, Any]:
        t0 = time.time()
        while time.time() - t0 < timeout:
            time.sleep(poll)
            try:
                hist = self._get(f"/history/{prompt_id}", timeout=30)
            except Exception:  # noqa: BLE001
                continue
            entry = hist.get(prompt_id)
            if entry and entry.get("outputs"):
                if on_progress:
                    on_progress(time.time() - t0)
                return entry
        raise ComfyError(f"等待超时（{timeout}s）：{prompt_id}")

    def output_files(self, entry: dict[str, Any]) -> list[Path]:
        """把一次执行产出的文件从 ComfyUI 输出目录取回来（移动到目标位置由调用方决定）。"""
        found: list[Path] = []
        for out in entry.get("outputs", {}).values():
            for key in ("videos", "images", "gifs", "audio"):
                for g in out.get(key, []) or []:
                    fn = g.get("filename", "")
                    sub = g.get("subfolder", "") or ""
                    p = config.COMFY_OUTPUT / sub / fn if sub else config.COMFY_OUTPUT / fn
                    if p.exists():
                        found.append(p)
        return found

    def run(self, workflow: dict[str, Any], timeout: int = 14400,
            on_progress=None) -> list[Path]:
        pid = self.queue(workflow)
        entry = self.wait(pid, timeout=timeout, on_progress=on_progress)
        return self.output_files(entry)


def _pretty_errors(body: str) -> str:
    try:
        d = json.loads(body)
        lines = []
        for nid, nv in (d.get("node_errors") or {}).items():
            for e in nv.get("errors", []):
                lines.append(f"节点 {nid}: {e.get('message')} | {e.get('details')}")
        if lines:
            return "\n".join(lines)
    except Exception:  # noqa: BLE001
        pass
    return body[:800]
