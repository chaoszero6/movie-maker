"""ComfyUI client: upload, queue, follow one job on the websocket (progress + live previews), fetch outputs.

Previews reach only the websocket client whose id queued the job, so every job is queued with this
client's id:
  - binary frames type 1 (PREVIEW_IMAGE: 4-byte image type, then JPEG/PNG) and type 4
    (PREVIEW_IMAGE_WITH_METADATA) are the sampler previews (Qwen images, --preview-method auto);
  - JSON 'kj_preview_override' events come from KJNodes' ModelPreviewOverrideKJ on the H3 graph
    (base64 JPEG, or animated WebP/MP4, with step/total/sigma/step_ms).
"""
from __future__ import annotations

import json
import struct
import time
import uuid
from pathlib import Path
from typing import Callable
from urllib.parse import urlencode, urlparse

import httpx
from websockets.exceptions import ConnectionClosed
from websockets.sync.client import connect

from .resources import ResourceLow

OnEvent = Callable[[str, dict], None]   # ("progress"|"preview"|"status", data)


class ComfyError(RuntimeError):
    pass


class Cancelled(RuntimeError):
    pass


class Comfy:
    def __init__(self, url: str):
        self.url = url.rstrip("/")
        self.client_id = uuid.uuid4().hex
        self.http = httpx.Client(base_url=self.url, timeout=60)
        self._object_info: dict | None = None
        self.cancel_flag = False
        # guard() -> a message when the machine is running out of disk or RAM; the job is then interrupted
        self.guard: Callable[[], str | None] | None = None

    # ------------------------------------------------------------------------------------------- info
    def alive(self) -> bool:
        try:
            return self.http.get("/system_stats", timeout=5).status_code == 200
        except httpx.HTTPError:
            return False

    def object_info(self, refresh: bool = False) -> dict:
        if self._object_info is None or refresh:
            r = self.http.get("/object_info", timeout=120)
            r.raise_for_status()
            self._object_info = r.json()
        return self._object_info

    def options(self, node: str, field: str) -> list:
        spec = self.object_info().get(node, {}).get("input", {})
        for sect in ("required", "optional"):
            v = spec.get(sect, {}).get(field)
            if v:
                if isinstance(v[0], list):
                    return v[0]
                if v[0] == "COMBO":
                    return v[1].get("options", [])
        return []

    # ------------------------------------------------------------------------------------------ upload
    def upload_image(self, path: Path, subfolder: str = "moviemaker") -> str:
        """Upload any file (image, audio, video) to ComfyUI's input folder under a content-addressed name; returns
        the loader value ('sub/name.ext')."""
        import hashlib
        data = Path(path).read_bytes()
        name = hashlib.sha256(data).hexdigest()[:20] + Path(path).suffix.lower()
        import mimetypes
        mime = mimetypes.guess_type(name)[0] or "application/octet-stream"
        r = self.http.post("/upload/image", files={"image": (name, data, mime)},
                           data={"subfolder": subfolder, "type": "input", "overwrite": "true"})
        if r.status_code != 200:
            raise ComfyError(f"upload of {path.name} failed: HTTP {r.status_code} {r.text[:200]}")
        j = r.json()
        return f"{j['subfolder']}/{j['name']}" if j.get("subfolder") else j["name"]

    upload = upload_image

    # ------------------------------------------------------------------------------------------- run
    def interrupt(self) -> None:
        self.cancel_flag = True
        try:
            self.http.post("/interrupt", timeout=10)
        except httpx.HTTPError:
            pass

    def run(self, graph: dict, on_event: OnEvent | None = None, timeout: float = 7200,
            label: str = "") -> dict:
        """Queue `graph`, follow it to the end, return its /history entry. Raises ComfyError/Cancelled."""
        on_event = on_event or (lambda kind, data: None)
        ws_url = urlparse(self.url)._replace(scheme="wss" if self.url.startswith("https") else "ws")
        ws_url = ws_url._replace(path="/ws", query=urlencode({"clientId": self.client_id})).geturl()
        deadline = time.time() + timeout
        with connect(ws_url, max_size=64 * 1024 * 1024, open_timeout=30) as ws:
            r = self.http.post("/prompt", json={"prompt": graph, "client_id": self.client_id})
            if r.status_code != 200:
                raise ComfyError(_prompt_error(r))
            prompt_id = r.json()["prompt_id"]
            on_event("status", {"msg": f"queued {label}", "prompt_id": prompt_id})
            current_node = None
            while True:
                if self.cancel_flag:
                    raise Cancelled("cancelled")
                self._check_guard(label)
                if time.time() > deadline:
                    self.interrupt()
                    raise ComfyError(f"{label}: no result after {timeout:.0f} s")
                try:
                    msg = ws.recv(timeout=5)
                except TimeoutError:
                    if self._finished(prompt_id):
                        break
                    continue
                except ConnectionClosed:
                    # the socket dropped: the job keeps running in ComfyUI, so poll its history instead
                    return self._poll(prompt_id, deadline, on_event, label)
                if isinstance(msg, bytes):
                    self._binary(msg, current_node, on_event)
                    continue
                ev = json.loads(msg)
                kind, data = ev.get("type"), ev.get("data", {})
                if data.get("prompt_id") not in (None, prompt_id):
                    continue
                if kind == "executing":
                    current_node = data.get("node")
                    if current_node is None:
                        break
                elif kind == "progress":
                    on_event("progress", {"value": data.get("value"), "max": data.get("max"),
                                          "node": data.get("node")})
                elif kind == "kj_preview_override":
                    if data.get("image"):
                        on_event("preview", {"b64": data["image"], "mime": data.get("mime") or "image/jpeg",
                                             "node": str(data.get("node_id")), "step": data.get("step"),
                                             "total": data.get("total"), "sigma": data.get("sigma"),
                                             "step_ms": data.get("step_ms"), "avg_step_ms": data.get("avg_step_ms"),
                                             "fps": data.get("fps")})
                    else:
                        on_event("progress", {"value": data.get("step"), "max": data.get("total"),
                                              "node": str(data.get("node_id"))})
                elif kind == "execution_error":
                    raise ComfyError(f"{label}: {data.get('node_type')} failed: "
                                     f"{data.get('exception_message', '').strip()[:800]}")
                elif kind == "execution_interrupted":
                    raise Cancelled("interrupted in ComfyUI")
                elif kind == "execution_success":
                    break
        return self._history(prompt_id)

    def _binary(self, msg: bytes, node, on_event: OnEvent) -> None:
        if len(msg) < 8:
            return
        (etype,) = struct.unpack(">I", msg[:4])
        import base64
        if etype == 1:
            (itype,) = struct.unpack(">I", msg[4:8])
            mime = "image/png" if itype == 2 else "image/jpeg"
            on_event("preview", {"b64": base64.b64encode(msg[8:]).decode(), "mime": mime, "node": node})
        elif etype == 4:
            (mlen,) = struct.unpack(">I", msg[4:8])
            meta = json.loads(msg[8:8 + mlen].decode())
            on_event("preview", {"b64": base64.b64encode(msg[8 + mlen:]).decode(),
                                 "mime": meta.get("image_type", "image/jpeg"), "node": meta.get("node_id", node)})

    def _finished(self, prompt_id: str) -> bool:
        try:
            h = self.http.get(f"/history/{prompt_id}", timeout=10).json()
        except (httpx.HTTPError, ValueError):
            return False
        return prompt_id in h and h[prompt_id].get("status", {}).get("completed", bool(h[prompt_id].get("outputs")))

    def _check_guard(self, label: str) -> None:
        msg = self.guard() if self.guard else None
        if msg:
            try:
                self.http.post("/interrupt", timeout=10)
            except httpx.HTTPError:
                pass
            raise ResourceLow(f"stopped {label or 'the ComfyUI job'} to keep the computer responsive: {msg}. "
                              "Free some space or memory, then press Resume.")

    def _poll(self, prompt_id: str, deadline: float, on_event: OnEvent, label: str) -> dict:
        on_event("status", {"msg": f"{label}: websocket closed, polling ComfyUI"})
        while time.time() < deadline:
            if self.cancel_flag:
                raise Cancelled("cancelled")
            self._check_guard(label)
            entry = self.http.get(f"/history/{prompt_id}", timeout=10).json().get(prompt_id)
            if entry:
                st = entry.get("status", {})
                if st.get("status_str") == "error":
                    raise ComfyError(f"{label}: failed in ComfyUI: {json.dumps(st.get('messages', []))[:600]}")
                if st.get("completed") or entry.get("outputs"):
                    return entry
            time.sleep(3)
        raise ComfyError(f"{label}: no result in time")

    def _history(self, prompt_id: str) -> dict:
        for _ in range(20):
            entry = self.http.get(f"/history/{prompt_id}", timeout=30).json().get(prompt_id)
            if entry and entry.get("outputs"):
                st = entry.get("status", {})
                if st.get("status_str") == "error":
                    raise ComfyError(f"failed in ComfyUI: {json.dumps(st.get('messages', []))[:600]}")
                return entry
            time.sleep(0.5)
        raise ComfyError("ComfyUI returned no outputs")

    # ----------------------------------------------------------------------------------------- outputs
    def outputs(self, entry: dict, node_id: str) -> list[dict]:
        out = entry.get("outputs", {}).get(str(node_id), {})
        files = []
        for key in ("images", "videos", "gifs", "video", "audio"):
            v = out.get(key)
            if isinstance(v, list):
                files += [f for f in v if isinstance(f, dict) and f.get("filename")]
        return files

    def download(self, file: dict, dest: Path) -> Path:
        q = {"filename": file["filename"], "subfolder": file.get("subfolder", ""), "type": file.get("type", "output")}
        dest.parent.mkdir(parents=True, exist_ok=True)
        with self.http.stream("GET", "/view", params=q, timeout=600) as r:
            if r.status_code != 200:
                raise ComfyError(f"download of {file['filename']} failed: HTTP {r.status_code}")
            tmp = dest.with_suffix(dest.suffix + ".part")
            with open(tmp, "wb") as f:
                for chunk in r.iter_bytes(1 << 20):
                    f.write(chunk)
        tmp.replace(dest)
        return dest


def _prompt_error(r: httpx.Response) -> str:
    try:
        j = r.json()
    except ValueError:
        return f"ComfyUI refused the job: HTTP {r.status_code} {r.text[:300]}"
    err = j.get("error", {})
    parts = [err.get("message", "") + (": " + err.get("details", "") if err.get("details") else "")]
    for nid, ne in (j.get("node_errors") or {}).items():
        for e in ne.get("errors", [])[:3]:
            parts.append(f"node {nid} ({ne.get('class_type')}): {e.get('message')} {e.get('details', '')}".strip())
    return "ComfyUI refused the job: " + "; ".join(p for p in parts if p)[:1200]
