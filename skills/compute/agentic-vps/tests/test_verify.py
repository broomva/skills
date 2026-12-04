"""Unit tests for the agentic-vps verification gate (pure core)."""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scripts"))

import verify  # noqa: E402


def _good_facts():
    return {
        "agent_uid": 1000,
        "agent_passwordless_sudo": True,
        "slice_memory_max": "7516192768",
        "slice_tasks_max": "8192",
        "tailscale_ip": "100.64.0.1",
        "public_ssh_open": False,
        "secrets_in_env": [],
        "snapshot_exists": True,
        "claude_default_mode": "bypassPermissions",
    }


def test_fully_compliant_box_passes():
    res = verify.evaluate(_good_facts())
    assert res["ok"] is True
    assert res["failed_required"] == []


def test_root_agent_fails_required():
    f = _good_facts(); f["agent_uid"] = 0
    res = verify.evaluate(f)
    assert res["ok"] is False
    assert "agent_nonroot" in res["failed_required"]


def test_public_ssh_open_fails():
    f = _good_facts(); f["public_ssh_open"] = True
    res = verify.evaluate(f)
    assert res["ok"] is False
    assert "public_ssh_closed" in res["failed_required"]


def test_unknown_public_ssh_state_fails_required():
    # None (couldn't probe) must NOT pass the closed gate
    f = _good_facts(); f["public_ssh_open"] = None
    res = verify.evaluate(f)
    assert "public_ssh_closed" in res["failed_required"]


def test_secret_in_env_fails():
    f = _good_facts(); f["secrets_in_env"] = ["ANTHROPIC_API_KEY"]
    res = verify.evaluate(f)
    assert res["ok"] is False
    assert "no_secrets_in_env" in res["failed_required"]


def test_missing_tailscale_fails():
    f = _good_facts(); f["tailscale_ip"] = ""
    res = verify.evaluate(f)
    assert "tailscale_up" in res["failed_required"]


def test_missing_caps_fails():
    f = _good_facts(); f["slice_tasks_max"] = ""
    res = verify.evaluate(f)
    assert "resource_caps" in res["failed_required"]


def test_recommended_gate_does_not_fail_overall():
    # missing snapshot + claude config are recommended -> overall still ok
    f = _good_facts(); f["snapshot_exists"] = False; f["claude_default_mode"] = ""
    res = verify.evaluate(f)
    assert res["ok"] is True
    keys = {g["key"]: g["ok"] for g in res["gates"]}
    assert keys["snapshot_exists"] is False
    assert keys["claude_config"] is False


# ---- find_secrets_in_env ----

def test_find_secrets_detects_export_and_plain():
    dump = "PATH=/usr/bin\nexport GITHUB_TOKEN=ghp_xxx\nANTHROPIC_API_KEY=sk-ant-yyy\n"
    found = verify.find_secrets_in_env(dump)
    assert "GITHUB_TOKEN" in found
    assert "ANTHROPIC_API_KEY" in found


def test_find_secrets_ignores_comments():
    dump = "# ANTHROPIC_API_KEY=not-real-just-a-comment\nPATH=/usr/bin\n"
    assert verify.find_secrets_in_env(dump) == []


def test_find_secrets_clean_env():
    assert verify.find_secrets_in_env("PATH=/usr/bin\nHOME=/home/agent\n") == []


# ---- probe_tcp: only "connection refused" proves the public SSH port closed ----
import errno  # noqa: E402
import socket  # noqa: E402


class _Sock:
    def __init__(self, recv_exc=None, banner=b"SSH-2.0-OpenSSH_9.6\r\n"):
        self.recv_exc, self.banner, self.closed = recv_exc, banner, False

    def settimeout(self, _t):
        pass

    def recv(self, _n):
        if self.recv_exc:
            raise self.recv_exc
        return self.banner

    def close(self):
        self.closed = True


def _connect_ok(sock):
    return lambda _addr, _timeout: sock


def _connect_raises(exc):
    def connect(_addr, _timeout):
        raise exc
    return connect


def test_probe_connect_with_banner_is_open():
    assert verify.probe_tcp("203.0.113.5", 22, connect=_connect_ok(_Sock())) == verify.OPEN


def test_probe_banner_timeout_is_still_open():
    # TCP accepted the connection; the banner never came. The port is reachable.
    sock = _Sock(recv_exc=socket.timeout("timed out"))
    assert verify.probe_tcp("203.0.113.5", 22, connect=_connect_ok(sock)) == verify.OPEN
    assert sock.closed


def test_probe_refused_is_closed():
    exc = ConnectionRefusedError(errno.ECONNREFUSED, "Connection refused")
    assert verify.probe_tcp("203.0.113.5", 22, connect=_connect_raises(exc)) == verify.CLOSED


def test_probe_connect_timeout_is_inconclusive():
    # a filtered port and a dead verifier network look identical: not proof of closed
    exc = socket.timeout("timed out")
    assert verify.probe_tcp("203.0.113.5", 22, connect=_connect_raises(exc)) == verify.INCONCLUSIVE


def test_probe_no_route_is_inconclusive():
    exc = OSError(errno.EHOSTUNREACH, "No route to host")
    assert verify.probe_tcp("203.0.113.5", 22, connect=_connect_raises(exc)) == verify.INCONCLUSIVE


def test_probe_network_unreachable_is_inconclusive():
    exc = OSError(errno.ENETUNREACH, "Network is unreachable")
    assert verify.probe_tcp("203.0.113.5", 22, connect=_connect_raises(exc)) == verify.INCONCLUSIVE


def test_probe_dns_failure_is_inconclusive():
    exc = socket.gaierror(socket.EAI_NONAME, "Name or service not known")
    assert verify.probe_tcp("no-such-host.invalid", 22, connect=_connect_raises(exc)) == verify.INCONCLUSIVE


def test_classify_any_open_port_is_open():
    assert verify.classify_public_ssh([verify.CLOSED, verify.OPEN]) is True


def test_classify_all_refused_is_closed():
    assert verify.classify_public_ssh([verify.CLOSED, verify.CLOSED]) is False


def test_classify_inconclusive_is_unknown_and_fails_gate():
    state = verify.classify_public_ssh([verify.CLOSED, verify.INCONCLUSIVE])
    assert state is None
    f = _good_facts(); f["public_ssh_open"] = state
    assert "public_ssh_closed" in verify.evaluate(f)["failed_required"]


def test_classify_nothing_probed_is_unknown():
    assert verify.classify_public_ssh([]) is None


# ---- CLI wrapper, with ssh and the TCP probe stubbed ----
class _Done:
    def __init__(self, stdout="", stderr="", returncode=0):
        self.stdout, self.stderr, self.returncode = stdout, stderr, returncode


def _run_cli(monkeypatch, argv, probe_state=verify.CLOSED, sshd_ports="22"):
    ssh_calls, probes = [], []

    def fake_run(cmd, **_kw):
        ssh_calls.append(cmd)
        return _Done(stdout=sshd_ports if "sshd -T" in cmd[-1] else "")

    def fake_probe(host, port, timeout=8.0, connect=None):
        probes.append((host, port))
        return probe_state

    monkeypatch.setattr(verify.subprocess, "run", fake_run)
    monkeypatch.setattr(verify, "probe_tcp", fake_probe)
    rc = verify.main(argv)
    return rc, {c[-2] for c in ssh_calls if c and c[0] == "ssh"}, probes


def test_user_defaults_to_agent(monkeypatch):
    _, targets, _ = _run_cli(monkeypatch, ["--host", "100.64.0.1", "--public-ip", "203.0.113.5"])
    assert targets == {"agent@100.64.0.1"}


def test_user_flag_sets_host_login(monkeypatch):
    _, targets, _ = _run_cli(monkeypatch, ["--host", "100.64.0.1", "--public-ip", "203.0.113.5", "--user", "ops"])
    assert targets == {"ops@100.64.0.1"}


def test_explicit_user_at_host_is_kept(monkeypatch):
    _, targets, _ = _run_cli(monkeypatch, ["--host", "dev@100.64.0.1", "--public-ip", "203.0.113.5", "--user", "ops"])
    assert targets == {"dev@100.64.0.1"}


def test_probe_uses_the_port_sshd_reports(monkeypatch):
    _, _, probes = _run_cli(monkeypatch, ["--host", "100.64.0.1", "--public-ip", "203.0.113.5"],
                            sshd_ports="2222")
    assert probes == [("203.0.113.5", 2222)]


def test_explicit_ssh_port_overrides_detection(monkeypatch):
    _, _, probes = _run_cli(monkeypatch, ["--host", "100.64.0.1", "--public-ip", "203.0.113.5",
                                          "--ssh-port", "22", "--ssh-port", "2222"])
    assert probes == [("203.0.113.5", 22), ("203.0.113.5", 2222)]


def test_inconclusive_probe_fails_the_run(monkeypatch, capsys):
    rc, _, _ = _run_cli(monkeypatch, ["--host", "100.64.0.1", "--public-ip", "203.0.113.5"],
                        probe_state=verify.INCONCLUSIVE)
    out = capsys.readouterr().out
    assert rc == 1
    assert "[FAIL] public_ssh_closed" in out and ":22 inconclusive" in out
