"""BRO-3192, Codex side: the auth.json snapshot, revoked copies, a logged decision for every balance
outcome, the reason a standby is not a candidate, the forced account chooser and the Arc pre-check."""

import copy as _copy
import json
import time
from pathlib import Path

import pytest
import pm_cli
import pm_store
import provider_manager as pm
from world import SYNTH_CODEX_ROSTER, write_pm_config
from test_codex_provider import _make_dummy_jwt

pytestmark = pytest.mark.new_only
# A small fake Codex machine: a dict keychain, ~/.codex/auth.json in the scratch HOME (conftest), the
# token and usage endpoints stubbed. Measured 2026-10-19: user1@ and user2@ are two users of one
# Team workspace. `codex login` revokes the account its CODEX_HOME holds (BRO-3346): codex_login models
# that, so a login run in the CLI's own home kills the seat here as it did on the Mac.


DEV = "user1@example.com"
CARLOS = "user2@example.com"
DEV_ID = "40bce0c8-d070-52bd-8c04-e56e68d9caad"
CARLOS_ID = "d2bf9686-d830-5b7e-aa50-70d41545c0af"
WS = "00000000-0000-4000-8000-00000000a001"


TEAM = "user3@example.com"
TEAM_ID = "8ddaebc7-a7d4-5e2c-b069-20667876664e"
PRO_WS = "00000000-pro-workspace"


class CodexWorld:
    def __init__(self, monkeypatch, seats=(DEV, CARLOS)):
        # The default world is the two Team-workspace seats these tests were measured on. The roster
        # also holds user3@ (BRO-3222), and a seat with no copy is a re-login candidate, so a test that
        # did not pin the roster would find user3@ where it expects "no candidate".
        write_pm_config(pm.CONFIG_PATH, codexRoster=[a for a in SYNTH_CODEX_ROSTER if a["email"] in seats])
        self.kc = {}
        self.writes = []
        self.refreshed = []
        self.usage_calls = []
        self.revoked = set()
        self.usage_pct = {}
        self.limit_type = {}
        self.throttled = set()
        self.refresh_error = {}
        self.auth = pm_store.CODEX_AUTH_PATH
        monkeypatch.setattr(pm, "read_orca_codex", self._read)
        monkeypatch.setattr(pm, "write_orca_codex", self._write)
        monkeypatch.setattr(pm, "refresh_codex_token", self._refresh)
        monkeypatch.setattr(pm, "fetch_codex_usage_raw", self._usage)
        monkeypatch.setattr(pm, "_guarded_update", lambda path, fn: True)

    def tokens(self, email, rt, ttl=3600, ws=WS):
        return {
            "id_token": _make_dummy_jwt({"email": email, "sub": "sub-" + email.split("@")[0]}),
            "access_token": _make_dummy_jwt({"exp": int(time.time()) + ttl, "rt": rt,
                                             "https://api.openai.com/auth": {"chatgpt_account_id": ws}}),
            "refresh_token": rt,
            "account_id": ws,
        }

    def login(self, email, rt, **kw):
        """`codex login` as email: the CLI writes auth.json (and nothing else)."""
        tokens = self.tokens(email, rt, **kw)
        self.auth.parent.mkdir(parents=True, exist_ok=True)
        self.auth.write_text(json.dumps({"auth_mode": "chatgpt", "tokens": tokens}))
        return tokens

    def codex_login(self, home, email, rt, **kw):
        """The real `codex login` in CODEX_HOME=home: it first revokes the account home/auth.json holds
        (clear_existing_auth_before_login), then writes the new tokens there."""
        auth = Path(home) / "auth.json"
        if auth.exists():
            self.revoked.add(json.loads(auth.read_text())["tokens"]["refresh_token"])
        tokens = self.tokens(email, rt, **kw)
        auth.write_text(json.dumps({"auth_mode": "chatgpt", "tokens": tokens}))
        return tokens

    def fake_login(self, rt, calls=None, during=None):
        """A stand-in for pm_codex_login.run_codex_autonomous_login that logs in as `rt`."""
        def login(email, space_name="Work", timeout=40.0, *, codex_home):
            if calls is not None:
                calls.append((email, space_name))
            if during:
                during()
            self.codex_login(codex_home, email, rt)
            return True, "ok"
        return login

    def save_copy(self, key, email, tokens):
        self.kc[key] = {"auth_mode": "chatgpt", "tokens": _copy.deepcopy(tokens), "email": email}

    def auth_tokens(self):
        return json.loads(self.auth.read_text())["tokens"]

    def _read(self, key):
        return pm_store.Read("ok", _copy.deepcopy(self.kc[key])) if key in self.kc else pm_store.Read("absent", None)

    def _write(self, key, data, timeout=30):
        self.writes.append(key)
        self.kc[key] = _copy.deepcopy(data)
        return True

    def _refresh(self, rt, client_id=None, timeout=30):
        self.refreshed.append(rt)
        if rt in self.refresh_error:
            return 400, None, "HTTP 400: " + json.dumps({"error": {"code": self.refresh_error[rt]}})
        email = DEV if "dev" in rt else CARLOS
        new = self.tokens(email, rt + "-r")
        return 200, {k: new[k] for k in ("id_token", "access_token", "refresh_token")}, ""

    def _usage(self, access_token, account_id):
        rt = pm_store.decode_jwt_unverified(access_token).get("rt")
        self.usage_calls.append(rt)
        if rt in self.revoked:
            return 401, None, "HTTP 401: " + json.dumps({"error": {"message": "Token revoked", "code": "token_revoked"}})
        if rt in self.throttled:
            return 429, None, "HTTP 429: slow down"
        pct = self.usage_pct.get(rt, 10)
        lim = self.limit_type.get(rt)
        return 200, {"plan_type": "team",
                     "rate_limit": {"allowed": lim is None, "limit_reached": lim is not None,
                                    "primary_window": {"used_percent": pct, "limit_window_seconds": 18000},
                                    "secondary_window": {"used_percent": 5, "limit_window_seconds": 604800}},
                     "rate_limit_reached_type": lim}, ""


@pytest.fixture
def cx(monkeypatch):
    return CodexWorld(monkeypatch)


def _events(kind):
    p = Path(pm.PROVIDER_EVENTS_PATH)
    if not p.exists():
        return []
    return [e for e in (json.loads(l) for l in p.read_text().splitlines() if l.strip()) if e.get("event") == kind]


def _rows():
    return {r["email"]: r for r in pm.fetch_codex_usage(force=True)}


def test_a_raw_codex_login_is_snapshotted_into_its_copy_and_only_when_it_changes(cx):
    cli = cx.login(CARLOS, "rt-carlos-1")  # a raw `codex login`: auth.json only
    rows = _rows()
    assert rows[CARLOS]["isActive"] and rows[CARLOS]["telemetry"] == "ok"
    for key in (CARLOS_ID, CARLOS):
        assert key in cx.kc, "auth.json was not snapshotted"
        assert cx.kc[key]["tokens"]["refresh_token"] == "rt-carlos-1" and cx.kc[key]["email"] == CARLOS
    assert _events("codex.snapshot")[-1]["reason"] == "copy_missing"
    n = len(cx.writes)
    _rows()
    assert len(cx.writes) == n, "an unchanged auth.json must not be written again"

    cx.login(CARLOS, "rt-carlos-2")  # the CLI refreshed its own grant
    pm.evaluate_codex_balance(dry_run=True)
    assert cx.kc[CARLOS_ID]["tokens"]["refresh_token"] == "rt-carlos-2"
    assert _events("codex.snapshot")[-1]["reason"] == "tokens_changed"
    assert cx.refreshed == [], "a snapshot never refreshes anything"
    assert cx.auth_tokens()["refresh_token"] == "rt-carlos-2", "auth.json is never written by a snapshot"


def test_token_revoked_marks_the_copy_revoked_and_stops_spending_calls_on_it(cx):
    dev = cx.tokens(DEV, "rt-dev-1")
    cx.save_copy(DEV_ID, DEV, dev)
    cx.login(CARLOS, "rt-carlos-1")
    cx.revoked.add("rt-dev-1")  # a pre-BRO-3346 login of user2@ in ~/.codex revoked user1@'s seat
    rows = _rows()
    assert rows[DEV]["telemetry"] == "revoked" and rows[DEV]["usageStatus"] == "REVOKED"
    assert rows[DEV]["healthReason"] == "token_revoked" and rows[DEV]["needsLogin"]
    assert "revoked (token_revoked)" in rows[DEV]["standbyReason"]
    assert "revokes the account it replaces" in rows[DEV]["standbyReason"]
    assert pm.load_state()["codexHealth"][DEV_ID]["status"] == "revoked"
    assert [a for a in pm.list_codex_accounts() if a["email"] == DEV][0]["health"] == "revoked"
    calls = cx.usage_calls.count("rt-dev-1")
    _rows()
    assert cx.usage_calls.count("rt-dev-1") == calls, "a revoked grant is not sent to the endpoint again"

    cx.login(DEV, "rt-dev-2")  # user1@ logs in again: its new grant is snapshotted, the mark is left behind
    rows = _rows()
    assert rows[DEV]["telemetry"] == "ok" and rows[DEV]["isActive"]
    assert DEV_ID not in pm.load_state().get("codexHealth", {})


def test_a_dead_standby_refresh_grant_is_spent_once(cx):
    dev = cx.tokens(DEV, "rt-dev-1", ttl=10)  # expiring: the usage path refreshes a standby copy
    cx.save_copy(DEV_ID, DEV, dev)
    cx.login(CARLOS, "rt-carlos-1")
    cx.refresh_error["rt-dev-1"] = "refresh_token_reused"
    assert _rows()[DEV]["telemetry"] == "revoked"
    _rows()
    _rows()
    assert cx.refreshed.count("rt-dev-1") == 1


def test_codex_usage_429_is_never_a_rate_limit(cx):
    cx.login(CARLOS, "rt-carlos-1")
    cx.throttled.add("rt-carlos-1")
    rows = _rows()
    assert rows[CARLOS]["telemetry"] == "throttled" and rows[CARLOS]["isRateLimited"] is False
    res = pm.evaluate_codex_balance(dry_run=True)
    assert res["action"] == "hold" and res["code"] == "telemetry_unavailable"


def test_every_codex_balance_outcome_is_logged_with_its_reason(cx, monkeypatch):
    import pm_codex_login
    monkeypatch.setattr(pm_codex_login, "arc_usable", lambda timeout=3.0: (False, "Arc is not running"))
    cx.save_copy(DEV_ID, DEV, cx.tokens(DEV, "rt-dev-1"))
    cx.login(CARLOS, "rt-carlos-1")
    cx.revoked.add("rt-dev-1")

    res = pm.evaluate_codex_balance(reason="hook")
    assert res["action"] == "hold" and res["code"] == "within_budget"
    assert _events("codex.balance.decision"), "a hold was not logged"
    ev = _events("codex.balance.decision")[-1]
    assert ev["action"] == "hold" and ev["code"] == "within_budget" and ev["reason"] == res["reason"]
    assert "revoked" in ev["standbys"][DEV] and ev["source"] == "hook" and ev["trace_id"]

    cx.limit_type["rt-carlos-1"] = "usage_limit_reached"
    res = pm.evaluate_codex_balance(reason="hook")
    assert res["code"] == "relogin_unavailable" and "Arc is not running" in res["reason"]
    assert _events("codex.balance.decision")[-1]["code"] == "relogin_unavailable"
    assert len(_events("codex.balance.decision")) == 2


def test_a_dead_standby_without_an_arc_space_is_not_a_relogin_candidate(cx, monkeypatch):
    """The dry run must not promise a switch the real login cannot make: with Arc usable and no
    Arc space configured for the dead standby, the real login raises, so both hold instead."""
    import pm_codex_login
    write_pm_config(pm.CONFIG_PATH, codexArcSpace=None, codexAccounts={})
    monkeypatch.setattr(pm_codex_login, "arc_usable", lambda timeout=3.0: (True, "ok"))
    cx.save_copy(DEV_ID, DEV, cx.tokens(DEV, "rt-dev-1"))
    cx.login(CARLOS, "rt-carlos-1")
    cx.revoked.add("rt-dev-1")
    cx.limit_type["rt-carlos-1"] = "usage_limit_reached"
    for dry in (True, False):
        res = pm.evaluate_codex_balance(dry_run=dry)
        assert res["action"] == "hold" and res["code"] == "relogin_space_unset", res
        assert "codexArcSpace" in res["reason"]


def test_usage_says_why_a_standby_is_not_a_candidate(cx, capsys, monkeypatch):
    cx.save_copy(DEV_ID, DEV, cx.tokens(DEV, "rt-dev-1"))
    cx.login(CARLOS, "rt-carlos-1")
    cx.revoked.add("rt-dev-1")
    monkeypatch.setattr("sys.argv", ["provider_manager.py", "usage", "--provider", "codex"])
    pm_cli.main(pm)
    out = capsys.readouterr().out
    dev_line = next(l for l in out.splitlines() if DEV in l)
    carlos_line = next(l for l in out.splitlines() if CARLOS in l)
    assert "REVOKED (token_revoked)" in dev_line and "re-login is needed" in dev_line
    assert carlos_line.rstrip().endswith("active") and "OK" in carlos_line


def test_shared_workspace_out_of_credits_never_switches_seats(cx, monkeypatch):
    import pm_codex_login
    monkeypatch.setattr(pm_codex_login, "arc_usable", lambda timeout=3.0: pytest.fail("no re-login may be tried"))
    cx.save_copy(CARLOS_ID, CARLOS, cx.tokens(CARLOS, "rt-carlos-1"))
    cx.login(DEV, "rt-dev-1")
    cx.limit_type["rt-dev-1"] = "workspace_credits_depleted"
    rows = _rows()
    assert "workspace credits are shared" in (rows[CARLOS]["standbyReason"] or "")
    res = pm.evaluate_codex_balance()
    assert res["action"] == "hold" and res["code"] == "no_candidate"
    assert cx.auth_tokens()["refresh_token"] == "rt-dev-1"


def test_relogin_forces_the_account_chooser_in_the_configured_arc_space(cx, monkeypatch):
    import pm_codex_login
    write_pm_config(pm.CONFIG_PATH, codexAccounts={CARLOS: {"arcSpace": "Second"}})
    calls = []
    monkeypatch.setattr(pm_codex_login, "arc_usable", lambda timeout=3.0: (True, "ok"))
    monkeypatch.setattr(pm_codex_login, "run_codex_autonomous_login", cx.fake_login("rt-carlos-new", calls))
    cx.save_copy(CARLOS_ID, CARLOS, cx.tokens(CARLOS, "rt-carlos-1"))
    cx.login(DEV, "rt-dev-1")
    cx.revoked.add("rt-carlos-1")
    cx.usage_pct["rt-dev-1"] = 97
    res = pm.evaluate_codex_balance(reason="hook")
    assert res["code"] == "relogin_needs_a_limit" and calls == [], "97% still works: no seat revoked for it"

    cx.limit_type["rt-dev-1"] = "usage_limit_reached"
    res = pm.evaluate_codex_balance(reason="hook")
    assert res["action"] == "switched" and res["method"] == "autonomous_browser_login"
    assert calls == [(CARLOS, "Second")]
    assert cx.kc[CARLOS_ID]["tokens"]["refresh_token"] == "rt-carlos-new"
    assert cx.auth_tokens()["refresh_token"] == "rt-dev-1", "the outgoing home remains authoritative"
    assert "rt-dev-1" not in cx.revoked, "the login revoked the outgoing seat (BRO-3346)"
    assert pm.read_codex_auth().data["tokens"]["refresh_token"] == "rt-carlos-new"
    assert "rt-carlos-1" not in cx.refreshed, "a revoked grant is never spent"

    # a failed re-login is not retried on every kick (each opens an Arc tab)
    cx.login(DEV, "rt-dev-2")
    pm.switch_codex_account(DEV)
    cx.limit_type["rt-dev-2"] = "usage_limit_reached"
    cx.revoked.add("rt-carlos-new")
    pm.update_state(lambda s: s.update(lastCodexSwitch={"at": 0}, codexLoginAttempts={CARLOS: time.time()}))
    res = pm.evaluate_codex_balance(reason="hook")
    assert res["code"] == "relogin_recently_attempted" and len(calls) == 1


def test_the_authorize_url_gets_prompt_login_once():
    url = "https://auth.openai.com/oauth/authorize?response_type=code&client_id=x"
    assert pm_codex_login_mod().with_account_chooser(url) == url + "&prompt=login"
    assert pm_codex_login_mod().with_account_chooser(url + "&prompt=consent") == url + "&prompt=consent"


def pm_codex_login_mod():
    import pm_codex_login
    return pm_codex_login


def test_an_unanswering_arc_is_reported_in_seconds_and_no_login_starts(monkeypatch, tmp_path):
    import subprocess as sp
    mod = pm_codex_login_mod()

    def fake_run(cmd, **kw):
        if cmd[0] == "pgrep":
            return sp.CompletedProcess(cmd, 0, "123\n", "")
        if cmd[0] == "osascript":
            raise sp.TimeoutExpired(cmd, kw.get("timeout"))
        raise AssertionError("unexpected command %s" % cmd)

    monkeypatch.setattr(mod, "is_arc_available", lambda: True)
    monkeypatch.setattr(mod.subprocess, "run", fake_run)
    monkeypatch.setattr(mod.subprocess, "Popen", lambda *a, **k: pytest.fail("codex login must not start"))
    ok, why = mod.arc_usable()
    assert not ok and why.startswith("Arc not answering AppleScript")
    scratch = tmp_path / "scratch-home"
    scratch.mkdir()
    ok, msg = mod.run_codex_autonomous_login(CARLOS, space_name="Second", codex_home=scratch)
    assert not ok and "Arc not answering AppleScript" in msg


def test_arc_not_running_is_reported_without_starting_it(monkeypatch):
    import subprocess as sp
    mod = pm_codex_login_mod()
    seen = []

    def fake_run(cmd, **kw):
        seen.append(cmd[0])
        return sp.CompletedProcess(cmd, 1, "", "")

    monkeypatch.setattr(mod, "is_arc_available", lambda: True)
    monkeypatch.setattr(mod.subprocess, "run", fake_run)
    assert mod.arc_usable() == (False, "Arc is not running")
    assert seen == ["pgrep"], "`tell application \"Arc\"` would launch it"


def test_a_throttled_active_seat_is_never_moved_on_its_old_numbers(cx, monkeypatch):
    """Stratum B (BRO-3192 review): a usage 429 keeps the last numbers for display; acting on them
    started an Arc re-login (which revokes the live seat) from a 5-hour-old 96%."""
    import pm_codex_login
    monkeypatch.setattr(pm_codex_login, "arc_usable", lambda timeout=3.0: (True, "ok"))
    logins = []
    monkeypatch.setattr(pm_codex_login, "run_codex_autonomous_login",
                        lambda *a, **k: logins.append(a) or (False, "refused by the test"))
    cx.save_copy(CARLOS_ID, CARLOS, cx.tokens(CARLOS, "rt-carlos-1"))
    cx.login(DEV, "rt-dev-1")
    cx.revoked.add("rt-carlos-1")
    cx.usage_pct["rt-dev-1"] = 96
    assert _rows()[DEV]["primary"]["usedPercent"] == 96
    cache = json.loads(Path(pm.USAGE_CACHE_PATH).read_text())
    cache["codex:" + DEV]["cachedAt"] -= 5 * 3600
    Path(pm.USAGE_CACHE_PATH).write_text(json.dumps(cache))
    cx.throttled.add("rt-dev-1")
    rows = _rows()
    assert rows[DEV]["telemetry"] == "throttled" and rows[DEV]["primary"]["usedPercent"] == 96
    try:
        res = pm.evaluate_codex_balance(reason="hook")
    except pm_store.StoreError as e:
        res = {"action": "raised", "code": str(e)}
    assert logins == [], "a re-login started on unreadable numbers"
    assert res["action"] == "hold" and res["code"] == "telemetry_unavailable"


def test_a_transient_standby_refresh_failure_is_not_a_relogin_candidate(cx, monkeypatch):
    import pm_codex_login
    monkeypatch.setattr(pm_codex_login, "arc_usable", lambda timeout=3.0: pytest.fail("no re-login for a blip"))
    cx.save_copy(CARLOS_ID, CARLOS, cx.tokens(CARLOS, "rt-carlos-1", ttl=10))
    cx.login(DEV, "rt-dev-1")
    cx.limit_type["rt-dev-1"] = "usage_limit_reached"  # limited: the re-login fallback is reachable
    monkeypatch.setattr(pm, "refresh_codex_token", lambda rt, client_id=None, timeout=30: (None, None, "timed out"))
    rows = _rows()
    assert rows[CARLOS]["telemetry"] == "unavailable" and not rows[CARLOS]["needsLogin"]
    res = pm.evaluate_codex_balance(reason="hook")
    assert res["action"] == "hold" and res["code"] == "no_candidate"


def test_a_copy_rotated_by_another_writer_is_not_spent(cx):
    stale = cx.tokens(CARLOS, "rt-carlos-1", ttl=10)
    cx.save_copy(CARLOS_ID, CARLOS, cx.tokens(CARLOS, "rt-carlos-2"))  # a switch rotated it meanwhile
    cx.login(DEV, "rt-dev-1")
    assert pm._refresh_codex_copy(CARLOS_ID, CARLOS, stale) == (None, "copy_changed")
    assert cx.refreshed == []


def _no_login(monkeypatch):
    import pm_codex_login
    logins = []
    monkeypatch.setattr(pm_codex_login, "arc_usable", lambda timeout=3.0: (True, "ok"))
    monkeypatch.setattr(pm_codex_login, "run_codex_autonomous_login",
                        lambda *a, **k: logins.append(a) or (False, "refused by the test"))
    return logins


def test_a_switch_whose_target_copy_cannot_be_read_never_relogs_in(cx, monkeypatch):
    """Stratum B round 2: a keychain read error is not an absent copy; treating it as one started a
    browser login, which revokes the live seat."""
    logins = _no_login(monkeypatch)
    cx.save_copy(CARLOS_ID, CARLOS, cx.tokens(CARLOS, "rt-carlos-1"))
    cx.login(DEV, "rt-dev-1")
    real_read = cx._read
    monkeypatch.setattr(pm, "read_orca_codex", lambda k: pm_store.Read("error", None, "security rc 36")
                        if k in (CARLOS_ID, CARLOS) else real_read(k))
    with pytest.raises(pm_store.StoreError, match="could not be read"):
        pm.switch_codex_account(CARLOS)
    assert logins == [] and cx.auth_tokens()["refresh_token"] == "rt-dev-1"


def test_a_switch_whose_target_copy_changed_meanwhile_never_relogs_in(cx, monkeypatch):
    logins = _no_login(monkeypatch)
    cx.save_copy(CARLOS_ID, CARLOS, cx.tokens(CARLOS, "rt-carlos-1"))
    cx.login(DEV, "rt-dev-1")
    real_read = cx._read
    reads = {"n": 0}

    def rotating_read(key):  # another writer rotates user2@'s copy right after the switch reads it
        if key == CARLOS_ID:
            reads["n"] += 1
            if reads["n"] == 3:
                cx.save_copy(CARLOS_ID, CARLOS, cx.tokens(CARLOS, "rt-carlos-2"))
        return real_read(key)

    monkeypatch.setattr(pm, "read_orca_codex", rotating_read)
    with pytest.raises(pm_store.StoreError, match="copy_changed"):
        pm.switch_codex_account(CARLOS)
    assert logins == [] and cx.refreshed == [] and cx.auth_tokens()["refresh_token"] == "rt-dev-1"


def test_an_odd_standby_401_is_not_a_relogin_candidate(cx, monkeypatch):
    logins = _no_login(monkeypatch)
    cx.save_copy(CARLOS_ID, CARLOS, cx.tokens(CARLOS, "rt-carlos-1"))
    cx.login(DEV, "rt-dev-1")
    cx.limit_type["rt-dev-1"] = "usage_limit_reached"  # limited: the re-login fallback is reachable
    real_usage = cx._usage
    monkeypatch.setattr(pm, "fetch_codex_usage_raw", lambda at, acc: (401, None, "HTTP 401: <html>gateway</html>")
                        if pm_store.decode_jwt_unverified(at).get("rt") == "rt-carlos-1" else real_usage(at, acc))
    rows = _rows()
    assert rows[CARLOS]["telemetry"] == "auth_expired" and "not re-logged in" in rows[CARLOS]["standbyReason"]
    res = pm.evaluate_codex_balance(reason="hook")
    assert res["code"] == "no_candidate" and logins == []


@pytest.mark.parametrize("errored", [(CARLOS_ID,), (CARLOS,), (CARLOS_ID, CARLOS)],
                         ids=["id-key", "email-key", "both-keys"])
def test_an_unreadable_copy_under_any_key_is_never_absent(cx, monkeypatch, errored):
    """Stratum B round 3: with the id key absent and the email key unreadable, the copy read as
    "no saved copy", a re-login reason. One reader now decides, for every caller."""
    logins = _no_login(monkeypatch)
    cx.login(DEV, "rt-dev-1")
    cx.limit_type["rt-dev-1"] = "usage_limit_reached"  # limited: the re-login fallback is reachable
    real_read = cx._read
    monkeypatch.setattr(pm, "read_orca_codex", lambda k: pm_store.Read("error", None, "security rc 36")
                        if k in errored else real_read(k))
    assert pm.read_codex_copy(CARLOS_ID, CARLOS).status == "error"
    rows = _rows()
    assert rows[CARLOS]["telemetry"] == "unavailable" and not rows[CARLOS]["needsLogin"]
    assert pm.evaluate_codex_balance(reason="hook")["code"] == "no_candidate"
    with pytest.raises(pm_store.StoreError, match="could not be read"):
        pm.switch_codex_account(CARLOS)
    assert logins == [] and cx.auth_tokens()["refresh_token"] == "rt-dev-1"


def test_a_missing_copy_reads_absent_and_may_be_relogged_in(cx):
    assert pm.read_codex_copy(CARLOS_ID, CARLOS).status == "absent"
    cx.save_copy(CARLOS, CARLOS, cx.tokens(CARLOS, "rt-carlos-1"))
    assert pm.read_codex_copy(CARLOS_ID, CARLOS).status == "ok"


def test_a_refresh_401_without_a_dead_grant_code_marks_nothing(cx, monkeypatch):
    cx.save_copy(CARLOS_ID, CARLOS, cx.tokens(CARLOS, "rt-carlos-1", ttl=10))
    cx.login(DEV, "rt-dev-1")
    monkeypatch.setattr(pm, "refresh_codex_token", lambda rt, client_id=None, timeout=30: (401, None, "HTTP 401: <html>gateway</html>"))
    rows = _rows()
    assert rows[CARLOS]["telemetry"] == "unavailable"
    assert CARLOS_ID not in pm.load_state().get("codexHealth", {})


_REFRESH_OUTCOMES = {
    "ok": (200, None, ""),
    "network": (None, None, "timed out"),
    "server_5xx": (503, None, "HTTP 503: unavailable"),
    "gateway_401": (401, None, "HTTP 401: <html>gateway</html>"),
    "odd_400": (400, None, "HTTP 400: " + json.dumps({"error": {"code": "invalid_request"}})),
    "invalid_grant": (400, None, "HTTP 400: " + json.dumps({"error": "invalid_grant"})),
    "reused": (400, None, "HTTP 400: " + json.dumps({"error": {"code": "refresh_token_reused"}})),
}
_DEAD = {"invalid_grant", "reused"}


@pytest.mark.parametrize("copy_state", ["ok", "absent", "error"])
@pytest.mark.parametrize("outcome", sorted(_REFRESH_OUTCOMES))
def test_a_switch_relogs_in_only_for_a_missing_copy_or_a_dead_grant(cx, monkeypatch, copy_state, outcome):
    """The re-login invariant as a property (suggested by the continuation review): across every
    keychain read status and every refresh outcome, a browser re-login (which revokes the live seat)
    starts only when the copy is genuinely absent or the token endpoint named the grant dead."""
    logins = _no_login(monkeypatch)
    cx.login(DEV, "rt-dev-1")
    if copy_state == "ok":
        cx.save_copy(CARLOS_ID, CARLOS, cx.tokens(CARLOS, "rt-carlos-1"))
    elif copy_state == "error":
        real_read = cx._read
        monkeypatch.setattr(pm, "read_orca_codex", lambda k: pm_store.Read("error", None, "security rc 36")
                            if k in (CARLOS_ID, CARLOS) else real_read(k))
    code, data, err = _REFRESH_OUTCOMES[outcome]
    if outcome == "ok":
        new = cx.tokens(CARLOS, "rt-carlos-2")
        data = {k: new[k] for k in ("id_token", "access_token", "refresh_token")}
    monkeypatch.setattr(pm, "refresh_codex_token", lambda rt, client_id=None, timeout=30: (code, data, err))
    try:
        pm.switch_codex_account(CARLOS)
    except pm_store.StoreError:
        pass
    may_relogin = copy_state == "absent" or (copy_state == "ok" and outcome in _DEAD)
    assert bool(logins) == may_relogin, (copy_state, outcome, logins)
    if not logins and not (copy_state == "ok" and outcome == "ok"):
        assert cx.auth_tokens()["refresh_token"] == "rt-dev-1", "the live seat was touched"


def test_a_seat_without_a_copy_is_not_relogged_in_when_the_workspace_is_out_of_credits(cx, monkeypatch):
    """Final Stratum B round: a standby with no saved copy has no known workspace, so the shared-credits
    guard skipped it and a browser login (revoking the live seat) was tried for nothing."""
    logins = _no_login(monkeypatch)
    cx.login(DEV, "rt-dev-1")
    cx.limit_type["rt-dev-1"] = "workspace_credits_depleted"
    try:
        res = pm.evaluate_codex_balance()
    except pm_store.StoreError as e:
        res = {"action": "raised", "code": str(e)}
    assert logins == [], "a re-login was tried inside a workspace out of credits"
    assert res["action"] == "hold" and res["code"] == "no_candidate"


def test_a_dead_seat_known_to_be_in_another_workspace_may_still_be_relogged_in(cx, monkeypatch):
    logins = _no_login(monkeypatch)
    cx.save_copy(CARLOS_ID, CARLOS, cx.tokens(CARLOS, "rt-carlos-1", ws="other-workspace"))
    cx.login(DEV, "rt-dev-1")
    cx.revoked.add("rt-carlos-1")
    cx.limit_type["rt-dev-1"] = "workspace_credits_depleted"
    with pytest.raises(pm_store.StoreError, match="refused by the test"):
        pm.evaluate_codex_balance()
    assert logins and logins[0][0] == CARLOS


def test_the_pro_seat_is_the_failover_while_the_team_workspace_is_out_of_credits(monkeypatch):
    """BRO-3222: user3@ sits in its own workspace, so with the Team workspace out of credits it is the
    one standby worth a re-login, while user2@ in the same workspace is still refused."""
    w = CodexWorld(monkeypatch, seats=(DEV, CARLOS, TEAM))
    logins = _no_login(monkeypatch)
    w.save_copy(CARLOS_ID, CARLOS, w.tokens(CARLOS, "rt-carlos-1"))
    w.save_copy(TEAM_ID, TEAM, w.tokens(TEAM, "rt-team-1", ws=PRO_WS))
    w.login(DEV, "rt-dev-1")
    w.revoked.update({"rt-carlos-1", "rt-team-1"})
    w.limit_type["rt-dev-1"] = "workspace_credits_depleted"
    with pytest.raises(pm_store.StoreError, match="refused by the test"):
        pm.evaluate_codex_balance()
    assert [l[0] for l in logins] == [TEAM]


def test_the_real_roster_never_relogs_a_pro_seat_with_no_copy_while_credits_are_out(monkeypatch):
    """P20 r1 on PR 289: with the default three-seat roster (no pin), a user3@ that was never logged in
    on this machine has no copy and so no known workspace. While the Team workspace is out of credits
    it must not be re-logged in, since that would revoke the live seat for nothing (guard M54)."""
    w = CodexWorld(monkeypatch, seats=(DEV, CARLOS, TEAM))
    logins = _no_login(monkeypatch)
    w.login(DEV, "rt-dev-1")
    w.limit_type["rt-dev-1"] = "workspace_credits_depleted"
    res = pm.evaluate_codex_balance()
    assert logins == [], "a seat of unknown workspace was re-logged in while credits were out"
    assert res["action"] == "hold"


def test_an_orca_id_for_the_pro_seat_still_finds_its_copy_by_email(monkeypatch):
    """P20 r1 on PR 289: if Orca lists user3@ under its own id, codex_roster keeps Orca's record. The
    copy is saved under both id and email, so the email key still finds it, and a live copy is not
    read as "no copy" (which could start a re-login)."""
    w = CodexWorld(monkeypatch, seats=(DEV, CARLOS, TEAM))
    monkeypatch.setattr(pm, "get_orca_data", lambda: {"settings": {"codexManagedAccounts": [
        {"id": "orca-own-team-id", "email": TEAM, "authMethod": "chatgpt"}]}})
    w.save_copy(TEAM, TEAM, w.tokens(TEAM, "rt-team-1", ws=PRO_WS))
    w.login(DEV, "rt-dev-1")
    team = [a for a in pm.list_codex_accounts() if a["email"] == TEAM]
    assert len(team) == 1 and team[0]["id"] == "orca-own-team-id"
    assert team[0]["hasStoredCredentials"] and not team[0]["needsLogin"]


def test_a_login_never_revokes_the_cli_seat(cx, monkeypatch):
    """BRO-3346: `codex login` revokes the account its CODEX_HOME holds. Run in ~/.codex it killed the
    live seat and the saved copy sharing its grant, which read as "one live Codex seat at a time"."""
    import pm_codex_login
    homes = []
    login = cx.fake_login("rt-carlos-new")
    monkeypatch.setattr(pm_codex_login, "run_codex_autonomous_login",
                        lambda email, space_name="Work", timeout=40.0, *, codex_home:
                        homes.append(Path(codex_home)) or login(email, space_name, codex_home=codex_home))
    cx.login(DEV, "rt-dev-1")
    res = pm.login_codex_headless(CARLOS)
    assert "rt-dev-1" not in cx.revoked, "the login revoked the CLI's seat"
    assert cx.auth_tokens()["refresh_token"] == "rt-dev-1", "a login leaves the CLI on its account"
    assert res["activated"] is False and res["active"] == DEV
    assert cx.kc[CARLOS_ID]["tokens"]["refresh_token"] == "rt-carlos-new" == cx.kc[CARLOS]["tokens"]["refresh_token"]
    assert pm.read_codex_copy(DEV_ID, DEV).data["tokens"]["refresh_token"] == "rt-dev-1"
    assert homes and homes[0] != cx.auth.parent and not homes[0].exists(), "the scratch home (tokens) is removed"
    assert (pm.load_state().get("lastCodexSwitch") or {}).get("to") != CARLOS, "no seat moved, no switch"
    rows = _rows()
    assert rows[DEV]["telemetry"] == "ok" and rows[CARLOS]["telemetry"] == "ok", "both seats live at once"


def test_a_login_into_a_cli_without_auth_json_makes_it_active(cx, monkeypatch):
    import pm_codex_login
    monkeypatch.setattr(pm_codex_login, "run_codex_autonomous_login", cx.fake_login("rt-carlos-new"))
    res = pm.login_codex_headless(CARLOS)
    assert res["activated"] is True and pm.read_codex_auth().data["tokens"]["refresh_token"] == "rt-carlos-new"
    assert (pm.load_state().get("lastCodexSwitch") or {}).get("method") == "login_headless"


def test_a_seat_rotated_during_the_login_is_saved_with_its_new_grant(cx, monkeypatch):
    """A refresh during login stays in the outgoing home; selection never overwrites that home."""
    import pm_codex_login
    monkeypatch.setattr(pm_codex_login, "arc_usable", lambda timeout=3.0: (True, "ok"))
    monkeypatch.setattr(pm_codex_login, "run_codex_autonomous_login",
                        cx.fake_login("rt-carlos-new", during=lambda: cx.login(DEV, "rt-dev-2")))
    cx.login(DEV, "rt-dev-1")
    res = pm.switch_codex_account(CARLOS)
    assert res["method"] == "autonomous_browser_login" and pm.read_codex_auth().data["tokens"]["refresh_token"] == "rt-carlos-new"
    assert pm.read_codex_copy(DEV_ID, DEV).data["tokens"]["refresh_token"] == "rt-dev-2", "read the outgoing home, never a spent saved copy"
    assert not ({"rt-dev-1", "rt-dev-2"} & cx.revoked)


def test_a_login_signing_in_the_wrong_account_saves_nothing(cx, monkeypatch):
    import pm_codex_login
    wrong = cx.fake_login("rt-dev-x")
    monkeypatch.setattr(pm_codex_login, "run_codex_autonomous_login",
                        lambda email, space_name="Work", timeout=40.0, *, codex_home:
                        wrong(DEV, space_name, codex_home=codex_home))
    cx.login(DEV, "rt-dev-1")
    with pytest.raises(pm_store.StoreError, match="not user2"):
        pm.login_codex_headless(CARLOS)
    assert CARLOS_ID not in cx.kc and cx.auth_tokens()["refresh_token"] == "rt-dev-1"


def test_a_login_refuses_the_cli_home_and_a_used_dir(monkeypatch, tmp_path):
    mod = pm_codex_login_mod()
    monkeypatch.setattr(mod, "arc_usable", lambda timeout=3.0: (True, "ok"))

    def no_popen(*a, **k):
        raise AssertionError("codex login must not start")
    monkeypatch.setattr(mod.subprocess, "Popen", no_popen)
    real = pm_store.CODEX_AUTH_PATH.parent
    real.mkdir(parents=True, exist_ok=True)
    ok, msg = mod.run_codex_autonomous_login(CARLOS, codex_home=real)
    assert not ok and msg.startswith("refusing to log in inside the Codex CLI's own home"), msg
    used = tmp_path / "used-home"
    used.mkdir()
    (used / "auth.json").write_text("{}")
    ok, msg = mod.run_codex_autonomous_login(CARLOS, codex_home=used)
    assert not ok and "is not empty" in msg, msg


def test_the_login_command_is_confined_to_the_scratch_home(tmp_path):
    cmd, env = pm_codex_login_mod().codex_login_command(tmp_path)
    assert env.get("CODEX_HOME") == str(tmp_path)
    assert cmd == ["codex", "-c", 'cli_auth_credentials_store="file"', "login"]
