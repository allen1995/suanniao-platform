#!/usr/bin/env python3
"""autodl_art.py — AutoDL.Art 应用实例客户端（开机轮询 / 端点写回 / 空闲自动关机）。

按量计费的 GPU 容器：**开机就在烧钱**，跑完必须关。三件实测事实（来自
autodl-art-app 技能与顶层项目 pipeline/lib/autodl.py，勿凭直觉改）：

1. 鉴权头是裸 token，**没有 `Bearer ` 前缀**；
2. 失败也返回 HTTP 200，成功只看响应体 `code == "Success"`；
3. **端点每次开机都会变**，不能写死；必须 running 之后才读得到端口。

典型用法（视频渠道在提交任务前后自动做这些）：

    autodl_art.py status  --uuid pro-xxx
    autodl_art.py ensure  --uuid pro-xxx            # 没开就开，轮询到 running，写回端点
    autodl_art.py endpoint --uuid pro-xxx --port 6008 --write-env .env
    autodl_art.py off     --uuid pro-xxx
    autodl_art.py idle    --uuid pro-xxx            # 空闲计时：到点自动关机（可续命）
    autodl_art.py touch   --uuid pro-xxx            # 有任务在跑 → 续命，别被关掉

环境变量（或项目 .env）：
    AUTODL_ART_TOKEN        控制台 → 账号 → 设置 → 开发者 Token（必需）
    AUTODL_ART_BASE         默认 https://www.autodl.art
    AUTODL_INSTANCE_UUID    默认操作的实例
    AUTODL_IDLE_MINUTES     空闲多少分钟自动关机（默认 10）
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import threading
import time
import urllib.error
import urllib.request
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable
from urllib.parse import urlencode

DEFAULT_BASE = "https://www.autodl.art"
API_PREFIX = "/api/v1/adl_dev/dev/instance/pro"
DEFAULT_IDLE_MINUTES = 10.0

#: transport(url, headers, body) -> 响应 dict；测试注入假函数。
Transport = Callable[[str, dict, "dict | None"], dict]


class AutoDLError(RuntimeError):
    """API 返回 code != Success，或本地缺配置。"""


@dataclass
class Instance:
    uuid: str
    status: str = ""
    name: str = ""
    app: str = ""
    region: str = ""
    gpu: str = ""
    raw: dict = field(default_factory=dict)


@dataclass
class InstanceDetail(Instance):
    price_cny_per_hour: float = 0.0
    endpoints: dict = field(default_factory=dict)
    ssh: dict = field(default_factory=dict)


# ── 配置 ────────────────────────────────────────────────────
def _repo_root() -> Path:
    return Path(os.environ.get("EASEL_ROOT") or Path.cwd()).resolve()


def load_env_file(path: Path | None = None) -> None:
    """把项目 .env 读进 os.environ（已存在的不覆盖）。"""
    target = path or next((d / ".env" for d in (_repo_root(), *_repo_root().parents)
                           if (d / ".env").is_file()), None)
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
        key = key.strip()
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in {"'", '"'}:
            value = value[1:-1]
        if key and key not in os.environ:
            os.environ[key] = value


def _env(name: str, default: str = "") -> str:
    return (os.environ.get(name) or default).strip()


def _token() -> str:
    tok = _env("AUTODL_ART_TOKEN")
    if not tok:
        raise AutoDLError("没有 AUTODL_ART_TOKEN（AutoDL 控制台 → 账号 → 设置 → 开发者 Token）")
    return tok


def _urllib_transport(url: str, headers: dict, body: "dict | None") -> dict:
    data = None if body is None else json.dumps(body).encode("utf-8")
    hdrs = {**headers}
    if data is not None:
        hdrs["Content-Type"] = "application/json"
    req = urllib.request.Request(url, data=data, headers=hdrs,
                                 method="POST" if data is not None else "GET")
    try:
        with urllib.request.urlopen(req, timeout=60) as resp:
            return json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:  # 文档说失败也是 200；真非 200 就把正文带出来
        tail = ""
        try:
            tail = exc.read().decode("utf-8", "replace")[-300:]
        except Exception:  # noqa: BLE001
            pass
        raise AutoDLError(f"HTTP {exc.code} {tail}") from None
    except (urllib.error.URLError, TimeoutError) as exc:
        raise AutoDLError(f"{type(exc).__name__}: {exc}") from None


# ── 客户端 ──────────────────────────────────────────────────
class AutoDLClient:
    def __init__(self, transport: Transport | None = None, *, base: str | None = None,
                 timeout_s: float = 900.0):
        self._transport = transport or _urllib_transport
        self._base = (base or _env("AUTODL_ART_BASE", DEFAULT_BASE)).rstrip("/")
        self._timeout = timeout_s

    def _url(self, path: str, query: dict | None = None) -> str:
        url = f"{self._base}{API_PREFIX}{path}"
        return f"{url}?{urlencode(query)}" if query else url

    def call(self, path: str, *, method: str = "POST", payload: "dict | None" = None) -> Any:
        url = self._url(path, payload if method == "GET" else None)
        resp = self._transport(url, {"Authorization": _token()},
                               None if method == "GET" else (payload or {}))
        code = str((resp or {}).get("code") or "")
        if code != "Success":
            raise AutoDLError(f"{code or '未知错误'}：{(resp or {}).get('msg') or ''}")
        return (resp or {}).get("data")

    # 读
    def list_instances(self, page: int = 1, size: int = 20) -> list[Instance]:
        data = self.call("/list", payload={"page_index": page, "page_size": size}) or {}
        rows = data.get("list") if isinstance(data, dict) else data
        return [Instance(
            uuid=str(r.get("instance_uuid") or r.get("uuid") or ""),
            status=str(r.get("status") or ""),
            name=str(r.get("instance_name") or ""),
            app=str(r.get("application_name") or ""),
            region=str(r.get("region_sign") or ""),
            gpu=str(r.get("snapshot_gpu_alias_name") or ""),
            raw=r) for r in rows or []]

    def snapshot(self, uuid: str) -> InstanceDetail:
        data = self.call("/snapshot", method="GET", payload={"instance_uuid": uuid}) or {}
        return _detail(data, uuid=uuid)

    def status(self, uuid: str) -> str:
        return str(self.call("/status", method="GET", payload={"instance_uuid": uuid}) or "").strip().lower()

    # 写
    def power_on(self, uuid: str) -> None:
        self.call("/power_on", payload={"instance_uuid": uuid, "payload": "gpu"})

    def power_off(self, uuid: str) -> None:
        self.call("/power_off", payload={"instance_uuid": uuid})

    def release(self, uuid: str) -> None:
        """释放 = 销毁（系统盘数据盘都没了）。调用方须先关机并二次确认。"""
        self.call("/release", payload={"instance_uuid": uuid})

    # 等
    def wait_until(self, uuid: str, want: str = "running", *, timeout_s: float | None = None,
                   interval_s: float = 5.0, on_tick: Callable[[str, float], None] | None = None) -> str:
        want = want.strip().lower()
        deadline = time.monotonic() + float(timeout_s or self._timeout)
        last = ""
        while time.monotonic() < deadline:
            last = self.status(uuid)
            if on_tick:
                on_tick(last, max(0.0, deadline - time.monotonic()))
            if last == want:
                return last
            time.sleep(interval_s)
        raise AutoDLError(
            f"等 {uuid} 变成 {want} 超时（最后状态 {last or '未知'}）。"
            f"若长期停在 starting/queued，多半是**该区域暂时没有空闲 GPU**："
            f"稍后重试，或换 data_center / 规格再创建。")


RUNNING_STATES = {"running", "running_gpu"}


def ensure_running(uuid: str, *, client: AutoDLClient | None = None,
                   timeout_s: float = 900.0, poll_s: float = 5.0,
                   on_tick: Callable[[str, float], None] | None = None) -> str:
    """没开就开；已开直接返回。返回最终状态字符串。

    开机请求本身在缺 GPU 时可能直接报错（RequestParameterIsWrong / 资源不足），
    也可能接受了却长时间停在 starting —— 两条路径都在这里收敛成同一条可读错误。
    """
    cli = client or AutoDLClient()
    status = cli.status(uuid)
    if status in RUNNING_STATES:
        return status
    try:
        cli.power_on(uuid)
    except AutoDLError as exc:
        raise AutoDLError(f"开机失败：{exc}") from None
    return cli.wait_until(uuid, "running", timeout_s=timeout_s, interval_s=poll_s,
                          on_tick=on_tick)


# ── 端点 ────────────────────────────────────────────────────
def _detail(data: dict, uuid: str = "") -> InstanceDetail:
    payg = data.get("payg_price")
    price = round(float(payg) / 1000.0, 4) if isinstance(payg, (int, float)) else 0.0
    endpoints: dict[str, str] = {}
    for port, key in (("6006", "service_6006_domain"), ("6008", "service_6008_domain"),
                      ("jupyter", "jupyter_domain")):
        value = data.get(key)
        if value:
            endpoints[port] = str(value).rstrip("/")
    return InstanceDetail(
        uuid=str(data.get("instance_uuid") or uuid or ""),
        status=str(data.get("status") or ""),
        name=str(data.get("instance_name") or data.get("name") or ""),
        app=str(data.get("application_name") or ""),
        region=str(data.get("region_sign") or ""),
        gpu=str(data.get("snapshot_gpu_alias_name") or ""),
        raw=data,
        price_cny_per_hour=price,
        endpoints=endpoints,
        ssh={"command": str(data.get("ssh_command") or ""), "port": data.get("ssh_port")})


def apply_endpoints(detail: InstanceDetail, *, env_path: "Path | None" = None,
                    mapping: "dict[str, str] | None" = None) -> dict:
    """把端点写回 `.env`；只改目标键，值没变就不动文件（幂等）。"""
    table = mapping or {"6008": "ZEALMAN_H3_BASE"}
    target = Path(env_path) if env_path else _repo_root() / ".env"
    old_text = target.read_text(encoding="utf-8-sig") if target.exists() else ""
    updated: dict[str, str] = {}
    previous: dict[str, str] = {}
    for port, key in table.items():
        value = detail.endpoints.get(port)
        if not value:
            continue
        for raw in old_text.splitlines():
            line = raw.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            k, v = line.split("=", 1)
            if k.strip() == key:
                previous[key] = v.strip()
                break
        else:
            previous[key] = ""
        if previous.get(key) == value:
            continue
        _write_env_key(target, key, value, old_text)
        old_text = target.read_text(encoding="utf-8-sig")
        updated[key] = value
    return {"updated": updated, "previous": previous, "changed": bool(updated)}


def _write_env_key(path: Path, key: str, value: str, old_text: str) -> None:
    lines = old_text.splitlines()
    replaced = False
    for index, raw in enumerate(lines):
        stripped = raw.strip()
        if stripped.startswith("#") or "=" not in stripped:
            continue
        if stripped.split("=", 1)[0].strip() == key:
            lines[index] = f"{key}={value}"
            replaced = True
            break
    if not replaced:
        lines.append(f"{key}={value}")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def refresh_endpoint(client: "AutoDLClient | None" = None, uuid: str = "",
                     *, env_path: "Path | None" = None, port: str = "6008",
                     key: str = "ZEALMAN_H3_BASE") -> dict:
    cli = client or AutoDLClient()
    if not uuid:
        raise AutoDLError("没有实例 uuid，无法刷新端点")
    detail = cli.snapshot(uuid)
    if port not in detail.endpoints:
        raise AutoDLError(f"实例 {uuid} 状态 {detail.status or '未知'}，没有 {port} 端点"
                          f"（端点只在 running 之后才分配，先 ensure）")
    return apply_endpoints(detail, env_path=env_path, mapping={port: key})


# ── 空闲自动关机 ────────────────────────────────────────────
_AUTO: dict[str, dict] = {}
_AUTO_LOCK = threading.Lock()


def _state_file() -> Path:
    return _repo_root() / "outputs" / "_autodl" / "timers.json"


def _persist() -> None:
    with _AUTO_LOCK:
        records = {u: {"deadline": v["deadline"], "minutes": v["minutes"]} for u, v in _AUTO.items()}
    path = _state_file()
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(records, ensure_ascii=False, indent=1), encoding="utf-8")
    except OSError:
        pass


def _arm(uuid: str, deadline: float, minutes: float,
         client: "AutoDLClient | None" = None) -> None:
    cli = client or AutoDLClient()
    delay = max(0.0, deadline - time.time())

    def _fire() -> None:
        try:
            cli.power_off(uuid)
        except AutoDLError as exc:
            print(f"自动关机失败（{uuid}）：{exc}", file=sys.stderr)
        finally:
            with _AUTO_LOCK:
                _AUTO.pop(uuid, None)
            _persist()

    timer = threading.Timer(delay, _fire)
    timer.daemon = True
    timer.start()
    with _AUTO_LOCK:
        old = _AUTO.get(uuid)
        if old:
            old["timer"].cancel()
        _AUTO[uuid] = {"timer": timer, "deadline": deadline, "minutes": minutes}


def _read_state() -> dict:
    try:
        path = _state_file()
        if not path.is_file():
            return {}
        data = json.loads(path.read_text(encoding="utf-8-sig")) or {}
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def _clear_state(uuid: str) -> None:
    data = _read_state()
    if data.pop(uuid, None) is not None:
        path = _state_file()
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
        except OSError:
            pass


def watch(uuid: str, *, step_s: float = 15.0, client: "AutoDLClient | None" = None) -> str:
    """看门狗：等到期就关机。**每一步都重读状态文件**，所以别的进程 touch 能续命。

    必须能脱离父进程独立活（一次性 CLI 的线程会随进程退出消失，`idle` 用子进程跑这个）。
    """
    cli = client or AutoDLClient()
    while True:
        record = _read_state().get(uuid)
        if not record:
            return "cancelled"
        try:
            deadline = float(record.get("deadline") or 0)
        except (TypeError, ValueError):
            _clear_state(uuid)
            return "invalid"
        left = deadline - time.time()
        if left <= 0:
            cli.power_off(uuid)
            _clear_state(uuid)
            return "fired"
        time.sleep(max(0.5, min(step_s, left)))


def spawn_watchdog(uuid: str, minutes: float) -> dict:
    """把看门狗放到**独立子进程**里跑，父进程退出也不影响。"""
    import subprocess

    deadline = time.time() + minutes * 60.0
    _write_state_record(uuid, deadline, minutes)
    cmd = [sys.executable, str(Path(__file__).resolve()), "watch", "--uuid", uuid]
    try:
        proc = subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                stdin=subprocess.DEVNULL, start_new_session=True, close_fds=True)
        return {"uuid": uuid, "deadline": deadline, "minutes": minutes, "pid": proc.pid}
    except OSError as exc:
        # 起不了子进程就退回进程内定时器（长驻宿主里仍然有效）
        _arm(uuid, deadline, minutes)
        return {"uuid": uuid, "deadline": deadline, "minutes": minutes,
                "pid": None, "fallback": f"{type(exc).__name__}: {exc}"}


def _write_state_record(uuid: str, deadline: float, minutes: float) -> None:
    data = _read_state()
    data[uuid] = {"deadline": deadline, "minutes": minutes}
    path = _state_file()
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
    except OSError:
        pass


def set_auto_shutdown(uuid: str, minutes: float, *, client: "AutoDLClient | None" = None) -> dict:
    """到点自动关机；会落盘，进程重启后由 reload 重装。"""
    if minutes <= 0:
        raise ValueError("minutes 必须大于 0")
    deadline = time.time() + minutes * 60.0
    _arm(uuid, deadline, minutes, client=client)
    _persist()
    return {"uuid": uuid, "deadline": deadline, "minutes": minutes}


def touch_auto_shutdown(uuid: str, *, extend_minutes: float | None = None,
                        client: "AutoDLClient | None" = None) -> dict:
    """续命：每跑完一步调一次。**改的是状态文件**，所以脱离进程的看门狗也能看到。"""
    extend = extend_minutes if extend_minutes is not None else _idle_minutes()
    record = _read_state().get(uuid) or {}
    try:
        deadline = float(record.get("deadline") or time.time())
    except (TypeError, ValueError):
        deadline = time.time()
    left = (deadline - time.time()) / 60.0
    minutes = max(extend, left + extend)
    new_deadline = time.time() + minutes * 60.0
    _write_state_record(uuid, new_deadline, minutes)
    with _AUTO_LOCK:
        if uuid in _AUTO:   # 进程内也挂了定时器就一起推后
            _arm(uuid, new_deadline, minutes, client=client)
    return {"uuid": uuid, "deadline": new_deadline, "minutes": round(minutes, 2)}


def cancel_auto_shutdown(uuid: str) -> bool:
    with _AUTO_LOCK:
        cur = _AUTO.pop(uuid, None)
    if not cur:
        return False
    cur["timer"].cancel()
    _persist()
    return True


def auto_shutdown_status() -> dict:
    now = time.time()
    with _AUTO_LOCK:
        live = {u: {"deadline": v["deadline"], "minutes": v["minutes"]} for u, v in _AUTO.items()}
    if live:
        return {u: {**v, "remaining_s": max(0, int(v["deadline"] - now))} for u, v in live.items()}
    try:
        path = _state_file()
        if not path.is_file():
            return {}
        data = json.loads(path.read_text(encoding="utf-8-sig")) or {}
        return {u: {**v, "remaining_s": max(0, int(float(v.get("deadline") or 0) - now))}
                for u, v in data.items()}
    except (OSError, ValueError):
        return {}


def reload_auto_shutdowns(*, client: "AutoDLClient | None" = None) -> dict:
    """进程启动时调：落盘的定时器重新挂上，已过期的立刻关机。"""
    try:
        path = _state_file()
        if not path.is_file():
            return {"rearmed": 0, "fired": 0}
        data = json.loads(path.read_text(encoding="utf-8-sig")) or {}
    except (OSError, ValueError):
        return {"rearmed": 0, "fired": 0}
    rearmed = fired = 0
    now = time.time()
    for uuid, rec in data.items():
        try:
            deadline = float(rec.get("deadline") or 0)
            minutes = float(rec.get("minutes") or 0)
        except (TypeError, ValueError):
            continue
        if deadline <= now:
            fired += 1
        else:
            rearmed += 1
        _arm(uuid, deadline, minutes, client=client)
    _persist()
    return {"rearmed": rearmed, "fired": fired}


def _idle_minutes() -> float:
    raw = _env("AUTODL_IDLE_MINUTES")
    try:
        value = float(raw) if raw else DEFAULT_IDLE_MINUTES
    except ValueError:
        value = DEFAULT_IDLE_MINUTES
    return value if value > 0 else DEFAULT_IDLE_MINUTES


# ── CLI ─────────────────────────────────────────────────────
def _uuid_from(args) -> str:
    value = args.uuid or _env("AUTODL_INSTANCE_UUID")
    if not value:
        raise AutoDLError("缺 --uuid（或设 AUTODL_INSTANCE_UUID）")
    return value


def cmd_whoami(args) -> int:
    load_env_file()
    client = AutoDLClient()
    instances = client.list_instances()
    print(f"✅ 鉴权通过，实例 {len(instances)} 台")
    for inst in instances:
        print(f"  {inst.uuid}  {inst.status:<12} {inst.gpu:<14} {inst.name}")
    return 0


def cmd_status(args) -> int:
    load_env_file()
    print(AutoDLClient().status(_uuid_from(args)) or "未知")
    return 0


def cmd_ensure(args) -> int:
    load_env_file()
    uuid = _uuid_from(args)
    last = {"state": ""}

    def tick(state: str, left: float) -> None:
        if state != last["state"]:
            print(f"  …{state or '未知'}（剩余 {left/60:.1f} 分钟预算）", file=sys.stderr)
            last["state"] = state

    state = ensure_running(uuid, timeout_s=args.timeout, poll_s=args.interval, on_tick=tick)
    detail = AutoDLClient().snapshot(uuid)
    endpoint = detail.endpoints.get(args.port, "")
    print(f"✅ {uuid} = {state}" + (f"  端点 {endpoint}" if endpoint else "  （暂无端点）"))
    if args.write_env and endpoint:
        print(json.dumps(apply_endpoints(
            detail, env_path=Path(args.write_env), mapping={args.port: args.env_key}),
            ensure_ascii=False))
    return 0


def cmd_endpoint(args) -> int:
    load_env_file()
    detail = AutoDLClient().snapshot(_uuid_from(args))
    endpoint = detail.endpoints.get(args.port, "")
    if not endpoint:
        raise AutoDLError(f"{args.uuid} 没有 {args.port} 端点（先 ensure 开机）")
    print(endpoint)
    if args.write_env:
        print(json.dumps(apply_endpoints(
            detail, env_path=Path(args.write_env), mapping={args.port: args.env_key}),
            ensure_ascii=False))
    return 0


def cmd_on(args) -> int:
    load_env_file()
    return cmd_ensure(argparse.Namespace(**vars(args), write_env=None, env_key="ZEALMAN_H3_BASE"))


def cmd_off(args) -> int:
    load_env_file()
    AutoDLClient().power_off(_uuid_from(args))
    print(f"✅ 已关机 {args.uuid or os.environ.get('AUTODL_INSTANCE_UUID')}（停止计费）")
    return 0


def cmd_idle(args) -> int:
    """空闲计时：默认起一个**脱离进程的看门狗**；--touch 则续命。"""
    load_env_file()
    uuid = _uuid_from(args)
    if args.touch:
        print(json.dumps(touch_auto_shutdown(uuid, extend_minutes=args.minutes), ensure_ascii=False))
    else:
        print(json.dumps(spawn_watchdog(uuid, args.minutes), ensure_ascii=False))
    return 0


def cmd_watch(args) -> int:
    """看门狗本体（被 idle 起的子进程调用）：等到期就关机。"""
    load_env_file()
    outcome = watch(_uuid_from(args), step_s=args.step)
    if outcome == "fired":
        print(f"已自动关机 {args.uuid or os.environ.get('AUTODL_INSTANCE_UUID')}（停止计费）")
    return 0


def cmd_timers(args) -> int:
    print(json.dumps(auto_shutdown_status(), ensure_ascii=False, indent=1))
    if args.reload:
        print(json.dumps(reload_auto_shutdowns(), ensure_ascii=False))
    return 0


def _selftest() -> int:
    """离线自检：鉴权头、Success 判定、启动轮询、自动关机计时。"""
    calls: list[tuple[str, dict]] = []
    states = {"value": "stopped"}

    def fake(url: str, headers: dict, body: "dict | None") -> dict:
        calls.append((url, headers))
        path = url.split("?")[0]
        if path.endswith("/status"):
            return {"code": "Success", "data": states["value"]}
        if path.endswith("/power_on"):
            states["value"] = "running"
            return {"code": "Success", "data": None}
        if path.endswith("/power_off"):
            states["value"] = "stopped"
            return {"code": "Success", "data": None}
        if path.endswith("/snapshot"):
            return {"code": "Success", "data": {
                "status": "running", "service_6008_domain": "https://x:8443",
                "payg_price": 1680}}
        raise AssertionError(url)

    os.environ["AUTODL_ART_TOKEN"] = "t0ken"
    client = AutoDLClient(fake, base="https://fake")
    assert ensure_running("pro-x", client=client, poll_s=0.01) == "running"
    assert calls and calls[0][1]["Authorization"] == "t0ken", "鉴权头不能带 Bearer"
    assert any(u.endswith("/power_on") for u, _ in calls)

    def failing(url: str, headers: dict, body: "dict | None") -> dict:
        return {"code": "AuthorizeFailed", "msg": "登录超时"}

    try:
        AutoDLClient(failing, base="https://fake").status("pro-x")
        raise AssertionError("code != Success 必须抛错")
    except AutoDLError as exc:
        assert "AuthorizeFailed" in str(exc)

    detail = _detail({"status": "running", "service_6008_domain": "https://e:8443/",
                      "payg_price": 1680}, uuid="pro-x")
    assert detail.endpoints["6008"] == "https://e:8443", "端点去尾斜杠"
    assert detail.price_cny_per_hour == 1.68, "payg_price 单位是 0.001 元"

    import tempfile
    with tempfile.TemporaryDirectory() as td:
        env = Path(td) / ".env"
        env.write_text("ZEALMAN_H3_BASE=https://old\nOTHER=1\n", encoding="utf-8")
        result = apply_endpoints(detail, env_path=env, mapping={"6008": "ZEALMAN_H3_BASE"})
        assert result["changed"] and "https://e:8443" in env.read_text(encoding="utf-8")
        assert "OTHER=1" in env.read_text(encoding="utf-8"), "其它行必须保留"
        again = apply_endpoints(detail, env_path=env, mapping={"6008": "ZEALMAN_H3_BASE"})
        assert not again["changed"], "值没变就不动文件"

    record = set_auto_shutdown("pro-x", 0.02, client=client)
    assert record["minutes"] == 0.02
    assert "pro-x" in auto_shutdown_status()
    assert cancel_auto_shutdown("pro-x")

    print("✅ selftest 通过（鉴权头 / Success 判定 / 开机轮询 / 端点写回 / 自动关机）")
    return 0


def build_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(description="AutoDL.Art 实例：开机轮询 / 端点写回 / 空闲自动关机")
    sub = ap.add_subparsers(dest="cmd")

    def add_uuid(p, required=False):
        p.add_argument("--uuid", required=required, help="实例 uuid（或 AUTODL_INSTANCE_UUID）")

    sub.add_parser("whoami").set_defaults(func=cmd_whoami)

    ps = sub.add_parser("status"); add_uuid(ps); ps.set_defaults(func=cmd_status)

    pe = sub.add_parser("ensure", help="没开就开，轮询到 running")
    add_uuid(pe)
    pe.add_argument("--timeout", type=float, default=900.0, help="等待预算秒（默认 900）")
    pe.add_argument("--interval", type=float, default=5.0, help="轮询间隔秒")
    pe.add_argument("--port", default="6008")
    pe.add_argument("--env-key", dest="env_key", default="ZEALMAN_H3_BASE")
    pe.add_argument("--write-env", dest="write_env", help="把端点写回该 .env")
    pe.set_defaults(func=cmd_ensure)

    po = sub.add_parser("on", help="开机（= ensure）")
    add_uuid(po)
    po.add_argument("--timeout", type=float, default=900.0)
    po.add_argument("--interval", type=float, default=5.0)
    po.add_argument("--port", default="6008")
    po.add_argument("--env-key", dest="env_key", default="ZEALMAN_H3_BASE")
    po.set_defaults(func=cmd_on)

    pf = sub.add_parser("off", help="关机（停止计费）"); add_uuid(pf); pf.set_defaults(func=cmd_off)

    pn = sub.add_parser("endpoint", help="读外网端点")
    add_uuid(pn)
    pn.add_argument("--port", default="6008", choices=["6006", "6008", "jupyter"])
    pn.add_argument("--env-key", dest="env_key", default="ZEALMAN_H3_BASE")
    pn.add_argument("--write-env", dest="write_env")
    pn.set_defaults(func=cmd_endpoint)

    pi = sub.add_parser("idle", help="空闲计时自动关机 / 续命")
    add_uuid(pi)
    pi.add_argument("--minutes", type=float, default=None, help="分钟（默认 AUTODL_IDLE_MINUTES）")
    pi.add_argument("--touch", action="store_true", help="续命而不是重新计时")
    pi.set_defaults(func=cmd_idle)

    pt = sub.add_parser("timers", help="查看/重装落盘的定时器")
    pt.add_argument("--reload", action="store_true")
    pt.set_defaults(func=cmd_timers)

    pw = sub.add_parser("watch", help="看门狗本体（idle 起的子进程调用）")
    add_uuid(pw)
    pw.add_argument("--step", type=float, default=15.0, help="重读状态文件的间隔秒")
    pw.set_defaults(func=cmd_watch)

    pst = sub.add_parser("selftest"); pst.set_defaults(func=lambda _a: _selftest())
    return ap


def main() -> int:
    ap = build_parser()
    args = ap.parse_args()
    if not getattr(args, "func", None):
        ap.print_help()
        return 2
    if getattr(args, "minutes", None) is None and getattr(args, "cmd", "") == "idle":
        args.minutes = _idle_minutes()
    try:
        return args.func(args)
    except AutoDLError as exc:
        print(f"错误：{exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
