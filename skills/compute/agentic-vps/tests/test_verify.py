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


# ---- classify_public_ssh: the perimeter probe must FAIL CLOSED ----

def test_classify_rc0_is_open():
    assert verify.classify_public_ssh(0, "") is True


def test_classify_timeout_macos_is_closed():
    assert verify.classify_public_ssh(255, "ssh: connect to host 1.2.3.4 port 22: Operation timed out") is False


def test_classify_timeout_linux_is_closed():
    assert verify.classify_public_ssh(255, "ssh: connect to host 1.2.3.4 port 22: Connection timed out") is False


def test_classify_refused_is_closed():
    assert verify.classify_public_ssh(255, "ssh: connect to host 1.2.3.4 port 22: Connection refused") is False


def test_classify_no_route_is_closed():
    assert verify.classify_public_ssh(255, "ssh: connect to host 1.2.3.4 port 22: No route to host") is False


def test_classify_permission_denied_is_open():
    # auth reached -> TCP connected -> port OPEN
    assert verify.classify_public_ssh(255, "agent@1.2.3.4: Permission denied (publickey).") is True


def test_classify_host_key_changed_is_open():
    # reviewer's false-negative case: reachable but host key mismatch -> must be OPEN
    assert verify.classify_public_ssh(255, "Host key verification failed.") is True


def test_classify_connection_closed_by_remote_is_open():
    assert verify.classify_public_ssh(255, "Connection closed by remote host") is True


def test_classify_kex_error_is_open():
    assert verify.classify_public_ssh(255, "kex_exchange_identification: read: Connection reset") is True


def test_classify_too_many_auth_is_open():
    assert verify.classify_public_ssh(255, "Received disconnect: Too many authentication failures") is True


def test_classify_unknown_defaults_open():
    # unknown stderr with nonzero rc -> assume OPEN (fail closed for a security gate)
    assert verify.classify_public_ssh(255, "some unexpected ssh error") is True


# ---- docker_firewall_safe & has_nft_docker_guard ----

def test_docker_firewall_safe_passes_without_docker():
    f = _good_facts()
    f["docker_installed"] = False
    f["nft_forward_guard"] = False
    res = verify.evaluate(f)
    gates = {g["key"]: g["ok"] for g in res["gates"]}
    assert gates["docker_firewall_safe"] is True


def test_docker_firewall_safe_warns_when_docker_has_no_nft_guard():
    f = _good_facts()
    f["docker_installed"] = True
    f["nft_forward_guard"] = False
    res = verify.evaluate(f)
    gates = {g["key"]: g["ok"] for g in res["gates"]}
    assert res["ok"] is True  # recommended gate
    assert gates["docker_firewall_safe"] is False


def test_docker_firewall_safe_passes_when_docker_has_nft_guard():
    f = _good_facts()
    f["docker_installed"] = True
    f["nft_forward_guard"] = True
    f["firewall_persisted"] = True
    res = verify.evaluate(f)
    gates = {g["key"]: g["ok"] for g in res["gates"]}
    assert gates["docker_firewall_safe"] is True


def test_docker_firewall_safe_warns_when_guard_not_persisted_across_reboot():
    f = _good_facts()
    f["docker_installed"] = True
    f["nft_forward_guard"] = True
    f["firewall_persisted"] = False
    res = verify.evaluate(f)
    gates = {g["key"]: g["ok"] for g in res["gates"]}
    assert res["ok"] is True  # recommended gate
    assert gates["docker_firewall_safe"] is False


def test_has_nft_docker_guard_accepts_shipped_firewall():
    fw_path = os.path.join(os.path.dirname(__file__), "..", "scripts", "firewall.nft")
    with open(fw_path) as fh:
        ruleset = fh.read()
    assert verify.has_nft_docker_guard(ruleset) is True


def test_has_nft_docker_guard_rejects_input_only_or_empty():
    assert verify.has_nft_docker_guard("") is False
    input_only = "table inet x { chain input { type filter hook input priority filter; reject; } }"
    assert verify.has_nft_docker_guard(input_only) is False
    no_orig_dst = (
        "table inet x {\n"
        "  chain input { type filter hook input priority filter; reject; }\n"
        "  chain forward { type filter hook forward priority filter; reject; }\n"
        "}\n"
    )
    assert verify.has_nft_docker_guard(no_orig_dst) is False


def test_has_nft_docker_guard_rejects_comments_and_stock_iptables_nft():
    # Stock Ubuntu 24.04 Docker + Tailscale iptables-nft output + misleading comments must NOT pass
    stock_docker_tailscale = (
        "# hook input hook forward ct original proto-dst reject\n"
        "table ip filter {\n"
        "  chain INPUT { type filter hook input priority filter; policy accept; jump ts-input; }\n"
        "  chain FORWARD { type filter hook forward priority filter; policy drop; jump DOCKER-USER; }\n"
        "  chain ts-input { drop; }\n"
        "}\n"
    )
    assert verify.has_nft_docker_guard(stock_docker_tailscale) is False


def test_has_nft_docker_guard_rejects_unguarded_forward_chain():
    # input jumps to guard, but forward does NOT jump to guard -> must FAIL
    decoupled = (
        "table inet agentic_vps {\n"
        "  chain guard {\n"
        "    meta l4proto tcp ct original proto-dst @public_tcp accept\n"
        "    reject\n"
        "  }\n"
        "  chain input { type filter hook input priority filter; policy accept; jump guard; }\n"
        "  chain forward { type filter hook forward priority filter; policy accept; }\n"
        "}\n"
    )
    assert verify.has_nft_docker_guard(decoupled) is False
