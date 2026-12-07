"""内置 ego 热榜源：注册、inline 白名单、归一化的离线测试（不联网、不开浏览器）。"""
from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def _load(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module


sys.path.insert(0, str(ROOT))
ego_source = _load("easel_ego_source", ROOT / "easel" / "trends" / "ego_source.py")

from easel.trends import management, runner, sources  # noqa: E402


def test_ego_is_a_builtin_source_with_browser_friendly_budget():
    assert "ego-ai" in sources.LABELS
    loaded = {s.id: s for s in sources.load_sources(ROOT, {})}
    ego = loaded["ego-ai"]
    assert ego.type == "python"
    assert Path(str(ego.options["script"])).name == "ego_source.py"
    assert ego.timeout >= 60, "ego 要起浏览器，20 秒默认预算一定不够"
    assert ego.refresh >= 300, "慢源不该跟 5 分钟一轮的 API 源同频"
    assert ego.default is False, "默认不勾：它会开浏览器、耗几十秒"


def test_only_ego_script_is_allowed_to_skip_the_worker():
    loaded = {s.id: s for s in sources.load_sources(ROOT, {})}
    for identifier in ("ego-ai", "weibo"):
        options = sources.expanded_options(loaded[identifier], {})
        if identifier == "ego-ai":
            assert runner._is_inline_script(options) is True
        else:
            assert runner._is_inline_script(options) is False, "只有随包的 ego 采集器能绕过 worker 限额"
    # 用户自己传的脚本（哪怕同名）也不能走 inline
    assert runner._is_inline_script({"script": str(ROOT / "elsewhere" / "ego_source.py")}) is False
    assert runner._is_inline_script({}) is False


def test_describe_marks_ego_as_builtin_so_it_cannot_be_deleted():
    info = management.describe(ROOT, {})
    row = next(item for item in info["sources"] if item["id"] == "ego-ai")
    assert row["builtin"] is True and row["enabled"] is True
    assert row["label"] and "ego" in row["label"].lower()


def test_safe_url_keeps_long_links_and_drops_unusable_ones():
    assert ego_source._safe_url("https://www.bilibili.com/video/BV1xx") is not None
    assert ego_source._safe_url("") is None
    # 头条那种带 ?log_pb={...} 的超长链接必须**原样**保留：早先按 800 字符截断，
    # 尾巴被切掉后协议层判非法，整次采集直接 invalid_response
    long_url = 'https://x.com/a?log_pb={"k":"' + "v" * 900 + '"}'
    kept = ego_source._safe_url(long_url)
    assert kept == long_url, "长链接不许截断"
    assert ego_source._safe_url("javascript:alert(1)") is None


def test_heat_text_formats_and_rejects_garbage():
    assert ego_source._heat_text(2329000) == (2329000.0, "232.9万")
    assert ego_source._heat_text(8600) == (8600.0, "8600")
    assert ego_source._heat_text("") == (None, "")
    assert ego_source._heat_text("不是数字") == (None, "")
    assert ego_source._heat_text(0) == (None, "")


def test_argument_parsing_covers_the_flags_the_builtin_passes():
    options = ego_source._parse(["--limit", "40", "--timeout", "90"])
    assert options["limit"] == 40 and options["timeout"] == 90
    assert options["channels"] == list(ego_source.DEFAULT_CHANNELS)
    assert ego_source._parse(["--channels", "weibo,bilibili"])["channels"] == ["weibo", "bilibili"]
    assert ego_source._parse(["--timeout", "9999"])["timeout"] == 115, "超时要有上限，别把 web 请求拖死"
    try:
        ego_source._parse(["--nope"])
    except SystemExit:
        pass
    else:  # pragma: no cover
        raise AssertionError("未知参数应当直接拒绝")
