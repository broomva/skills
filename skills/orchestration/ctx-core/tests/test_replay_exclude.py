"""The replay's exclusion list is local configuration, not code (BRO-4377).

The checkout under test is a real git repository registered as a scope, so it is
replayed until the config names one of its path segments; a path that was never
scoped would be dropped either way and prove nothing."""
import json
import subprocess

import pytest

import ctx
import ctx_s1_replay as R


@pytest.fixture
def scoped_checkout(tmp_path, monkeypatch):
    repo = tmp_path / "work" / "acme-client" / "app"
    repo.mkdir(parents=True)
    subprocess.run(["git", "init", "-q", str(repo)], check=True)
    loc = ctx.locate(str(repo), timeout=5)
    assert loc is not None, "git checkout did not resolve"
    scopes = ctx.Scopes({loc.common_dir: "acme-scope"}, {})
    monkeypatch.delenv("CTX_REPLAY_EXCLUDE", raising=False)
    monkeypatch.setenv("CTX_CORE_CONFIG", str(tmp_path / "ctx-core.json"))
    return str(repo), scopes, tmp_path / "ctx-core.json"


def test_a_scoped_checkout_is_replayed_until_the_config_excludes_it(scoped_checkout):
    repo, scopes, cfg = scoped_checkout
    sid, where = R.infer_where(repo, None, scopes)
    assert sid == "acme-scope" and where is not None          # nothing configured: replayed
    cfg.write_text(json.dumps({"replayExcludePaths": ["acme-client"]}))
    assert R.infer_where(repo, None, scopes) == (None, None)   # configured: dropped


def test_a_segment_must_match_whole(scoped_checkout):
    repo, scopes, cfg = scoped_checkout
    cfg.write_text(json.dumps({"replayExcludePaths": ["acme"]}))   # a prefix of acme-client
    assert R.infer_where(repo, None, scopes)[0] == "acme-scope"


def test_the_environment_wins_over_the_file(scoped_checkout, monkeypatch):
    repo, scopes, cfg = scoped_checkout
    cfg.write_text(json.dumps({"replayExcludePaths": ["acme-client"]}))
    monkeypatch.setenv("CTX_REPLAY_EXCLUDE", "something-else")
    assert R.infer_where(repo, None, scopes)[0] == "acme-scope"
    monkeypatch.setenv("CTX_REPLAY_EXCLUDE", "acme-client")
    assert R.infer_where(repo, None, scopes) == (None, None)


@pytest.mark.parametrize("body", ["{not json", json.dumps({"replayExcludePaths": 7}),
                                  json.dumps({"replayExcludePaths": ["ok", 3]}), json.dumps([1, 2])])
def test_an_untrustworthy_config_refuses_instead_of_reading_as_empty(scoped_checkout, body):
    repo, scopes, cfg = scoped_checkout
    cfg.write_text(body)
    with pytest.raises(R.ReplayConfigError):
        R.infer_where(repo, None, scopes)
