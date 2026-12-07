#!/usr/bin/env python3
"""zealman_h3.py — 云端 ComfyUI（ZEALMAN-H3 面板 API）客户端。

调用对象是 **ZEALMAN-H3 镜像机内跑着的 Zealman 面板**：端点 = 那台机器 6008 端口
对应的外网地址（不是 ComfyUI 网页的 6006，也不是原生 8188）。三个必须知道的点：

1. 端点**每次开机都会变**，只能由调用方配置/从实例详情刷新，绝不写死；
2. `/api/workflow/generate` 只负责入队，不等画完 —— 结果靠 `prompt_id` 轮询；
3. 连续提交前要清显存，否则常见「第一次成功、第二次 OOM」。

机器生命周期交给 `autodl_art.py`：本脚本可只给实例 uuid，自动开机→取新端点→跑完续命
（空闲到点自动关机，按小时计费别空烧）。

配置（项目 .env 或环境变量）：
    ZEALMAN_H3_BASE        面板端点，如 https://xxx:8443（开机后必须刷新）
    ZEALMAN_WORKFLOW_ID    默认工作流，如 API-U08
    AUTODL_INSTANCE_UUID   机器 uuid（用于自动开机 / 关机）
    AUTODL_ART_TOKEN       AutoDL token（开机才需要）

用法：
    zealman_h3.py status
    zealman_h3.py generate --workflow API-U08 --image a.png --prompt "..." -o outputs/x/v.mp4
    zealman_h3.py selftest
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid as _uuid
from pathlib import Path
from typing import Any, Callable

DEFAULT_WORKFLOW = "API-U08"
MAX_IMAGES = 9
MAX_AUDIO = 3
POLL_INTERVAL = 3.0
JOB_TIMEOUT = 1800.0
_LOCAL_HOST = re.compile(r"^(localhost|127\.|0\.0\.0\.0|10\.|192\.168\.|172\.(1[6-9]|2\d|3[01])\.)",
                         re.IGNORECASE)
_VIDEO_EXT = (".mp4", ".webm", ".mov", ".mkv", ".gif")

#: transport(url, headers, body, method, timeout) -> (status, bytes)
Transport = Callable[..., "tuple[int, bytes]"]


class H3Error(RuntimeError):
    pass


# ── 配置 ────────────────────────────────────────────────────
def load_env_file(path: Path | None = None) -> None:
    root = Path(os.environ.get("EASEL_ROOT") or Path.cwd()).resolve()
    target = path or next((d / ".env" for d in (root, *root.parents) if (d / ".env").is_file()), None)
    if not target or not target.is_file():
        return
    try:
        lines = target.read_text(encoding="utf-8-sig").splitlines()
    except OSError:
        return
    for raw in lines:
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("export "):
            line = line[len("export "):].strip()
        if "=" not in line:
            continue
        key, value = line.split("=", 1)
        key, value = key.strip(), value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in {"'", '"'}:
            value = value[1:-1]
        if key and key not in os.environ:
            os.environ[key] = value


def _env(name: str, default: str = "") -> str:
    return (os.environ.get(name) or default).strip()


def normalize_base(value: str) -> str:
    """规范成 `http(s)://host[:port]`：去掉路径、查询串和尾斜杠。"""
    raw = (value or "").strip()
    if not raw:
        return ""
    if "://" not in raw:
        raw = "https://" + raw
    parsed = urllib.parse.urlsplit(raw)
    if not parsed.hostname:
        return ""
    netloc = parsed.netloc
    return f"{parsed.scheme}://{netloc}"


def base_from_env() -> str:
    return normalize_base(_env("ZEALMAN_H3_BASE"))


def _urllib_transport(url: str, headers: dict, body: bytes | None, method: str,
                      timeout: float) -> tuple[int, bytes]:
    req = urllib.request.Request(url, data=body, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return resp.status, resp.read()
    except urllib.error.HTTPError as exc:
        return exc.code, exc.read()
    except (urllib.error.URLError, TimeoutError) as exc:
        raise H3Error(f"连不上面板（{url}）：{exc}") from None


# ── 客户端 ──────────────────────────────────────────────────
class H3Client:
    def __init__(self, base: str, transport: Transport | None = None, *, timeout: float = 120.0):
        self.base = normalize_base(base)
        if not self.base:
            raise H3Error("端点为空：先 `autodl_art.py endpoint --uuid <实例> --port 6008` 取地址")
        self._transport = transport or _urllib_transport
        self._timeout = timeout

    # 底层
    def _json(self, path: str, *, method: str = "GET", payload: Any = None,
              timeout: float | None = None) -> Any:
        data = None if payload is None else json.dumps(payload).encode("utf-8")
        headers = {"Content-Type": "application/json"} if data else {}
        status, raw = self._transport(f"{self.base}{path}", headers, data, method,
                                      timeout or self._timeout)
        text = raw.decode("utf-8", "replace")
        if status >= 400:
            raise H3Error(f"{path} HTTP {status}：{text[:300]}")
        try:
            return json.loads(text) if text.strip() else {}
        except json.JSONDecodeError:
            raise H3Error(f"{path} 返回非 JSON：{text[:200]}") from None

    # ComfyUI 生命周期
    def comfy_running(self) -> bool:
        return bool(self._json("/api/comfy/status").get("running"))

    def start_comfy(self) -> Any:
        return self._json("/api/comfy/start", method="POST", payload={})

    def free_memory(self) -> Any:
        return self._json("/api/comfy/proxy/free", method="POST",
                          payload={"unload_models": True, "free_memory": True})

    def ensure_comfy(self, *, timeout: float = 300.0, interval: float = 3.0) -> bool:
        if self.comfy_running():
            return True
        self.start_comfy()
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            time.sleep(interval)
            if self.comfy_running():
                return True
        raise H3Error(f"ComfyUI 在 {timeout:.0f}s 内没起来（面板在，但 ComfyUI 未就绪）")

    # 素材
    def upload(self, path: Path) -> str:
        boundary = f"----Easel{_uuid.uuid4().hex}"
        body = bytearray()
        body += f"--{boundary}\r\n".encode()
        body += (f'Content-Disposition: form-data; name="file"; filename="{path.name}"\r\n'
                 "Content-Type: application/octet-stream\r\n\r\n").encode()
        body += path.read_bytes() + b"\r\n"
        body += f"--{boundary}\r\n".encode()
        body += b'Content-Disposition: form-data; name="overwrite"\r\n\r\ntrue\r\n'
        body += f"--{boundary}--\r\n".encode()
        status, raw = self._transport(f"{self.base}/api/comfy/upload/file",
                                      {"Content-Type": f"multipart/form-data; boundary={boundary}"},
                                      bytes(body), "POST", 180)
        if status >= 400:
            raise H3Error(f"上传失败 HTTP {status}：{raw.decode('utf-8', 'replace')[:300]}")
        payload = json.loads(raw.decode("utf-8", "replace") or "{}")
        name = payload.get("name") or payload.get("file") or ""
        if not name:
            raise H3Error(f"上传未返回文件名：{json.dumps(payload, ensure_ascii=False)[:200]}")
        return str(name)

    # 任务
    def generate(self, workflow_id: str, input_values: dict) -> dict:
        payload = self._json("/api/workflow/generate", method="POST",
                             payload={"workflow_id": workflow_id, "input_values": input_values})
        if not payload.get("success", True):
            raise H3Error(f"入队失败：{json.dumps(payload, ensure_ascii=False)[:300]}")
        prompt_id = payload.get("prompt_id") or ""
        if not prompt_id:
            raise H3Error(f"入队未返回 prompt_id：{json.dumps(payload, ensure_ascii=False)[:300]}")
        # 整张节点图没用，只留这三样（见技能实现者清单）
        return {"success": True, "prompt_id": prompt_id,
                "resolved_inputs": payload.get("resolved_inputs") or {}}

    def result(self, prompt_id: str) -> dict:
        query = urllib.parse.urlencode({"prompt_id": prompt_id})
        return self._json(f"/api/workflow/result?{query}")

    def task(self, prompt_id: str) -> dict:
        try:
            return self._json(f"/api/tasks/{urllib.parse.quote(prompt_id)}")
        except H3Error:
            return {}

    def sync_queue(self) -> Any:
        return self._json("/api/tasks/sync-comfy-queue", method="POST", payload={})

    def wait(self, prompt_id: str, *, timeout: float = JOB_TIMEOUT, interval: float = POLL_INTERVAL,
             on_tick: Callable[[float, str], None] | None = None) -> dict:
        deadline = time.monotonic() + timeout
        failures = 0
        while time.monotonic() < deadline:
            try:
                payload = self.result(prompt_id)
                failures = 0
            except H3Error as exc:
                failures += 1
                if failures >= 4:
                    raise H3Error(f"连续 {failures} 次查询失败：{exc}") from None
                time.sleep(interval)
                continue
            if on_tick:
                progress = self.task(prompt_id).get("progress")
                on_tick(time.monotonic(), str(progress if progress is not None else ""))
            if not payload.get("pending", True):
                return payload
            time.sleep(interval)
        raise H3Error(f"任务 {prompt_id} 超时未完成（{timeout:.0f}s）；用同一个 id 查账本可续上")

    def download(self, results: list[dict], out_dir: Path) -> list[Path]:
        out_dir.mkdir(parents=True, exist_ok=True)
        saved: list[Path] = []
        for index, item in enumerate(results or []):
            url = item.get("url") or ""
            if not url:
                continue
            full = url if url.startswith("http") else f"{self.base}{url}"
            suffix = Path(urllib.parse.urlsplit(full).path).suffix or ".bin"
            target = out_dir / f"result_{index + 1}{suffix}"
            status, raw = self._transport(full, {}, None, "GET", 300)
            if status >= 400 or not raw:
                raise H3Error(f"下载结果失败 HTTP {status}：{full}")
            target.write_bytes(raw)
            saved.append(target)
        if not saved:
            raise H3Error("结果里没有可下载的 url")
        return saved


# ── 输入校验（照技能实现者清单）────────────────────────────
def check_input_values(input_values: dict, *, workflow_id: str = "") -> list[str]:
    """返回问题清单（空=可提交）。提交前把能查的都查掉，省一次付费请求。"""
    problems: list[str] = []
    prompt = str(input_values.get("prompt") or "").strip()
    if not prompt:
        problems.append("prompt 为空（六段式英文提示词必填）")
    images = sorted(k for k in input_values if re.fullmatch(r"ref_image_\d+", k))
    audios = sorted(k for k in input_values if re.fullmatch(r"ref_audio_\d+", k))
    if len(images) > MAX_IMAGES:
        problems.append(f"参考图 {len(images)} 张，超过上限 {MAX_IMAGES}")
    if len(audios) > MAX_AUDIO:
        problems.append(f"参考音频 {len(audios)} 条，超过上限 {MAX_AUDIO}")
    if workflow_id == "API-U32" and audios:
        problems.append("API-U32 不接收音频：删掉 ref_audio_* 并清掉提示词里的 <Audio n>")
    for prefix, keys in (("ref_image_", images), ("ref_audio_", audios)):
        expected = [f"{prefix}{i}" for i in range(len(keys))]
        if keys != expected:
            problems.append(f"{prefix}* 必须从 0 连续填：当前 {keys}")
    for key, value in input_values.items():
        if not (key.startswith("ref_image_") or key.startswith("ref_audio_")
                or key.startswith("ref_video_")):
            continue
        if not isinstance(value, str) or not value:
            continue
        if value.startswith(("http://", "https://")):
            host = urllib.parse.urlsplit(value).hostname or ""
            if _LOCAL_HOST.match(host):
                problems.append(f"{key} 是内网/本机地址（{host}），面板会拒绝：先上传或换公网地址")
    for label, pattern in (("图", r"<Picture\s*(\d+)>"), ("音频", r"<Audio\s*(\d+)>")):
        for match in re.finditer(pattern, prompt):
            index = int(match.group(1))
            limit = len(images) if label == "图" else len(audios)
            if index > limit:
                problems.append(f"提示词引用了 {label}{index}，但只提供了 {limit} 个")
    return problems


# ── 编排：自动开机 → 就绪 → 提交 → 落盘 → 续命 ────────────
def resolve_base(*, instance_uuid: str = "", write_env: "Path | None" = None) -> str:
    """取面板端点：环境里没有就开机并从实例详情刷新（端点每次开机都变）。"""
    base = base_from_env()
    if base:
        return base
    if not instance_uuid:
        raise H3Error("没有 ZEALMAN_H3_BASE，也没有 AUTODL_INSTANCE_UUID —— "
                      "要么填端点，要么给实例 uuid 让我开机取")
    import autodl_art  # 同目录

    autodl_art.load_env_file()
    client = autodl_art.AutoDLClient()
    autodl_art.ensure_running(instance_uuid, client=client)
    written = autodl_art.refresh_endpoint(client, instance_uuid, env_path=write_env)
    endpoint = written["updated"].get("ZEALMAN_H3_BASE") or written["previous"].get(
        "ZEALMAN_H3_BASE", "")
    if not endpoint:
        raise H3Error(f"实例 {instance_uuid} 已 running 但没拿到 6008 端点（面板可能还在启动）")
    os.environ["ZEALMAN_H3_BASE"] = endpoint
    return endpoint


def run_job(*, workflow_id: str, input_values: dict, out_dir: Path,
            instance_uuid: str = "", base: str = "", timeout: float = JOB_TIMEOUT,
            interval: float = POLL_INTERVAL, touch_idle: bool = True,
            on_tick: Callable[[float, str], None] | None = None) -> dict:
    problems = check_input_values(input_values, workflow_id=workflow_id)
    if problems:
        raise H3Error("提交前校验未通过：\n  - " + "\n  - ".join(problems))
    endpoint = base or resolve_base(instance_uuid=instance_uuid)
    client = H3Client(endpoint)
    client.ensure_comfy()
    client.free_memory()
    job = client.generate(workflow_id, input_values)
    payload = client.wait(job["prompt_id"], timeout=timeout, interval=interval, on_tick=on_tick)
    saved = client.download(payload.get("results") or [], out_dir)
    if touch_idle and instance_uuid:
        try:
            import autodl_art

            autodl_art.touch_auto_shutdown(instance_uuid)
        except Exception as exc:  # noqa: BLE001 — 续命失败不该毁掉已产出的视频
            print(f"续命失败（不影响成品）：{exc}", file=sys.stderr)
    return {"prompt_id": job["prompt_id"], "endpoint": endpoint,
            "resolved_inputs": job["resolved_inputs"], "paths": [str(p) for p in saved]}


# ── CLI ─────────────────────────────────────────────────────
def cmd_status(args) -> int:
    load_env_file(Path(args.env_file) if args.env_file else None)
    base = base_from_env() or resolve_base(instance_uuid=_env("AUTODL_INSTANCE_UUID"))
    client = H3Client(base)
    print(json.dumps({"base": base, "comfy_running": client.comfy_running()}, ensure_ascii=False))
    return 0


def cmd_ensure(args) -> int:
    load_env_file(Path(args.env_file) if args.env_file else None)
    base = base_from_env() or resolve_base(instance_uuid=_env("AUTODL_INSTANCE_UUID"))
    client = H3Client(base)
    client.ensure_comfy(timeout=args.timeout)
    print(f"✅ ComfyUI 就绪 @ {base}")
    return 0


def cmd_generate(args) -> int:
    load_env_file(Path(args.env_file) if args.env_file else None)
    instance = args.instance or _env("AUTODL_INSTANCE_UUID")
    base = args.base or base_from_env()
    input_values: dict[str, Any] = {"prompt": args.prompt}
    if args.image:
        client_base = base or resolve_base(instance_uuid=instance)
        uploader = H3Client(client_base)
        for index, path in enumerate(args.image[:MAX_IMAGES]):
            input_values[f"ref_image_{index}"] = uploader.upload(Path(path))
        base = client_base
    for pair in args.set or []:
        if "=" not in pair:
            raise H3Error(f"--set 需要 k=v 形式：{pair}")
        key, value = pair.split("=", 1)
        input_values[key.strip()] = value.strip()
    out_dir = Path(args.output).expanduser().resolve()
    result = run_job(workflow_id=args.workflow, input_values=input_values, out_dir=out_dir,
                     instance_uuid=instance, base=base, timeout=args.timeout,
                     interval=args.interval)
    print(json.dumps(result, ensure_ascii=False, indent=1))
    return 0


def _selftest() -> int:
    print("zealman_h3 自检（离线）...", file=sys.stderr)
    assert normalize_base("https://a.b:8443/api/x?y=1") == "https://a.b:8443", "端点规范化"
    assert normalize_base("a.b:8443") == "https://a.b:8443"
    assert normalize_base("") == ""

    assert not check_input_values({"prompt": "hello", "ref_image_0": "a.png"})
    assert check_input_values({"prompt": ""}), "空 prompt 要报"
    assert check_input_values({"prompt": "x", "ref_image_1": "a.png"}), "图必须从 0 连续"
    assert check_input_values({"prompt": "x", "ref_image_0": "http://127.0.0.1/a.png"}), "内网地址要拦"
    assert check_input_values({"prompt": "x  <Picture 2>", "ref_image_0": "a.png"}), "引用了空位要报"
    assert check_input_values({"prompt": "x", "ref_audio_0": "a.mp3"}, workflow_id="API-U32"), "U32 不收音频"

    calls: list[tuple[str, str]] = []

    def fake(url: str, headers: dict, body, method: str, timeout: float):
        calls.append((url, method))
        path = url.split("?")[0]
        if path.endswith("/api/comfy/status"):
            return 200, b'{"running": true}'
        if path.endswith("/api/comfy/proxy/free"):
            return 200, b'{}'
        if path.endswith("/api/workflow/generate"):
            return 200, b'{"success": true, "prompt_id": "p1", "resolved_inputs": {"ref_image_0": "a.png"}}'
        if path.endswith("/api/workflow/result"):
            return 200, b'{"pending": false, "results": [{"url": "/output/v.mp4"}]}'
        if path.endswith("/output/v.mp4"):
            return 200, b"VIDEO"
        raise AssertionError(url)

    import tempfile
    with tempfile.TemporaryDirectory() as td:
        client = H3Client("https://x:8443", fake)
        job = client.generate("API-U08", {"prompt": "p", "ref_image_0": "a.png"})
        assert job == {"success": True, "prompt_id": "p1",
                       "resolved_inputs": {"ref_image_0": "a.png"}}, "只保留三样"
        payload = client.wait("p1", timeout=5, interval=0.01)
        saved = client.download(payload["results"], Path(td))
        assert saved and saved[0].read_bytes() == b"VIDEO", "结果要能落盘"
    print("✅ selftest 通过（端点规范化 / 提交校验 / 入队精简 / 轮询 / 落盘）")
    return 0


def build_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(description="云端 ComfyUI（ZEALMAN-H3 面板）客户端")
    sub = ap.add_subparsers(dest="cmd")

    def common(p):
        p.add_argument("--env-file")
        p.add_argument("--base", help="面板端点（默认 ZEALMAN_H3_BASE）")

    pst = sub.add_parser("status"); common(pst); pst.set_defaults(func=cmd_status)
    pe = sub.add_parser("ensure"); common(pe)
    pe.add_argument("--timeout", type=float, default=300.0)
    pe.set_defaults(func=cmd_ensure)

    pg = sub.add_parser("generate", help="提交任务并等结果")
    common(pg)
    pg.add_argument("--workflow", default=_env("ZEALMAN_WORKFLOW_ID") or DEFAULT_WORKFLOW)
    pg.add_argument("--prompt", required=True)
    pg.add_argument("--image", action="append", help="参考图（可多次，按顺序→ref_image_0..8）")
    pg.add_argument("--instance", help="AutoDL 实例 uuid（没端点时开机取）")
    pg.add_argument("--set", action="append", help="额外输入键，如 --set aspect_ratio=16:9")
    pg.add_argument("-o", "--output", required=True, help="结果落盘目录")
    pg.add_argument("--timeout", type=float, default=JOB_TIMEOUT)
    pg.add_argument("--interval", type=float, default=POLL_INTERVAL)
    pg.set_defaults(func=cmd_generate)

    ps = sub.add_parser("selftest"); ps.set_defaults(func=lambda _a: _selftest())
    return ap


def main() -> int:
    ap = build_parser()
    args = ap.parse_args()
    if not getattr(args, "func", None):
        ap.print_help()
        return 2
    try:
        return args.func(args)
    except H3Error as exc:
        print(f"错误：{exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
