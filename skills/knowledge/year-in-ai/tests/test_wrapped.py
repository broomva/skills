"""The Wrapped reel: card plan, aggregates-only payload, page contract, score timing."""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import wave
from pathlib import Path

import pytest

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
sys.path.insert(0, str(SCRIPTS))

from yia import wrapped as W  # noqa: E402
from yia.wrapped import render as R  # noqa: E402

SECRET = "zebra-quartz-secret-phrase"


def summary(prompts=40):
    days = {"2026-03-02": 25, "2026-03-03": 15} if prompts else {}
    return {
        "written": {"prompts": prompts, "words": 900, "authored_words": 800, "median_words": 9},
        "read": {"words_low": 4000, "words_central": 4500, "words_high": 5000},
        "ratio_read_to_written": 5.62,
        "agents_own": {"replies": 12, "words": 3000},
        "activity": {"active_days": len(days), "first_day": min(days) if days else None,
                     "last_day": max(days) if days else None, "longest_streak": 2,
                     "busiest_days": [{"day": d, "prompts": n} for d, n in days.items()],
                     "by_hour": [1] * 11 + [10] + [1] * 12, "by_day": days},
        "by_harness": {"claude-cli": 30, "codex": 10} if prompts else {},
        "by_month": {"2026-03": {"prompts": prompts}} if prompts else {},
        "ledger_rows": 99,
    }


REFLECT = {
    "kinds": [{"name": "build", "count": 4, "pct": 57}, {"name": SECRET, "count": 1, "pct": 14}],
    "totals": {"episodes": 7, "tool_calls": 300, "subagents": 4, "episodes_with_corrections_pct": 14},
    "outcomes": {"merged_prs_linked": 3},
    "outcome_status": [{"name": "shipped", "count": 2, "pct": 28}],
    "steering": [{"name": "delegated", "count": 4, "pct": 57}, {"name": "directed", "count": 3, "pct": 43}],
    "topics": [{"name": "Acme Corp", "count": 9}, {"name": "testing", "count": 5}],
}


@pytest.mark.parametrize("has_reflect,cards,seconds", [(True, 13, 52), (False, 10, 40)])
def test_plan_opens_on_the_thesis_and_drops_on_the_plot_twist(has_reflect, cards, seconds):
    plan = W.plan_cards(has_reflect)
    assert len(plan) == cards and plan[0] == "intro" and plan[-1] == "outro"
    assert sum(W.card_seconds(plan)) == seconds and "first" not in plan and "words" not in plan
    assert W.drop_card(plan) == "agents" and plan.index("busiest") == plan.index("agents") - 1
    assert W.drop_seconds(plan) % 2 == 0  # on a bar line at 120 BPM
    assert ("type" in plan) is has_reflect and "topics" not in plan and "kinds" not in plan


def test_with_the_reflection_the_drop_lands_mid_film():
    plan = W.plan_cards(True)
    assert 0.3 <= W.drop_seconds(plan) / sum(W.card_seconds(plan)) <= 0.6


def test_charts_hold_long_enough_to_finish_and_the_end_card_to_be_read():
    secs = dict(zip(W.plan_cards(True), W.card_seconds(W.plan_cards(True))))
    assert secs["month"] == secs["hour"] == secs["prompts"] == 4  # a 2 s cut showed half-grown bars
    assert secs["busiest"] == 2 and secs["outro"] == 6


def test_the_calendar_marks_the_longest_streak():
    s = summary()
    s["activity"]["by_day"] = {"2026-03-02": 4, "2026-03-03": 2, "2026-03-05": 9, "2026-03-06": 1, "2026-03-07": 1}
    s["activity"]["last_day"] = "2026-03-07"
    p = W.build_payload(s, 2026)
    a, b = p["streak_cells"]
    assert b - a + 1 == 3 and p["calendar"][a] == 9


def test_every_planned_card_exists_in_the_template():
    page = (W.ASSETS / "standard.html").read_text(encoding="utf-8")
    defined = set(re.findall(r'\ncard\("([a-z]+)"', page))
    assert set(W.plan_cards(True)) | set(W.plan_cards(True, show_topics=True)) <= defined


def test_payload_without_reflect_has_no_reflect_cards():
    p = W.build_payload(summary(), 2026)
    assert p["reflect_through"] is None and p["topics"] == [] and "sessions" not in p
    assert p["busiest_day"] == "Mar 2" and p["peak_hour"] == 11 and p["families"][0] == ["Claude Code", 30]
    assert W.duration(p) == 40


def test_payload_with_reflect_hides_topics_and_names_the_type():
    p = W.build_payload(summary(), 2026, REFLECT, hide_topics=["acme corp"], reflect_through="2026-11-15",
                        show_topics=True)
    assert [t[0] for t in p["topics"]] == ["testing"] and "topics" in p["plan"]
    assert p["agent_type"]["name"] == "The Dispatcher" and p["reflect_through"] == "Nov 15"
    assert W.duration(p) == 56  # 52 + the opt-in topics card


def test_empty_year_is_an_error_not_an_empty_film():
    with pytest.raises(W.NoDataError):
        W.build_payload(summary(prompts=0), 2026)


def test_page_inlines_data_and_fonts_and_keeps_the_render_contract(tmp_path):
    p = W.build_payload(summary(), 2026, REFLECT, reflect_through="2026-11-15")
    page = W.write_page(p, tmp_path / "index.html").read_text(encoding="utf-8")
    assert "/*DATA*/" not in page and "/*FONT:" not in page
    assert "window.renderAt = function" in page and "window.__ready = true" in page
    assert SECRET not in page


def test_page_passes_motion_lint_when_motion_lab_is_installed(tmp_path):
    lint = R.find_script("motion-lab", "scripts/motion_lint.py")
    if lint is None:
        pytest.skip("motion-lab not installed")
    page = W.write_page(W.build_payload(summary(), 2026), tmp_path / "index.html")
    assert subprocess.run([sys.executable, str(lint), str(page)], capture_output=True).returncode == 0


def test_score_matches_the_plan(tmp_path):
    pytest.importorskip("numpy")
    from yia.wrapped import score as S

    out = S.write_score(tmp_path / "s.wav", seconds=48, drop=24)
    with wave.open(str(out)) as w:
        assert w.getnframes() == 48 * S.SR and w.getnchannels() == 2
        frames = w.readframes(w.getnframes())
    import numpy as np

    pcm = np.frombuffer(frames, dtype="<i2").reshape(-1, 2).astype(float)
    sec = [float(np.sqrt((pcm[i * S.SR:(i + 1) * S.SR] ** 2).mean())) for i in range(48)]
    loudest = int(np.argmax(sec))
    assert 0.3 * 48 <= loudest <= 0.65 * 48, loudest  # soundcraft: the strongest second at 30-60%
    rms = lambda a, b: float(np.sqrt((pcm[int(a * S.SR):int(b * S.SR)] ** 2).mean()))
    assert rms(23.75, 24.0) < 0.1 * rms(22.8, 23.4)  # a beat of air before the drop, not just a quiet break


def test_cli_refuses_an_empty_ledger(tmp_path):
    cfg = tmp_path / "c.json"
    cfg.write_text(json.dumps({}), encoding="utf-8")
    run = subprocess.run([sys.executable, str(SCRIPTS / "year_in_ai.py"), "wrapped", "--year", "2026",
                          "--ledger", str(tmp_path / "ledger"), "--config", str(cfg), "--no-reflect",
                          "--outdir", str(tmp_path / "out")], capture_output=True, text=True)
    assert run.returncode == 3 and "no human-written prompts" in run.stderr


def test_cards_the_data_cannot_carry_are_dropped():
    plan = W.plan_cards(False, has_agents=False, harnesses=1)
    assert "agents" not in plan and "harnesses" not in plan
    assert W.drop_card(plan) == "busiest" and plan[-1] == "outro"
    s = summary()
    s["agents_own"] = {"replies": 0, "words": 0}
    s["by_harness"] = {"claude-cli": 40}
    p = W.build_payload(s, 2026)
    assert "agents" not in p["plan"] and "harnesses" not in p["plan"] and W.duration(p) == 32


def test_free_text_topics_stay_off_the_reel_by_default(tmp_path):
    r = dict(REFLECT, topics=[{"name": SECRET, "count": 9}, {"name": "<img src=x onerror=alert(1)>", "count": 3}])
    p = W.build_payload(summary(), 2026, r)
    assert "topics" not in p["plan"] and p["topics"] == []
    assert p["kinds"] == [["build", 57]]  # only the digest schema's own labels
    page = W.write_page(p, tmp_path / "index.html").read_text(encoding="utf-8")
    assert SECRET not in page and "onerror" not in page


def test_labels_are_set_as_text_never_markup():
    page = (W.ASSETS / "standard.html").read_text(encoding="utf-8")
    assert "textContent = text" in page
    assert not re.search(r"innerHTML = `[^`]*\$\{(name|val|k|v)\}", page)


def test_no_hours_drops_the_hour_card():
    s = summary()
    s["activity"]["by_hour"] = [0] * 24  # an export-only fold keeps no hours
    assert "hour" not in W.build_payload(s, 2026)["plan"]


def test_unknown_steering_never_names_a_type():
    r = dict(REFLECT, steering=[{"name": SECRET, "count": 9, "pct": 90}])
    p = W.build_payload(summary(), 2026, r)
    assert "type" not in p["plan"] and SECRET not in json.dumps(p)


def test_an_explicit_skills_root_reaches_filmcraft_verify(tmp_path):
    cmd = R.verify_cmd(Path("/x/filmcraft.py"), tmp_path / "f.mp4", 48, "0,1,2", Path("/opt/acme"))
    assert cmd[-2:] == ["--skills-root", "/opt/acme"]
    assert "--skills-root" not in R.verify_cmd(Path("/x/filmcraft.py"), tmp_path / "f.mp4", 48, "0,1,2", None)


def _ledger_with_prompts(tmp_path):
    """A tiny Claude Code store with prompts a person typed, harvested into a fresh ledger."""
    import datetime as dt

    store = tmp_path / "claude"
    recs = []
    for k in range(12):
        ts = dt.datetime(2026, 3, 1 + k, 15, 0, tzinfo=dt.timezone.utc).isoformat().replace("+00:00", "Z")
        recs.append({"type": "user", "uuid": f"u{k}", "entrypoint": "cli", "timestamp": ts,
                     "message": {"role": "user", "content": f"prompt number {k} about the {['cache', 'parser', 'queue'][k % 3]} {k * 7}"}})
        recs.append({"type": "assistant", "uuid": f"a{k}", "entrypoint": "cli", "timestamp": ts,
                     "message": {"role": "assistant", "content": [{"type": "text", "text": "done " * 40}]}})
    (store / "-p").mkdir(parents=True)
    (store / "-p" / "s.jsonl").write_text("\n".join(json.dumps(r) for r in recs) + "\n", encoding="utf-8")
    cfg = tmp_path / "c.json"
    cfg.write_text("{}", encoding="utf-8")
    base = [sys.executable, str(SCRIPTS / "year_in_ai.py")]
    h = subprocess.run(base + ["harvest", "--backfill", "--no-defaults", "--root", f"claude_projects={store}",
                               "--ledger", str(tmp_path / "ledger"), "--config", str(cfg)], capture_output=True, text=True)
    assert h.returncode == 0, h.stderr
    return base + ["wrapped", "--year", "2026", "--ledger", str(tmp_path / "ledger"), "--config", str(cfg), "--no-reflect"]


def test_own_style_is_the_default_and_writes_a_brief_not_a_page(tmp_path):
    pytest.importorskip("numpy")
    cmd = _ledger_with_prompts(tmp_path) + ["--outdir", str(tmp_path / "out")]
    run = subprocess.run(cmd, capture_output=True, text=True)
    assert run.returncode == 0, run.stderr
    brief = (tmp_path / "out" / "brief.md").read_text(encoding="utf-8")
    assert "{{" not in brief and "`busiest`" in brief and "renderAt" in brief
    assert not (tmp_path / "out" / "index.html").exists()
    data = json.loads((tmp_path / "out" / "data.json").read_text(encoding="utf-8"))
    assert data["prompts"] == 12 and data["plan"][-1] == "outro"
    with wave.open(str(tmp_path / "out" / "score.wav")) as w:
        assert w.getnframes() == W.duration(data) * w.getframerate()
    again = subprocess.run(cmd + ["--render"], capture_output=True, text=True)
    assert again.returncode == 2 and "--page" in again.stderr


def test_a_page_in_your_own_style_gets_the_payload(tmp_path):
    pytest.importorskip("numpy")
    mine = tmp_path / "mine.html"
    mine.write_text('<script id="data" type="application/json">/*DATA*/</script>', encoding="utf-8")
    cmd = _ledger_with_prompts(tmp_path) + ["--outdir", str(tmp_path / "out"), "--page", str(mine)]
    run = subprocess.run(cmd, capture_output=True, text=True)
    assert run.returncode == 0, run.stderr
    page = (tmp_path / "out" / "index.html").read_text(encoding="utf-8")
    assert "/*DATA*/" not in page and '"prompts":12' in page


def test_standard_style_ships_a_shader_reel(tmp_path):
    page = W.write_page(W.build_payload(summary(), 2026), tmp_path / "index.html", "standard").read_text(encoding="utf-8")
    assert "bayer4" in page and 'getContext("webgl"' in page and "window.renderAt = function" in page


def test_without_numpy_the_brief_is_written_and_the_exit_names_the_install(tmp_path):
    fake = tmp_path / "nonumpy" / "numpy"
    fake.mkdir(parents=True)
    (fake / "__init__.py").write_text("raise ImportError('no numpy here')\n", encoding="utf-8")
    cmd = _ledger_with_prompts(tmp_path) + ["--outdir", str(tmp_path / "out")]
    env = dict(os.environ, PYTHONPATH=str(tmp_path / "nonumpy"))
    run = subprocess.run(cmd, capture_output=True, text=True, env=env)
    assert run.returncode == 2 and "pip install numpy" in run.stderr
    assert (tmp_path / "out" / "brief.md").exists() and (tmp_path / "out" / "data.json").exists()


def test_a_malformed_reflection_is_an_input_error_not_a_traceback(tmp_path):
    cmd = _ledger_with_prompts(tmp_path)
    cmd.remove("--no-reflect")
    ok = {"totals": {"episodes": 1, "tool_calls": 1, "subagents": 1, "episodes_with_corrections_pct": 0},
          "outcomes": {"merged_prs_linked": 0}}
    nan = json.dumps(ok).replace('"subagents": 1', '"subagents": NaN')   # Python's json reads NaN
    assert "NaN" in nan
    for bad in ("{not json", json.dumps({"totals": {"episodes": "many"}}), json.dumps([1, 2]), nan,
                json.dumps(dict(ok, steering=[{"name": "directed", "pct": True}])),  # a bool is not a number
                json.dumps(dict(ok, steering=[{"name": "directed"}])),          # row without its pct
                json.dumps(dict(ok, kinds=[{"name": "build", "pct": "57"}])),    # pct as a string
                json.dumps(dict(ok, outcome_status=[{"name": "shipped"}]))):
        (tmp_path / "r.json").write_text(bad, encoding="utf-8")
        run = subprocess.run(cmd + ["--reflect", str(tmp_path / "r.json"), "--outdir", str(tmp_path / "out")],
                             capture_output=True, text=True)
        assert run.returncode == 2 and "Traceback" not in run.stderr and "cannot use the reflection" in run.stderr


def _playwright_dir():
    """A directory whose node_modules resolves Playwright: $YIA_TEST_PLAYWRIGHT_DIR, else none."""
    d = os.environ.get("YIA_TEST_PLAYWRIGHT_DIR")
    return Path(d) if d and (Path(d) / "node_modules" / "playwright").exists() else None


def test_the_standard_shader_compiles_and_renders_purely(tmp_path):
    """Render a short standard page through motion-lab with WebGL; --verify re-renders the first, middle and
    last frames in a fresh page, out of the first pass's order. Before motion-lab rasterized the DOM on the CPU
    under --webgl, frame 30 here failed 3 runs of 3 (GPU text raster, 1/255 by call history)."""
    render = R.find_script("motion-lab", "scripts/render.mjs")
    pw = _playwright_dir()
    if render is None or pw is None or not shutil.which("node"):
        if os.environ.get("YIA_TEST_PLAYWRIGHT_DIR"):  # CI sets it: a skip there would hide a broken shader
            raise AssertionError(f"YIA_TEST_PLAYWRIGHT_DIR is set but the render cannot run: {render}, {pw}")
        pytest.skip("needs motion-lab, node and YIA_TEST_PLAYWRIGHT_DIR (a dir with Playwright installed)")
    p = W.build_payload(summary(), 2026, REFLECT, reflect_through="2026-11-15")
    p["plan"] = ["intro", "month", "busiest", "days", "outro"]  # every data-driven scene kind, kept short
    p["seconds"] = W.card_seconds(p["plan"])
    W.write_page(p, tmp_path / "index.html", "standard")
    (tmp_path / "node_modules").symlink_to(pw / "node_modules")
    run = subprocess.run(["node", str(render), "index.html", "--seconds", str(W.duration(p)), "--fps", "3", "--width", "1080",
                          "--height", "1920", "--serve", "--webgl", "--verify", "--out", "out"],
                         cwd=tmp_path, capture_output=True, text=True, timeout=600)
    manifest = json.loads((tmp_path / "out" / "manifest.json").read_text(encoding="utf-8"))
    assert run.returncode == 0, (run.returncode, manifest.get("page_errors"), manifest.get("verify"))
    assert manifest["page_errors"] == [] and manifest["verify"]["pure"] is True


def test_the_brief_lists_each_card_length_and_the_real_drop_card(tmp_path):
    p = W.build_payload(summary(), 2026, REFLECT, reflect_through="2026-11-15")
    brief = W.write_brief(p, tmp_path / "brief.md", W.duration(p), W.drop_seconds(p["plan"])).read_text(encoding="utf-8")
    assert "{{" not in brief and "4 s per card" not in brief
    assert f"on the `{W.drop_card(p['plan'])}` card" in brief and W.drop_card(p["plan"]) == "agents"
    start = 0
    for cid, sec in zip(p["plan"], p["seconds"]):
        assert f"`{cid}`  {start}-{start + sec} s" in brief
        start += sec


def test_the_page_shows_the_planned_card_at_every_boundary(tmp_path):
    """Variable card lengths: at each card's start time the page must show that card, the drop included."""
    pw = _playwright_dir()
    if pw is None or not shutil.which("node"):
        if os.environ.get("YIA_TEST_PLAYWRIGHT_DIR"):
            raise AssertionError("YIA_TEST_PLAYWRIGHT_DIR is set but Playwright cannot run")
        pytest.skip("needs node and YIA_TEST_PLAYWRIGHT_DIR")
    p = W.build_payload(summary(), 2026, REFLECT, reflect_through="2026-11-15")
    page = W.write_page(p, tmp_path / "index.html", "standard")
    starts, t = [], 0
    for sec in p["seconds"]:
        starts.append(t)  # the exact start: a `>` for `>=` regression shows the previous card here
        t += sec
    script = tmp_path / "probe.cjs"
    script.write_text("""
const { chromium } = require(process.argv[2] + '/node_modules/playwright');
(async () => {
  const b = await chromium.launch({ args: ['--use-gl=angle', '--enable-webgl', '--ignore-gpu-blocklist'] });
  const p = await b.newPage({ viewport: { width: 1080, height: 1920 } });
  const out = [];
  for (const t of JSON.parse(process.argv[4])) {
    await p.goto('file://' + process.argv[3] + '?t=' + t); await p.waitForFunction(() => window.__ready);
    out.push(await p.evaluate(() => document.body.dataset.card));
  }
  console.log(JSON.stringify(out)); await b.close();
})();
""", encoding="utf-8")
    run = subprocess.run(["node", str(script), str(pw), str(page), json.dumps(starts)], capture_output=True, text=True,
                         timeout=300)
    assert run.returncode == 0, run.stderr[-800:]
    assert json.loads(run.stdout.strip().splitlines()[-1]) == p["plan"]


def test_every_counter_rolls_in_the_same_time():
    page = (W.ASSETS / "standard.html").read_text(encoding="utf-8")
    assert "ODO_ROLL = 0.6" in page and "roll: ODO_ROLL" in page  # a 2 s card once rolled in 0.3 s


def test_the_public_docs_state_the_timing_contract():
    """SKILL.md, the module docstring and the brief template say what the code does: per-card lengths,
    the drop on the plot twist, and a title band for the kicker."""
    skill = (Path(__file__).resolve().parents[1] / "SKILL.md").read_text(encoding="utf-8")
    brief = (W.ASSETS / "brief.md").read_text(encoding="utf-8")
    for text in (skill, W.__doc__, brief):
        assert "4 s each" not in text and "4 s per card" not in text and "busiest-day card" not in text
    assert "agents answering agents" in skill and "2 s for the busiest-day punch" in skill
    assert "drop_card" in W.__doc__ and "{{DROP_CARD}}" in brief and "title band (y 121–436)" in brief
