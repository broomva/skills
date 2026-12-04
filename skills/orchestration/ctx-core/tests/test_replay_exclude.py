"""The replay's exclusion list is local configuration, not code (BRO-4377)."""
import json

import ctx
import ctx_s1_replay as R

SCOPES = ctx.Scopes({}, {})


def test_nothing_is_excluded_when_nothing_is_configured(monkeypatch, tmp_path):
    monkeypatch.delenv("CTX_REPLAY_EXCLUDE", raising=False)
    monkeypatch.setenv("CTX_CORE_CONFIG", str(tmp_path / "absent.json"))
    assert R._excluded_segments() == []
    assert R._excluded("/home/u/work/acme-client/app") is False


def test_a_configured_segment_excludes_the_transcript(monkeypatch, tmp_path):
    cfg = tmp_path / "ctx-core.json"
    cfg.write_text(json.dumps({"replayExcludePaths": ["acme-client", "beta"]}))
    monkeypatch.delenv("CTX_REPLAY_EXCLUDE", raising=False)
    monkeypatch.setenv("CTX_CORE_CONFIG", str(cfg))
    assert R.infer_where("/home/u/work/acme-client/app", None, SCOPES) == (None, None)
    assert R.infer_where("/home/u/beta", None, SCOPES) == (None, None)
    # a segment must match whole: a longer name that merely contains it is kept
    assert R._excluded("/home/u/betamax/app") is False


def test_the_environment_wins_over_the_file(monkeypatch, tmp_path):
    cfg = tmp_path / "ctx-core.json"
    cfg.write_text(json.dumps({"replayExcludePaths": ["from-file"]}))
    monkeypatch.setenv("CTX_CORE_CONFIG", str(cfg))
    monkeypatch.setenv("CTX_REPLAY_EXCLUDE", "from-env")
    assert R._excluded("/x/from-env/y") and not R._excluded("/x/from-file/y")
