"""自定义数据源 / AI 判定的离线测试。

全部离线：不发网络请求、不起 ego 浏览器、不碰真的 outputs —— 注册表落在
tmp_path，抓取用 fake `fetch_json` 注入。
"""
from __future__ import annotations

import importlib.util
import json
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / "skills" / "shared" / "scripts"


def _load(name: str):
    """按文件路径加载 skills/shared/scripts/<name>.py（不进 sys.path 也不污染包）。"""
    spec = importlib.util.spec_from_file_location(name, SCRIPTS / f"{name}.py")
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


@pytest.fixture()
def trends(tmp_path, monkeypatch):
    """trend_sources 模块 + 指向 tmp 的注册表（保证不写坏真的 outputs）。"""
    module = _load("trend_sources")
    monkeypatch.setattr(module, "REGISTRY_PATH", tmp_path / "sources.json")
    return module


@pytest.fixture()
def ego(tmp_path, monkeypatch):
    return _load("ego_trends")


# ---------------------------------------------------------------- AI 判定


@pytest.mark.parametrize("text", ["TRAILER", "MAIL", "DETAILS", "weekly report"])
def test_match_ai_ignores_ai_inside_english_words(trends, text):
    """TRAILER / MAIL / DETAILS 里的 AI 是字母组合，不是话题。"""
    result = trends.match_ai(text)
    assert result["is_ai"] is False
    assert "AI" not in result["strong"]


@pytest.mark.parametrize("text", ["AI芯片出口新规", "AI-powered 剪辑工具", "AI"])
def test_match_ai_hits_chinese_and_hyphen_forms(trends, text):
    """中文紧跟、连字符紧跟都必须算命中（\\b 在中文上不可靠，走显式边界）。"""
    result = trends.match_ai(text)
    assert result["is_ai"] is True
    assert "AI" in result["strong"]


def test_match_ai_negation_is_not_a_topic(trends):
    """标题里明确说「不是 AI」的，AI 只是被否定的词。"""
    assert trends.match_ai("这不是AI")["is_ai"] is False
    assert trends.match_ai("Not AI, just a spreadsheet")["is_ai"] is False
    # 但 AI 与别的强词同时出现时，否定式不该误伤
    assert trends.match_ai("大模型不是万能药")["is_ai"] is True


def test_match_ai_entity_terms_catch_missing_keywords(trends):
    """关键词表漏掉的英文标题靠实体词兜住。"""
    result = trends.match_ai("Sam Altman is mad your PC can't run local models")
    assert result["is_ai"] is True
    assert "Sam Altman" in result["entity"]
    assert result["strong"] == []


# ---------------------------------------------------------------- 归一化 / 打分


def test_normalize_row_protocol_shape(trends):
    row = trends.normalize("weibo", "  大模型价格战开打  ", url="https://weibo.com/1",
                           raw_heat=1234, author="机器之心", extra={"rank": 3})
    assert set(row) == {"source", "title", "url", "raw_heat", "pub", "author",
                        "kw", "entity", "weak", "is_ai", "extra"}
    assert row["source"] == "weibo"
    assert row["title"] == "大模型价格战开打"
    assert row["raw_heat"] == 1234.0
    assert row["is_ai"] is True
    assert "大模型" in row["kw"]
    assert row["extra"] == {"rank": 3}
    assert trends.is_authority("机器之心") is True
    assert trends.is_authority("路人甲") is False


def test_normalize_marks_non_ai_rows(trends):
    row = trends.normalize("weibo", "周末去哪儿玩", raw_heat=10)
    assert row["is_ai"] is False
    assert row["kw"] == [] and row["entity"] == []


def test_heat_and_score_are_range_bounded(trends):
    assert trends._num("118万") == 1_180_000.0
    assert trends._num("3.2w") == 32_000.0
    assert trends._num("1,234") == 1234.0
    assert trends._num(None) == 0.0
    rows = [trends.normalize("weibo", "AI 芯片出口新规", raw_heat=100),
            trends.normalize("toutiao", " ai芯片出口新规 ", raw_heat=80),
            trends.normalize("weibo", "今天天气不错", raw_heat=1)]
    scored = trends.score_rows(rows)
    assert len(scored) == 2, "同标题跨源要合并"
    assert scored[0]["extra"]["cover"] == 2
    assert scored[0]["score"] >= scored[1]["score"]
    assert all(0 <= r["score"] <= 100 for r in scored)


# ---------------------------------------------------------------- 注册表


def test_registry_roundtrip_in_tmp_dir(trends, tmp_path):
    reg = trends.load_registry()
    assert reg["schema_version"] == trends.SCHEMA_VERSION
    # 内置源清单只断言「代码里声明的那几个都在」，不写死数量/顺序：
    # 以后再加一级备源不用回来改测试
    assert [s["id"] for s in reg["sources"]] == [b["id"] for b in trends.BUILTIN_SOURCES]
    assert {"ego-cn", "60s", "xxapi-hot"} <= {s["id"] for s in reg["sources"]}
    assert all(s.get("builtin") for s in reg["sources"])
    assert (tmp_path / "sources.json").is_file(), "首次读取应落盘"

    item = trends.add_source({"id": "my-list", "kind": "http", "label": "我的榜单",
                              "params": {"url": "https://example.com/api",
                                         "items_path": "data.list"}})
    assert item["enabled"] is True and item["added_at"]
    listed = {s["id"]: s for s in trends.list_sources()}
    assert "my-list" in listed
    assert listed["my-list"]["params"]["items_path"] == "data.list"

    # 落盘后重新读一遍，内容仍在
    again = trends.load_registry()
    assert "my-list" in [s["id"] for s in again["sources"]]

    removed = trends.remove_source("my-list")
    assert removed["id"] == "my-list"
    assert "my-list" not in [s["id"] for s in trends.list_sources()]


def test_registry_rejects_duplicates_and_builtin_removal(trends):
    with pytest.raises(ValueError):
        trends.add_source({"id": "ego-cn", "kind": "ego", "label": "覆盖内置",
                           "params": {}})
    with pytest.raises(ValueError):
        trends.remove_source("60s")
    with pytest.raises(ValueError):
        trends.add_source({"id": "bad id!", "kind": "http", "params": {"url": "x"}})
    with pytest.raises(ValueError):
        trends.add_source({"id": "no-url", "kind": "http", "params": {}})
    with pytest.raises(ValueError):
        trends.add_source({"id": "no-path", "kind": "file", "params": {}})

    # 内置源可以禁用
    trends.set_enabled("60s", False)
    listed = {s["id"]: s for s in trends.list_sources()}
    assert listed["60s"]["enabled"] is False
    enabled_ids = [s["id"] for s in trends.list_sources(only_enabled=True)]
    assert "60s" not in enabled_ids and "ego-cn" in enabled_ids


# ---------------------------------------------------------------- collect 全链路


def _fake_fetch(url, headers=None, timeout=20):
    """假抓取：ok 源返回可去重的清单，bad 源直接抛错。"""
    if "bad" in url:
        raise OSError("boom")
    if "second" in url:
        return {"data": [{"title": "AI 编程助手实测", "hot": 500, "url": "https://b/1"},
                         {"title": "周末去哪玩", "hot": 9}]}
    return {"data": [{"title": "AI 编程助手实测", "hot": 1000, "url": "https://a/1"},
                     {"title": "大模型价格战", "hot": 800, "url": "https://a/2"}]}


def _register_http(trends, sid: str, url: str) -> None:
    trends.add_source({"id": sid, "kind": "http", "label": sid,
                       "params": {"url": url, "items_path": "data"}})


def test_collect_normalizes_dedupes_sorts_and_isolates(trends):
    _register_http(trends, "fake-a", "https://example.test/a")
    _register_http(trends, "fake-b", "https://example.test/second")
    _register_http(trends, "fake-bad", "https://example.test/bad")

    payload = trends.collect(ids=["fake-a", "fake-b", "fake-bad"],
                            fetch_json=_fake_fetch)

    # 单源异常隔离：坏源只进 errors，不中断其它源
    assert payload["counts"]["fake-bad"] == 0
    assert any("fake-bad" in e for e in payload["errors"])
    # 归一化：4 条原始行
    assert payload["total_rows"] == 4
    # 跨源去重 + 非 AI 过滤："周末去哪玩" 被丢，"AI 编程助手实测" 合并成一条
    titles = [r["title"] for r in payload["rows"]]
    assert titles == ["AI 编程助手实测", "大模型价格战"]
    assert payload["rows"][0]["extra"]["cover"] == 2
    assert payload["rows"][0]["extra"]["also_in"] == ["fake-b"]
    assert payload["rows"][0]["score"] >= payload["rows"][1]["score"]
    # 上次结果写回注册表
    listed = {s["id"]: s for s in trends.list_sources()}
    assert listed["fake-bad"]["last"]["ok"] is False
    assert listed["fake-a"]["last"]["count"] == 2


def test_collect_respects_limit_min_score_and_non_ai_flag(trends):
    _register_http(trends, "fake-a", "https://example.test/a")
    _register_http(trends, "fake-b", "https://example.test/second")

    payload = trends.collect(ids=["fake-a", "fake-b"], fetch_json=_fake_fetch, limit=1)
    assert len(payload["rows"]) == 1

    everything = trends.collect(ids=["fake-a", "fake-b"], fetch_json=_fake_fetch,
                                include_non_ai=True, limit=10)
    assert "周末去哪玩" in [r["title"] for r in everything["rows"]]

    high = trends.collect(ids=["fake-a", "fake-b"], fetch_json=_fake_fetch,
                          min_score=99.0)
    assert high["rows"] == []

    unknown = trends.collect(ids=["fake-a", "nope"], fetch_json=_fake_fetch)
    assert any("nope" in e for e in unknown["errors"])


def test_collect_file_kind_reads_jsonl(trends, tmp_path):
    data = tmp_path / "rows.jsonl"
    data.write_text("\n".join([
        json.dumps({"标题": "智能体上岗", "链接": "https://x/1", "热度": "12万"},
                   ensure_ascii=False),
        json.dumps({"标题": "普通新闻", "链接": "https://x/2", "热度": 3},
                   ensure_ascii=False),
    ]), encoding="utf-8")
    trends.add_source({"id": "local", "kind": "file", "label": "本地落盘",
                       "params": {"path": str(data), "format": "jsonl",
                                  "title_key": "标题", "url_key": "链接",
                                  "heat_key": "热度"}})
    payload = trends.collect(ids=["local"], fetch_json=_fake_fetch)
    assert payload["total_rows"] == 2
    assert payload["rows"][0]["title"] == "智能体上岗"
    assert payload["rows"][0]["raw_heat"] == 120_000.0
    assert payload["rows"][0]["is_ai"] is True


# ---------------------------------------------------------------- 主备编排


def _register_hb(trends, sid, group, role, priority, url):
    """注册一个客厅海（主备）源。"""
    trends.add_source({"id": sid, "kind": "http", "label": sid, "group": group,
                       "role": role, "priority": priority,
                       "params": {"url": url, "items_path": "data"}})


def _pb_fetcher(calls, empty_primary=False):
    """主备测试用假抓取：按 url 关键字决定抛错 / 空清单 / 有数据。"""
    def fetch(url, headers=None, timeout=20):
        calls.append(url)
        if "down" in url:
            raise OSError("primary down")
        if "empty" in url:
            return {"data": []}
        if "backup" in url:
            return {"data": [{"title": "备源拿到的 AI 话题", "hot": 42}]}
        return {"data": [{"title": "主源 AI 话题", "hot": 99, "url": "https://p/1"}]}
    return fetch


def test_primary_success_never_calls_backup(trends):
    """主源够行 → 备源连请求都不发（调用计数断言）。"""
    calls: list[str] = []
    _register_hb(trends, "hb-main", "slot", "primary", 10, "https://hb.test/primary")
    _register_hb(trends, "hb-back", "slot", "backup", 20, "https://hb.test/backup")

    payload = trends.collect(ids=["hb-main", "hb-back"], fetch_json=_pb_fetcher(calls))

    assert calls == ["https://hb.test/primary"], "主源够行时备源不该被调用"
    assert payload["groups"]["slot"] == {"used": "hb-main", "tried": ["hb-main"],
                                         "fallback": False, "rows": 1}
    assert payload["rows"][0]["extra"]["via"] == "slot:hb-main:primary"
    assert payload["rows"][0]["extra"]["group"] == "slot"
    assert payload["rows"][0]["extra"]["role"] == "primary"
    # 没跑的备源不写 last（它压根没执行）
    assert "last" not in {s["id"]: s for s in trends.list_sources()}["hb-back"]


def test_primary_error_falls_back_to_backup(trends):
    """主源抛异常 → 自动切备源，行上的 via 指向备源。"""
    calls: list[str] = []
    _register_hb(trends, "hb-down", "slot", "primary", 10, "https://hb.test/down-a")
    _register_hb(trends, "hb-down-b", "slot", "backup", 20, "https://hb.test/backup-b")

    payload = trends.collect(ids=["hb-down", "hb-down-b"], fetch_json=_pb_fetcher(calls))

    assert calls == ["https://hb.test/down-a", "https://hb.test/backup-b"]
    assert payload["groups"]["slot"] == {"used": "hb-down-b",
                                         "tried": ["hb-down", "hb-down-b"],
                                         "fallback": True, "rows": 1}
    assert payload["rows"][0]["extra"]["via"] == "slot:hb-down-b:backup"
    assert any("hb-down" in e for e in payload["errors"])


def test_primary_empty_rows_falls_back_to_backup(trends):
    """主源能跑但返回 0 条 → 也算没拿到数据，照样降级。"""
    calls: list[str] = []
    _register_hb(trends, "hb-empty", "slot", "primary", 10, "https://hb.test/empty-a")
    _register_hb(trends, "hb-empty-b", "slot", "backup", 20, "https://hb.test/backup-c")

    payload = trends.collect(ids=["hb-empty", "hb-empty-b"], fetch_json=_pb_fetcher(calls))

    assert payload["counts"]["hb-empty"] == 0
    assert payload["groups"]["slot"]["used"] == "hb-empty-b"
    assert payload["groups"]["slot"]["fallback"] is True
    assert payload["rows"][0]["extra"]["role"] == "backup"


def test_min_rows_raises_the_bar_for_primary(trends):
    """--min-rows 大于主源产出时，也必须继续试备源。"""
    calls: list[str] = []
    _register_hb(trends, "hb-main", "slot", "primary", 10, "https://hb.test/primary")
    _register_hb(trends, "hb-back", "slot", "backup", 20, "https://hb.test/backup")

    payload = trends.collect(ids=["hb-main", "hb-back"], fetch_json=_pb_fetcher(calls),
                             min_rows=5)

    assert payload["groups"]["slot"]["tried"] == ["hb-main", "hb-back"]
    assert payload["groups"]["slot"]["rows"] == 2
    assert payload["filters"]["min_rows"] == 5
    # 两条加起来仍不够 5 → used 取第一个有数据的源（主源）
    assert payload["groups"]["slot"]["used"] == "hb-main"
    assert payload["groups"]["slot"]["fallback"] is False


def test_group_total_failure_is_isolated(trends):
    """主备全挂 → 该组进 errors，其它组照常返回，函数不抛。"""
    calls: list[str] = []
    _register_hb(trends, "dead-p", "dead", "primary", 10, "https://hb.test/down-1")
    _register_hb(trends, "dead-b", "dead", "backup", 20, "https://hb.test/down-2")
    _register_hb(trends, "ok-p", "ok", "primary", 10, "https://hb.test/primary")

    payload = trends.collect(ids=["dead-p", "dead-b", "ok-p"],
                             fetch_json=_pb_fetcher(calls))

    assert payload["groups"]["dead"]["rows"] == 0
    assert payload["groups"]["dead"]["used"] == ""
    assert payload["groups"]["ok"]["used"] == "ok-p"
    assert [r["title"] for r in payload["rows"]] == ["主源 AI 话题"]
    assert sum(1 for e in payload["errors"] if "dead" in e) == 2
    assert payload["counts"] == {"dead-p": 0, "dead-b": 0, "ok-p": 1}


def test_no_fallback_runs_every_source_and_merges(trends):
    """--no-fallback 退回旧行为：同组两个源都跑，行合并后去重。"""
    calls: list[str] = []

    def same_title(url, headers=None, timeout=20):
        calls.append(url)
        return {"data": [{"title": "同一个 AI 话题", "hot": 100}]}

    _register_hb(trends, "hb-main", "slot", "primary", 10, "https://hb.test/primary")
    _register_hb(trends, "hb-back", "slot", "backup", 20, "https://hb.test/backup")

    payload = trends.collect(ids=["hb-main", "hb-back"], fetch_json=same_title,
                             fallback=False)

    assert calls == ["https://hb.test/primary", "https://hb.test/backup"]
    assert payload["counts"] == {"hb-main": 1, "hb-back": 1}
    assert payload["total_rows"] == 2
    assert len(payload["rows"]) == 1, "同标题跨源要合并成一条"
    assert payload["rows"][0]["extra"]["cover"] == 2
    assert payload["groups"]["slot"]["tried"] == ["hb-main", "hb-back"]
    assert payload["groups"]["slot"]["fallback"] is False
    assert payload["filters"]["fallback"] is False


def test_v1_registry_upgrades_in_place(trends, tmp_path):
    """v1 旧注册表：补 group/role/priority、升到 v2、自定义源一条不丢。"""
    path = tmp_path / "sources.json"
    legacy = {
        "schema_version": 1,
        "updated_at": "2026-01-01T00:00:00",
        "sources": [
            {"id": "ego-cn", "kind": "ego", "label": "旧版 ego", "enabled": False,
             "builtin": True, "added_at": "2026-01-01T00:00:00",
             "params": {"channels": ["weibo"], "keywords": ["AI"]},
             "last": {"at": "2026-01-01T00:00:00", "ok": True, "count": 3, "error": ""}},
            {"id": "user-x", "kind": "http", "label": "我的源", "enabled": True,
             "added_at": "2026-01-02T00:00:00",
             "params": {"url": "https://u/1", "items_path": "data"}},
        ],
    }
    path.write_text(json.dumps(legacy, ensure_ascii=False), encoding="utf-8")

    reg = trends.load_registry()
    by_id = {s["id"]: s for s in reg["sources"]}

    assert reg["schema_version"] == 2
    # 自定义源保留，缺省字段补齐（group=自身 id、primary、100）
    assert by_id["user-x"]["params"] == {"url": "https://u/1", "items_path": "data"}
    assert (by_id["user-x"]["group"], by_id["user-x"]["role"],
            by_id["user-x"]["priority"]) == ("user-x", "primary", 100)
    # 内置源按槽位定义补，params / last / enabled / label 一律不动
    ego = by_id["ego-cn"]
    assert (ego["group"], ego["role"], ego["priority"]) == ("cn-hot", "primary", 10)
    assert ego["params"] == {"channels": ["weibo"], "keywords": ["AI"]}
    assert ego["enabled"] is False and ego["label"] == "旧版 ego"
    assert ego["last"]["count"] == 3
    # 缺的内置备源被补进来，自带主备关系（60s 现在是第二级备源，优先级 30）
    assert (by_id["60s"]["group"], by_id["60s"]["role"],
            by_id["60s"]["priority"]) == ("cn-hot", "backup", 30)
    # 升级结果已回写磁盘
    on_disk = json.loads(path.read_text(encoding="utf-8"))
    assert on_disk["schema_version"] == 2
    assert {"ego-cn", "user-x", "60s"} <= {s["id"] for s in on_disk["sources"]}
    assert all("group" in s and "role" in s and "priority" in s
               for s in on_disk["sources"])


def test_cli_collect_wires_no_fallback_and_min_rows(trends, monkeypatch, capsys):
    """CLI 层必须真的把 --no-fallback / --min-rows 传进编排（同名函数覆盖会静默失效）。"""
    calls: list[str] = []
    _register_hb(trends, "cli-p", "slot", "primary", 10, "https://cli.test/primary")
    _register_hb(trends, "cli-b", "slot", "backup", 20, "https://cli.test/backup")
    monkeypatch.setattr(trends, "fetch_json", _pb_fetcher(calls))

    rc = trends.main(["collect", "--ids", "cli-p,cli-b", "--no-fallback", "--limit", "5"])
    assert rc == 0
    out = json.loads(capsys.readouterr().out)
    assert out["filters"]["fallback"] is False
    assert out["counts"] == {"cli-p": 1, "cli-b": 1}

    calls.clear()
    rc = trends.main(["collect", "--ids", "cli-p,cli-b", "--min-rows", "9", "--limit", "5"])
    assert rc == 0
    out = json.loads(capsys.readouterr().out)
    assert out["filters"]["fallback"] is True
    assert out["filters"]["min_rows"] == 9
    assert out["groups"]["slot"]["tried"] == ["cli-p", "cli-b"]


def test_no_duplicate_top_level_definitions():
    """同名 def 第二次会静默覆盖第一次（cmd_collect 就踩过），用 AST 兜住。"""
    import ast

    tree = ast.parse((SCRIPTS / "trend_sources.py").read_text(encoding="utf-8"))
    names = [n.name for n in tree.body
             if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))]
    dupes = sorted({n for n in names if names.count(n) > 1})
    assert not dupes, f"重复定义会静默覆盖：{dupes}"


# ---------------------------------------------------------------- ego_trends 离线部分


def test_ego_script_bakes_params_and_parses_marker(ego):
    script = ego.build_script(["weibo", "bilibili"], "AI,大模型", "Agent")
    assert "__CFG__" not in script
    assert "process.env" not in script, "ego 不把 shell env 带进脚本，参数必须烤进去"
    config = json.loads(script.split("const CFG = ", 1)[1].split(";\n", 1)[0])
    assert config["channels"] == ["weibo", "bilibili"]
    assert config["keywords"] == ["AI", "大模型"]
    assert config["xhsKw"] == "Agent"
    # 排掉没开的渠道？不做 —— 渠道开关走 want()，但没开的块不会执行
    assert 'want("douyin")' in script

    # console.log 落在 stderr，且末尾带 \r\n
    blob = 'noise\r\n@@JSON@@{"totals":{"weibo":2},"sources":{"weibo":[]},"errors":[]}\r\n'
    assert ego.parse_payload(blob)["totals"]["weibo"] == 2
    # 前面有别的 @@JSON@@ 时取最后一个
    assert ego.parse_payload("@@JSON@@{}@@JSON@@{\"a\":1}")["a"] == 1
    with pytest.raises(RuntimeError):
        ego.parse_payload("no marker here")


def test_ego_collect_dedupes_titles(ego, monkeypatch):
    """不启浏览器：把 snapshot 换掉，只验整形与去重。"""
    monkeypatch.setattr(ego, "snapshot", lambda *a, **kw: {
        "generatedAt": "2026-01-01T00:00:00",
        "sources": {"weibo": [{"title": "AI 大战"}, {"title": " ai大战 "},
                              {"title": "别的"}, {"title": ""}],
                    "toutiao_search": [{"title": "AI 大战"}]},
        "errors": ["douyin: boom"],
        "_elapsed": 1.5, "_returncode": 0,
    })
    payload = ego.collect(channels=["weibo", "toutiao"], keywords="AI")
    assert payload["totals"]["weibo"] == 2
    assert payload["totals"]["toutiao"] == 1
    assert [r["title"] for r in payload["sources"]["weibo"]] == ["AI 大战", "别的"]
    assert payload["errors"] == ["douyin: boom"]
    assert payload["_elapsed"] == 1.5 and payload["_returncode"] == 0


def test_ego_collect_reports_unknown_channel(ego):
    payload = ego.collect(channels=["weibo", "myspace"])
    assert "myspace" not in payload["sources"]
    assert any("myspace" in e for e in payload["errors"])


# ---------------------------------------------------------------- CLI 自检


@pytest.mark.parametrize("script", ["ego_trends.py", "trend_sources.py"])
def test_script_selftest_exits_zero(script):
    proc = subprocess.run([sys.executable, str(SCRIPTS / script), "selftest"],
                          capture_output=True, text=True, encoding="utf-8",
                          errors="replace", cwd=str(ROOT), timeout=120)
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert "自检通过" in (proc.stdout or "")
