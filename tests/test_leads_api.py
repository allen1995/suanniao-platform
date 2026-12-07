"""End-to-end API and unit tests for M8 leads backend (`/api/leads/*`)."""
from __future__ import annotations

import json
import sys
import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from web import app as web_app  # noqa: E402
from web import lead as lead_mod  # noqa: E402
from easel.lead.models import PLATFORMS, POLICY_TIERS  # noqa: E402

LOCAL_ORIGIN = "http://127.0.0.1:7860"


@pytest.fixture()
def client(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    leads_dir = tmp_path / "outputs" / "_leads"
    monkeypatch.setenv("EASEL_LEADS_DIR", str(leads_dir))
    monkeypatch.setattr(lead_mod, "LEADS_ROOT", leads_dir)
    monkeypatch.setattr(lead_mod, "_SERVICES", {})
    with TestClient(
        web_app.app,
        base_url=LOCAL_ORIGIN,
        client=("127.0.0.1", 51234),
        headers={"Origin": LOCAL_ORIGIN},
    ) as c:
        c.leads_dir = leads_dir  # type: ignore[attr-defined]
        yield c
    monkeypatch.setattr(lead_mod, "_SERVICES", {})


def _parse_sse_events(text: str) -> list[tuple[str, dict]]:
    events: list[tuple[str, dict]] = []
    cur_event = "message"
    data_lines: list[str] = []
    for raw_line in text.splitlines():
        line = raw_line.rstrip("\r")
        if line == "":
            if data_lines:
                payload = "\n".join(data_lines)
                try:
                    parsed = json.loads(payload)
                except json.JSONDecodeError:
                    parsed = {"raw": payload}
                events.append((cur_event, parsed))
                cur_event = "message"
                data_lines = []
        elif line.startswith("event:"):
            cur_event = line.split(":", 1)[1].strip()
        elif line.startswith("data:"):
            data_lines.append(line.split(":", 1)[1].strip())
    if data_lines:
        payload = "\n".join(data_lines)
        try:
            parsed = json.loads(payload)
        except json.JSONDecodeError:
            parsed = {"raw": payload}
        events.append((cur_event, parsed))
    return events


# ---- 1. Critical Path: Profile, EGO, Channels & Risk Policy Tiers ----

def test_profile_ego_channels_and_storage_layout(client: TestClient):
    # Initial GET initializes default profile & full storage tree under outputs/_leads/<profile>/
    r = client.get("/api/leads/profile")
    assert r.status_code == 200, r.text
    prof = r.json()
    assert prof["profile_id"] == "default"

    pdir = client.leads_dir / "default"
    for expected in (
        pdir / "runs" / "raw",
        pdir / "runs" / "batches",
        pdir / "runs" / "scored",
    ):
        assert expected.is_dir()
    for expected_file in (
        pdir / "queue.jsonl",
        pdir / "risk_state.json",
        pdir / "profile.json",
        pdir / "ego.json",
    ):
        assert expected_file.is_file()

    # Update structured business profile
    upd = client.put(
        "/api/leads/profile",
        json={
            "profile_id": "wuhan-agency",
            "name": "武汉短视频代运营",
            "what": "本地餐饮短视频代运营与矩阵获客",
            "who": "武汉连锁餐饮老板",
            "ticket_size": "5000-12000元/月",
            "region": "武汉",
            "excluded_customers": ["纯白嫖", "同行套价"],
            "keywords": ["短视频代运营", "餐饮获客", "抖音团购"],
            "tone_default": "local",
            "extra": {"industry": "food_beverage"},
        },
    )
    assert upd.status_code == 200, upd.text
    body = upd.json()
    assert body["profile_id"] == "wuhan-agency"
    assert body["active"] is True
    assert body["region"] == "武汉"
    assert body["excluded_customers"] == ["纯白嫖", "同行套价"]

    # List profiles & switch back to default, then back to wuhan-agency
    profs = client.get("/api/leads/profiles").json()
    assert profs["active_profile"] == "wuhan-agency"
    ids = {p["profile_id"] for p in profs["profiles"]}
    assert {"default", "wuhan-agency"} <= ids

    sw = client.post("/api/leads/profiles/switch", json={"profile_id": "default"})
    assert sw.status_code == 200
    assert sw.json()["active_profile"] == "default"
    client.post("/api/leads/profiles/switch", json={"profile_id": "wuhan-agency"})

    # Reject path traversal in profile_id
    bad = client.get("/api/leads/profile", params={"profile": "../escape"})
    assert bad.status_code == 400

    # EGO config GET/PUT + read-only YAML preview
    ego_get = client.get("/api/leads/ego")
    assert ego_get.status_code == 200
    assert "ego:" in ego_get.json()["yaml_preview"]

    ego_put = client.put(
        "/api/leads/ego",
        json={"enabled": True, "port": 9333, "timeout_sec": 90, "concurrency": 4},
    )
    assert ego_put.status_code == 200
    assert ego_put.json()["port"] == 9333
    assert "port: 9333" in ego_put.json()["yaml_preview"]
    assert "concurrency: 4" in ego_put.json()["yaml_preview"]

    # Channels (16 platforms) & Risk Policy Tiers (conservative / standard / aggressive)
    ch_get = client.get("/api/leads/channels")
    assert ch_get.status_code == 200
    ch_data = ch_get.json()
    assert len(ch_data["channels"]) == len(PLATFORMS) == 16
    assert {t["tier"] for t in ch_data["policy_tiers"]} == {"conservative", "standard", "aggressive"}

    ch_put = client.put(
        "/api/leads/channels",
        json={"enabled_channels": ["xiaohongshu", "douyin"], "policy_tier": "conservative"},
    )
    assert ch_put.status_code == 200
    assert ch_put.json()["policy_tier"] == "conservative"
    assert ch_put.json()["enabled_channels"] == ["xiaohongshu", "douyin"]

    risk = client.get("/api/leads/risk").json()
    assert risk["policy_tier"] == "conservative"
    assert risk["per_run_cap"] == POLICY_TIERS["conservative"]["per_run_cap"]
    assert risk["daily_reply_cap"] == POLICY_TIERS["conservative"]["daily_reply_cap"]


# ---- 2. Critical Path: Crawl Trigger, Subprocess/Collector, SSE Stream & Runs ----

def test_crawl_trigger_sse_stream_and_runs_history(client: TestClient):
    client.put(
        "/api/leads/profile",
        json={
            "profile_id": "default",
            "what": "AI短视频剪辑代运营",
            "who": "本地商家",
            "ticket_size": "5000元",
            "region": "武汉",
            "excluded_customers": ["纯白嫖"],
            "keywords": ["短视频", "代运营"],
        },
    )
    svc = lead_mod.get_service()

    sample_raw = [
        {
            "lead_id": "xhs-101",
            "platform": "xiaohongshu",
            "author": "光谷开店王老板",
            "post_id": "p-1",
            "post_title": "武汉餐饮老板怎么做抖音同城获客",
            "post_url": "https://www.xiaohongshu.com/explore/p-1",
            "prev_comment": "同问，拍视频好难",
            "comment": "我们在武汉光谷做连锁餐饮，最近急需短视频代运营，多少钱一个月怎么联系？",
            "next_comment": "蹲个报价",
        },
        {
            "lead_id": "xhs-101",  # duplicate to test funnel dedup
            "platform": "xiaohongshu",
            "author": "光谷开店王老板",
            "post_id": "p-1",
            "post_title": "武汉餐饮老板怎么做抖音同城获客",
            "comment": "我们在武汉光谷做连锁餐饮，最近急需短视频代运营，多少钱一个月怎么联系？",
        },
        {
            "lead_id": "dy-102",
            "platform": "douyin",
            "author": "路人甲",
            "post_id": "p-2",
            "post_title": "随便刷刷",
            "comment": "哈哈",
        },
    ]

    def fake_collector(channels, keywords, max_items, profile, ego, policy):
        assert "xiaohongshu" in channels
        return sample_raw

    svc.crawl.collector = fake_collector

    run_resp = client.post(
        "/api/leads/crawl/run",
        json={"channels": ["xiaohongshu", "douyin"], "keywords": ["短视频"], "max_items": 10},
    )
    assert run_resp.status_code == 200, run_resp.text
    run_id = run_resp.json()["run_id"]
    assert run_id.startswith("run-")

    # Stream SSE progress events (discover -> fetch -> funnel -> score -> done)
    with client.stream("GET", "/api/leads/crawl/stream", params={"run_id": run_id}) as sse:
        assert sse.status_code == 200
        body_text = "".join(sse.iter_text())

    events = _parse_sse_events(body_text)
    stage_names = [payload.get("stage") for name, payload in events if name == "stage"]
    for st in ("discover", "fetch", "funnel", "score"):
        assert st in stage_names, f"Missing stage {st} in {events}"
    assert any(name == "done" and payload.get("status") == "completed" for name, payload in events)

    # Verify runs history & detail & files on disk
    runs_list = client.get("/api/leads/runs").json()
    assert runs_list["total"] >= 1
    assert runs_list["runs"][0]["run_id"] == run_id
    assert runs_list["runs"][0]["funnel"]["fetched"] == 3
    assert runs_list["runs"][0]["funnel"]["funneled"] == 2
    assert runs_list["runs"][0]["funnel"]["scored"] == 2

    run_detail = client.get("/api/leads/runs", params={"run_id": run_id}).json()
    assert run_detail["scored_count"] == 2
    assert (client.leads_dir / "default" / "runs" / "raw" / f"{run_id}.jsonl").is_file()
    assert (client.leads_dir / "default" / "runs" / "batches" / f"{run_id}.json").is_file()
    assert (client.leads_dir / "default" / "runs" / "scored" / f"{run_id}.json").is_file()

    # Risk state incremented today_crawled
    risk = client.get("/api/leads/risk").json()
    assert risk["today_crawled"] == 3


def test_crawl_subprocess_hook(client: TestClient, tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    script = tmp_path / "fake_crawl.py"
    script.write_text(
        "import json\n"
        "print(json.dumps({'lead_id':'sub-1','platform':'zhihu','author':'知乎用户','post_title':'咨询','comment':'急需预算5000做方案怎么联系？'}, ensure_ascii=False))\n",
        encoding="utf-8",
    )
    monkeypatch.setenv("EASEL_LEAD_CRAWL_CMD", f'"{sys.executable}" "{script}"')

    resp = client.post("/api/leads/crawl/run", json={"channels": ["zhihu"], "max_items": 5})
    assert resp.status_code == 200
    run_id = resp.json()["run_id"]

    # Wait briefly for background task to finish
    for _ in range(30):
        detail = client.get("/api/leads/runs", params={"run_id": run_id}).json()
        if detail["run"]["status"] == "completed":
            break
        time.sleep(0.05)
    assert detail["run"]["status"] == "completed"
    assert detail["scored_count"] == 1
    assert detail["items"][0]["lead_id"] == "sub-1"


# ---- 3. Critical Path: 5D Lead Scoring, List & Detail ----

def test_lead_scoring_list_and_detail(client: TestClient):
    client.put(
        "/api/leads/profile",
        json={
            "profile_id": "default",
            "what": "企业官网与获客系统开发",
            "who": "中小企业老板",
            "ticket_size": "8000-20000元",
            "region": "武汉",
            "excluded_customers": ["纯白嫖", "盗版"],
            "keywords": ["官网", "获客系统", "小程序"],
        },
    )

    score_resp = client.post(
        "/api/leads/score",
        json={
            "run_id": "manual-test-1",
            "items": [
                {
                    "lead_id": "lead-high",
                    "platform": "zhihu",
                    "author": "张总",
                    "post_title": "武汉公司想做获客系统开发求推荐",
                    "post_url": "https://zhihu.com/question/1",
                    "prev_comment": "建议找本地靠谱团队",
                    "comment": "我们在武汉，这周急需做一套企业官网和获客系统，预算1万左右，怎么联系看报价？",
                    "next_comment": "同求报价",
                },
                {
                    "lead_id": "lead-excluded",
                    "platform": "tieba",
                    "author": "白嫖怪",
                    "post_title": "有没有免费源码",
                    "comment": "纯白嫖不要钱的有没有？以后再说吧",
                },
            ],
        },
    )
    assert score_resp.status_code == 200, score_resp.text
    scored = score_resp.json()
    assert scored["count"] == 2
    high, low = scored["items"][0], scored["items"][1]
    assert high["lead_id"] == "lead-high"
    assert high["total_score"] >= 80
    assert high["tier"] == "S"
    assert set(high["dimensions"].keys()) == {"intent", "budget_fit", "region_fit", "urgency", "trust_reach"}
    assert len(high["positive_reasons"]) >= 1
    assert set(high["suggested_drafts"].keys()) == {"professional", "friendly", "local"}

    assert low["lead_id"] == "lead-excluded"
    assert low["total_score"] <= 35
    assert any("排除" in r or "白嫖" in r for r in low["negative_reasons"])

    # Filter list by min_score & platform & q
    filtered = client.get("/api/leads/items", params={"min_score": 70, "platform": "zhihu", "q": "光谷" if False else "报价"}).json()
    assert filtered["total"] == 1
    assert filtered["items"][0]["lead_id"] == "lead-high"

    # Detail endpoint includes context + 5D score + reasons
    detail = client.get("/api/leads/items/lead-high").json()
    assert detail["prev_comment"] == "建议找本地靠谱团队"
    assert detail["next_comment"] == "同求报价"
    assert detail["dimensions"]["region_fit"] == 20


# ---- 4. Critical Path: Reply Queue CRUD, Confirmation Gate & Reply Flow ----

def test_queue_confirmation_gate_crud_and_reply_flow(client: TestClient):
    client.put(
        "/api/leads/profile",
        json={
            "profile_id": "default",
            "what": "AI短视频代运营",
            "who": "门店老板",
            "ticket_size": "5000元",
            "region": "武汉",
            "keywords": ["短视频"],
        },
    )
    client.post(
        "/api/leads/score",
        json={
            "run_id": "q-run",
            "items": [
                {
                    "lead_id": "lead-q1",
                    "platform": "xiaohongshu",
                    "author": "李店长",
                    "post_title": "门店获客",
                    "post_url": "https://xiaohongshu.com/explore/q1",
                    "comment": "武汉门店想做短视频，多少钱怎么联系？",
                }
            ],
        },
    )

    # Gate 1: adding to queue WITHOUT confirm=true MUST fail (400) and leave queue empty
    no_confirm = client.post("/api/leads/queue", json={"lead_id": "lead-q1"})
    assert no_confirm.status_code == 400
    assert "确认" in no_confirm.json()["detail"]
    assert client.get("/api/leads/queue").json()["total"] == 0

    # Adding WITH confirm=true succeeds
    added = client.post("/api/leads/queue", json={"lead_id": "lead-q1", "tone": "friendly", "confirm": True})
    assert added.status_code == 200, added.text
    qitem = added.json()["item"]
    qid = qitem["id"]
    assert qitem["confirmed"] is True
    assert qitem["tone"] == "friendly"
    assert qitem["status"] == "pending"

    # Update tone to `local` (draft auto-regenerates) and approve
    upd_tone = client.put(f"/api/leads/queue/{qid}", json={"tone": "local", "status": "approved"})
    assert upd_tone.status_code == 200
    assert upd_tone.json()["item"]["tone"] == "local"
    assert upd_tone.json()["item"]["status"] == "approved"
    assert "武汉" in upd_tone.json()["item"]["draft"]

    # Update tone to `professional` with custom draft text
    upd_custom = client.put(
        f"/api/leads/queue/{qid}",
        json={"tone": "professional", "draft": "您好，这里是专业方案报价。"},
    )
    assert upd_custom.status_code == 200
    assert upd_custom.json()["item"]["draft"] == "您好，这里是专业方案报价。"

    # Gate 2: sending reply WITHOUT confirm=true MUST fail (400) and NOT count toward today_replied
    no_send_confirm = client.post(f"/api/leads/queue/{qid}/reply", json={})
    assert no_send_confirm.status_code == 400
    assert client.get("/api/leads/risk").json()["today_replied"] == 0

    # Sending reply WITH yes=true (--yes style) succeeds and updates risk_state.json
    sent = client.post(f"/api/leads/queue/{qid}/reply", json={"yes": True})
    assert sent.status_code == 200, sent.text
    assert sent.json()["ok"] is True
    assert sent.json()["item"]["status"] == "sent"
    assert sent.json()["risk"]["today_replied"] == 1
    assert sent.json()["risk"]["by_platform"]["xiaohongshu"]["replied"] == 1

    # Delete queue item
    deleted = client.delete(f"/api/leads/queue/{qid}")
    assert deleted.status_code == 200
    assert client.delete(f"/api/leads/queue/{qid}").status_code == 404
    assert client.get("/api/leads/queue").json()["total"] == 0


def test_reply_daily_cap_enforced_and_local_write_guard(client: TestClient):
    # Set conservative tier and exhaust daily_platform_reply_cap on wechat-oa
    client.put("/api/leads/channels", json={"enabled_channels": ["wechat-oa"], "policy_tier": "conservative"})
    svc = lead_mod.get_service()
    cap = POLICY_TIERS["conservative"]["daily_platform_reply_cap"]
    svc.risk.record_reply("default", "wechat-oa", cap)

    add_resp = client.post(
        "/api/leads/queue",
        json={
            "lead_id": "cap-1",
            "confirm": True,
            "lead": {"platform": "wechat-oa", "author": "测试用户", "comment": "求报价"},
        },
    )
    qid = add_resp.json()["item"]["id"]

    blocked = client.post(f"/api/leads/queue/{qid}/reply", json={"confirm": True})
    assert blocked.status_code == 429

    # Non-local origin is rejected by web.app.local_write_guard
    foreign = TestClient(
        web_app.app,
        base_url=LOCAL_ORIGIN,
        client=("127.0.0.1", 51234),
        headers={"Origin": "https://evil.example"},
    )
    assert foreign.put("/api/leads/profile", json={"name": "hack"}).status_code == 403
