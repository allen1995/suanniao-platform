"""ego 发布通道（ego_publish.py）离线契约测试。

不联网、不启浏览器：所有断言都打在「纯函数 / 选择器表 / payload 形状 / JS 源码里的
安全门」上。真要跑浏览器请用
``python skills/shared/scripts/ego_publish.py publish --platform douyin --media <mp4>``
（默认 dry-run）。
"""

from __future__ import annotations

import importlib.util
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]
SCRIPT = REPO_ROOT / "skills" / "shared" / "scripts" / "ego_publish.py"


def _load_module():
    """按路径加载待测脚本（它不是包，走 importlib 而不是 import 路径）。

    模块自身会把 ``skills/shared/scripts`` 插进 sys.path，所以 content_guard /
    human_pace / output_paths 仍按正常方式导入。
    """
    spec = importlib.util.spec_from_file_location("ego_publish_under_test", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


ep = _load_module()

PLATFORMS = ("douyin", "xiaohongshu", "bilibili", "toutiao")


def _run_cli(*args: str, skip_pace: bool = True) -> subprocess.CompletedProcess:
    env = dict(os.environ)
    if skip_pace:
        env["EASEL_PACE_SKIP"] = "1"
    return subprocess.run(
        [sys.executable, str(SCRIPT), *args],
        cwd=str(REPO_ROOT),
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        env=env,
        timeout=180,
    )


# ── 选择器表 ───────────────────────────────────────────────


@pytest.mark.parametrize("platform", PLATFORMS)
def test_each_platform_has_the_six_critical_selectors(platform):
    spec = ep.SELECTORS[platform]
    for key in ("upload_url", "editor_ready", "file_input", "title", "body", "publish_button"):
        assert key in spec, f"{platform} 缺 {key}"
    assert spec["upload_url"]["url"].startswith("http")
    assert spec["editor_ready"]["sels"], "editor_ready 必须有 CSS 候选"
    assert spec["file_input"]["sels"], "file_input 必须有 CSS 候选"
    assert spec["title"]["sels"], "title 必须有 CSS 候选"
    assert spec["body"]["sels"], "body 必须有 CSS 候选"
    publish = spec["publish_button"]
    assert publish.get("sels") or publish.get("texts"), "发布按钮至少要有一种命中方式"
    assert platform in ep._PUBLISHERS and platform in ep._PLATFORM_META


def test_platform_meta_reports_title_limits_and_aigc_support():
    assert ep._PLATFORM_META["xiaohongshu"]["title_max"] == 20
    assert ep._PLATFORM_META["bilibili"]["title_max"] == 80
    assert ep._PLATFORM_META["toutiao"]["aigc"] is False, "头条没有 AIGC 勾选项"
    assert all(ep._PLATFORM_META[p]["schedule"] for p in PLATFORMS)
    for platform in PLATFORMS:
        assert 0.0 <= ep.SELECTORS[platform]["upload_url"]["conf"] <= 1.0
    # 低置信字段表能正常摊平（plan 子命令的数据源）
    rows = ep.selector_table("douyin")
    assert {row["field"] for row in rows} >= {"title", "body", "publish_button"}
    assert all("needs_calibration" in row for row in rows)
    assert isinstance(ep.low_confidence(), list)


# ── 文案派生 ───────────────────────────────────────────────


def test_clip_title_cuts_on_boundary_and_keeps_limits():
    assert ep.clip_title("") == ""
    assert ep.clip_title("  多余   空白  ", 30) == "多余 空白"
    assert ep.clip_title("a" * 30, 30) == "a" * 30, "刚好等于上限不该截断"
    long_title = "这是一段很长的标题，用来验证截断逻辑是否在标点处断开而不是硬切字"
    assert ep.clip_title(long_title, 20) == "这是一段很长的标题", "应停在全角逗号之前"
    hard = ep.clip_title("abcdefghijklmnopqrstuvwxyz", 10)
    assert len(hard) == 10 and hard.endswith("…"), "没有标点时应硬切并加省略号"
    assert ep.clip_title(long_title, 80) == long_title


def test_pick_tags_stays_between_three_and_five():
    script = {
        "topic": {"title": "新手做饭三十天，我终于不再炸厨房", "summary": "厨房新手的第一口锅",
                  "angle": "踩坑记录"},
        "scenes": [
            {"narration": "第一次煎蛋把锅烧糊了。", "emphasis": ["煎蛋", "烧糊"]},
            {"narration": "后来学会控温。", "emphasis": ["控温", "厨房新手"]},
        ],
    }
    tags = ep.pick_tags(script)
    assert ep.TAG_MIN <= len(tags) <= ep.TAG_MAX, tags
    assert all(t.startswith("#") and len(t) > 1 for t in tags), tags
    # 关键词不够时不硬造，也不报错
    assert ep.pick_tags({}) == []


def test_build_copy_shapes_title_body_and_tag_line():
    copy = ep.build_copy({
        "topic": {"title": "标题在这里"},
        "scenes": [{"narration": "第一句。"}, {"narration": "第一句。"}, {"narration": "第二句。"}],
        "meta": {"aigc_declare": False},
    })
    assert copy["body"] == "第一句。\n第二句。", "重复口播要去重"
    assert copy["title"] == "标题在这里"
    assert copy["aigc_declare"] is False
    assert copy["tag_line"] == " ".join(copy["tags"])
    assert copy["lengths"]["tags"] == len(copy["tags"])


def test_mk_copy_clips_title_and_parses_hand_written_tags():
    copy = ep._mk_copy("自检标题 #自检 话题", "正文第一行\n第二行", "#自检 #通道", "douyin")
    assert copy["tags"] == ["#自检", "#通道"], "手写话题应原样规整"
    assert copy["title"] == "自检标题 #自检 话题"
    assert copy["body"] == "正文第一行\n第二行"
    # 小红书标题上限 20：超长必须被截
    short = ep._mk_copy("一二三四五六七八九十一二三四五六七八九十二三四", "", "", "xiaohongshu")
    assert len(short["title"]) <= 20
    # 不写 --tags 时从标题/正文里抽
    auto = ep._mk_copy("厨房新手的煎蛋记录", "煎蛋 控温 烧糊", "", "douyin")
    assert auto["tags"], "没写话题时应自动抽 3~5 个"


# ── 定时时间 ───────────────────────────────────────────────


def test_normalize_schedule_handles_three_notations():
    assert ep._normalize_schedule(None) is None
    assert ep._normalize_schedule("2026-11-05 21:30") == "2026-11-05 21:30"
    assert ep._normalize_schedule("2026-11-05T21:30") == "2026-11-05 21:30"
    assert ep._normalize_schedule("2026/11/5") == "2026-11-05 00:00"
    assert ep._normalize_schedule("2026-1-5 9:07") == "2026-01-05 09:07"
    with pytest.raises(ep.PublishError, match="schedule_at"):
        ep._normalize_schedule("明天下午")


# ── payload 形状 + 安全门 ──────────────────────────────────


def _fake_run(**kwargs):
    defaults = dict(
        run_id="t1",
        run_dir=Path("outputs/_publish/douyin"),
        copy={"title": "标题", "body": "正文", "tags": ["#a"], "aigc_declare": True},
        video_path=Path("outputs/demo/demo.mp4"),
    )
    defaults.update(kwargs)
    return ep._Run(**defaults)


def test_build_payload_carries_everything_the_js_needs(monkeypatch):
    monkeypatch.setenv("EASEL_PACE_SKIP", "1")
    run = _fake_run(pace=ep._sample_pace(0))
    copy = run.copy
    payload = ep._build_payload(run, "douyin", ep._flow_for("douyin", copy), copy)
    for key in ("platform", "space", "page_label", "url", "flow", "selectors", "copy",
                "video_path", "screenshot", "screenshot_rel", "result", "dry_run",
                "confirm", "schedule_at", "pace", "timing"):
        assert key in payload, f"payload 缺 {key}"
    assert payload["dry_run"] is True and payload["confirm"] is False
    assert payload["page_label"] == "p1"
    assert payload["space"] == "ego-publish-douyin-t1"
    assert "\\" not in payload["video_path"], "JS 侧路径必须是正斜杠绝对路径"
    assert payload["video_path"].endswith("/outputs/demo/demo.mp4")
    assert "upload_url" not in payload["selectors"], "url 单独给，不混进选择器表"
    assert payload["pace"] == {"task_switch": 0, "field_switch": 0, "review": 0, "commit": 0}
    assert payload["timing"]["upload_timeout"] > payload["timing"]["text_click_timeout"]
    # payload 必须能被 JSON 序列化（脚本里 fs.readFile 后 JSON.parse）
    json.dumps(payload, ensure_ascii=False)


def test_flow_stops_before_publish_button_in_dry_run():
    copy = _fake_run().copy
    steps = [s["step"] for s in ep._flow_for("douyin", copy, live=False)]
    assert steps[0] == "goto" and steps[-1] == "stop"
    assert "submit" not in steps, "dry-run 的流程里不许出现 submit"
    live_steps = [s["step"] for s in ep._flow_for("douyin", copy, live=True)]
    assert live_steps[-1] == "submit", "live 才追加 submit"
    assert "aigc" in steps, "抖音有 AIGC 声明步"
    assert "aigc" not in [s["step"] for s in ep._flow_for("toutiao", copy, live=True)], \
        "头条没有 AIGC 选项，整步不该下发"
    # 小红书实测：.upload-input 在图文/视频两个页签下都在 DOM 里，直接塞文件即可；
    # 按文案点「上传视频」会撞三处同名元素，所以流程开头不再点页签
    xhs = [s["step"] for s in ep._flow_for("xiaohongshu", copy, live=False)]
    assert xhs[1] == "upload", "小红书紧接 goto 之后就是 upload"
    assert "click" not in xhs[:2], "小红书流程开头不再点页签"


def test_run_live_requires_both_dry_run_off_and_confirm_on():
    assert _fake_run(dry_run=True, confirm=True).live is False, "dry_run 时不提交"
    assert _fake_run(dry_run=False, confirm=False).live is False, "没 confirm 时不提交"
    assert _fake_run(dry_run=False, confirm=True).live is True
    assert _fake_run().live is False, "默认必须是 dry-run"


def test_runtime_js_refuses_submit_without_confirm():
    js = ep._RUNTIME_JS
    assert "submit 被调用但 dry_run/confirm 不允许提交" in js
    assert "if (!P.dry_run && !P.confirm) throw new Error(" in js, \
        "主流程启动时也要拒绝「既不 dry_run 也没 confirm」"
    assert 'if (P.dry_run) {' in js, "草稿就绪判定必须基于 P.dry_run"


def test_runtime_js_never_reads_process_env():
    js = ep._RUNTIME_JS
    assert "process.env" not in js, "ego 不继承 shell 环境变量，脚本里不许读 process.env"
    assert "fs.readFile(\"__PAYLOAD__\", \"utf8\")" in js, "payload 从绝对路径读"
    assert "__RESULT__" in js and "fs.writeFile(" in js, "结果要写回文件"
    assert "taskSpace(" in js and "task.finish(" in js
    assert "task.page(" in js, "ego 2.2.0 用 task.page('p1') 取页面"
    assert "page.screenshot(" in js and "setInputFiles(" in js


def test_runtime_js_paces_the_same_places_python_samples():
    js = ep._RUNTIME_JS
    for key in ("task_switch", "field_switch", "review", "commit"):
        assert f'PACE.{key}' in js or f'paceSleep("{key}")' in js, f"JS 侧没用上 {key}"
    assert "paceSleep(\"task_switch\")" in js, "进入编辑器后要停 task_switch"
    assert js.count('paceSleep("field_switch")') >= 2, "标题/正文之间要停 field_switch"
    assert 'paceSleep("review")' in js and 'paceSleep("commit")' in js


def test_sample_pace_is_all_zero_when_skipped(monkeypatch):
    monkeypatch.setenv("EASEL_PACE_SKIP", "1")
    assert ep._sample_pace(500) == {k: 0 for k in ep.PACE_KEYS}
    monkeypatch.delenv("EASEL_PACE_SKIP")
    pace = ep._sample_pace(500)
    assert set(pace) == set(ep.PACE_KEYS)
    assert all(isinstance(v, int) and v > 0 for v in pace.values()), pace
    # review 按内容长度加权：长内容的复核停顿不会更短
    assert ep._sample_pace(400)["review"] >= ep._sample_pace(0)["review"]


# ── ego 可执行文件定位 ─────────────────────────────────────


def test_ego_exe_prefers_env_override(tmp_path, monkeypatch):
    fake = tmp_path / "ego-browser.exe"
    fake.write_bytes(b"stub")
    monkeypatch.setenv("EGO_BROWSER_EXE", str(fake))
    assert ep._ego_exe() == str(fake)


def test_ego_exe_falls_back_to_path_lookup(monkeypatch):
    monkeypatch.delenv("EGO_BROWSER_EXE", raising=False)
    monkeypatch.setattr(ep.shutil, "which", lambda name: r"C:\fake\ego-browser.exe")
    assert ep._ego_exe() == r"C:\fake\ego-browser.exe"


def test_ego_exe_falls_back_to_active_version_dir(tmp_path, monkeypatch):
    monkeypatch.delenv("EGO_BROWSER_EXE", raising=False)
    monkeypatch.setattr(ep.shutil, "which", lambda name: None)
    home = tmp_path / "home"
    exe = home / ".local" / "share" / "ego" / "active_version_dir" / "ego-browser.exe"
    exe.parent.mkdir(parents=True)
    exe.write_bytes(b"stub")
    monkeypatch.setattr(ep.Path, "home", staticmethod(lambda: home))
    monkeypatch.setattr(ep, "_EGO_APP_DIR", tmp_path / "no-legacy")
    assert ep._ego_exe() == str(exe)


def test_ego_exe_picks_highest_legacy_version(tmp_path, monkeypatch):
    monkeypatch.delenv("EGO_BROWSER_EXE", raising=False)
    monkeypatch.setattr(ep.shutil, "which", lambda name: None)
    monkeypatch.setattr(ep.Path, "home", staticmethod(lambda: tmp_path / "empty-home"))
    app_dir = tmp_path / "app"
    for version in ("0.5.9", "0.10.0", "0.9.9"):
        target = app_dir / version / "ego-browser.exe"
        target.parent.mkdir(parents=True)
        target.write_bytes(b"stub")
    monkeypatch.setattr(ep, "_EGO_APP_DIR", app_dir)
    assert ep._ego_exe() == str(app_dir / "0.10.0" / "ego-browser.exe"), \
        "要按版本号数值比较，不是字符串排序"


def test_ego_exe_missing_raises_with_install_hint(tmp_path, monkeypatch):
    monkeypatch.delenv("EGO_BROWSER_EXE", raising=False)
    monkeypatch.setattr(ep.shutil, "which", lambda name: None)
    monkeypatch.setattr(ep.Path, "home", staticmethod(lambda: tmp_path / "empty-home"))
    monkeypatch.setattr(ep, "_EGO_APP_DIR", tmp_path / "no-legacy")
    with pytest.raises(ep.PublishError) as exc:
        ep._ego_exe()
    assert "ego-browser" in str(exc.value)
    assert "EGO_BROWSER_EXE" in str(exc.value)


# ── .env 与输出目录 ────────────────────────────────────────


def test_load_env_injects_values_without_overriding(tmp_path, monkeypatch):
    env_file = tmp_path / ".env"
    env_file.write_text(
        "# 注释\nEGO_TEST_KEY_A=hello\nexport EGO_TEST_KEY_B='world'\n坏行\nexport EGO_TEST_KEY_C\n",
        encoding="utf-8",
    )
    nested = tmp_path / "a" / "b"
    nested.mkdir(parents=True)
    monkeypatch.delenv("EGO_TEST_KEY_A", raising=False)
    monkeypatch.delenv("EGO_TEST_KEY_B", raising=False)
    monkeypatch.setenv("EGO_TEST_KEY_C", "keep")
    assert ep._load_env(nested) == env_file
    assert os.environ["EGO_TEST_KEY_A"] == "hello"
    assert os.environ["EGO_TEST_KEY_B"] == "world", "引号要去掉"
    assert os.environ["EGO_TEST_KEY_C"] == "keep", "已有的环境变量优先"


def test_out_dir_defaults_to_registered_system_dir():
    default = ep._resolve_out_dir("douyin", None)
    assert default.is_absolute()
    assert default.parts[-2:] == ("_publish", "douyin")
    # 相对路径 + 中文目录都要能落地
    zh = ep._resolve_out_dir("bilibili", "outputs/_publish/中文主题")
    assert zh.is_absolute() and "中文主题" in zh.parts


def test_out_dir_rejects_paths_outside_the_outputs_layout():
    for bad in ("outputs/裸目录", "C:/Windows/Temp/easel-out"):
        with pytest.raises(ep.PublishError):
            ep._resolve_out_dir("douyin", bad)


# ── CLI 契约 ───────────────────────────────────────────────


def test_cli_platforms_lists_all_four(tmp_path):
    proc = _run_cli("platforms")
    assert proc.returncode == 0, proc.stderr
    for platform in PLATFORMS:
        assert platform in proc.stdout
    assert "标题上限" in proc.stdout


def test_cli_plan_is_offline_and_shows_confidence_table():
    proc = _run_cli("plan", "--platform", "douyin")
    assert proc.returncode == 0, proc.stderr
    assert "步骤流" in proc.stdout and "选择器置信度表" in proc.stdout
    assert "submit" in proc.stdout and "需校准" in proc.stdout


def test_cli_publish_without_media_is_a_usage_error(tmp_path):
    proc = _run_cli("publish", "--platform", "douyin", "--media",
                    str(tmp_path / "not-there.mp4"), "--title", "t")
    assert proc.returncode == 1
    summary = json.loads(proc.stdout.strip().splitlines()[-1])
    assert summary["status"] != "published"
    assert summary["elapsed"] >= 0


def test_cli_publish_bad_schedule_is_a_usage_error(tmp_path):
    media = tmp_path / "clip.mp4"
    media.write_bytes(b"\x00" * 2048)
    proc = _run_cli("publish", "--platform", "douyin", "--media", str(media),
                    "--title", "标题", "--schedule-at", "明天下午")
    assert proc.returncode == 1
    summary = json.loads(proc.stdout.strip().splitlines()[-1])
    assert "schedule" in " ".join(summary["warnings"])


def test_cli_publish_blocks_leaky_content_before_launching_a_browser(tmp_path):
    """BLOCK 级命中必须在启动浏览器之前退出 7（这里没有任何 ego 调用）。"""
    media = tmp_path / "clip.mp4"
    media.write_bytes(b"\x00" * 2048)
    proc = _run_cli("publish", "--platform", "douyin", "--media", str(media),
                    "--title", "标题", "--desc", "密钥 sk-abcdefghijklmnopqrstuvwxyz",
                    "--exec")
    assert proc.returncode == 7, proc.stdout + proc.stderr
    summary = json.loads(proc.stdout.strip().splitlines()[-1])
    assert summary["status"] == "failed"
    assert summary["screenshot"] is None


def test_cli_selftest_exits_zero_offline():
    proc = _run_cli("selftest")
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert "selftest 通过" in proc.stdout


def test_cli_check_reports_path_or_install_hint():
    """有 ego 时打印路径退出 0；没装时给出安装提示退出 1（都算通过）。"""
    proc = _run_cli("check")
    text = proc.stdout + proc.stderr
    assert proc.returncode in (0, 1), text
    assert "ego-browser" in text
    if proc.returncode == 0:
        assert "ego-browser:" in proc.stdout


# ── publish 的 stdout 契约（假 publisher，不启浏览器）────────


def _fake_main(monkeypatch, tmp_path, status: str) -> tuple[int, dict]:
    """在本进程里跑 ``main(["publish", ...])``，把 ego 与 publisher 都换成假的。"""
    import shutil

    media = tmp_path / "clip.mp4"
    media.write_bytes(b"\x00" * 2048)
    out_dir = REPO_ROOT / "outputs" / "_publish" / "_pytest_ego"
    try:
        monkeypatch.setenv("EASEL_PACE_SKIP", "1")
        monkeypatch.setattr(ep, "_load_env", lambda *a, **k: None)
        monkeypatch.setattr(ep, "_configure_stdio", lambda: None)
        monkeypatch.setattr(ep, "_ego_exe", lambda: str(media))
        monkeypatch.setitem(
            ep._PUBLISHERS, "douyin",
            lambda run: ep._result("douyin", status, message="fake", warnings=["w1"]))
        code = ep.main([
            "publish", "--platform", "douyin", "--media", str(media),
            "--title", "标题", "--tags", "#a #b", "--out-dir",
            "outputs/_publish/_pytest_ego",
        ])
    finally:
        shutil.rmtree(out_dir, ignore_errors=True)
        parent = out_dir.parent
        try:
            if parent.is_dir() and not any(parent.iterdir()):
                parent.rmdir()
        except OSError:
            pass
    return code, out_dir


def test_publish_dry_run_prints_json_summary_and_exits_zero(tmp_path, monkeypatch, capsys):
    code, _ = _fake_main(monkeypatch, tmp_path, "draft_ready")
    printed = capsys.readouterr().out.strip().splitlines()
    assert code == 0, printed
    summary = json.loads(printed[-1])
    assert summary["platform"] == "douyin" and summary["status"] == "draft_ready"
    assert set(summary) >= {"platform", "status", "screenshot", "result", "warnings", "elapsed"}
    assert summary["warnings"] == ["w1"]
    assert isinstance(summary["elapsed"], (int, float))


def test_publish_failure_exits_two_and_keeps_the_summary_shape(tmp_path, monkeypatch, capsys):
    code, _ = _fake_main(monkeypatch, tmp_path, "failed")
    printed = capsys.readouterr().out.strip().splitlines()
    assert code == 2, printed
    summary = json.loads(printed[-1])
    assert summary["status"] == "failed"
    assert summary["screenshot"] is None


def test_cli_publish_help_documents_the_safety_switches():
    proc = _run_cli("publish", "--help")
    assert proc.returncode == 0
    for flag in ("--platform", "--media", "--title", "--desc", "--tags", "--schedule-at",
                 "--out-dir", "--space-name", "--exec", "--allow-unsafe"):
        assert flag in proc.stdout, f"--help 缺 {flag}"
