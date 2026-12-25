"""Unit tests for agentic-vps firewall.nft invariants and provision.sh kernel sysctls."""
from pathlib import Path
import re
import subprocess


SKILL_ROOT = Path(__file__).resolve().parent.parent
FIREWALL_NFT = SKILL_ROOT / "scripts" / "firewall.nft"
PROVISION_SH = SKILL_ROOT / "scripts" / "provision.sh"
NL = chr(10)


def _active_lines(path: Path) -> list[str]:
    return [
        line.strip()
        for line in path.read_text().splitlines()
        if line.strip() and not line.strip().startswith("#")
    ]


def test_firewall_guards_both_input_and_forward_before_docker_dnat():
    text = FIREWALL_NFT.read_text()
    active = NL.join(_active_lines(FIREWALL_NFT))
    assert "type filter hook input" in active
    assert "type filter hook forward" in active
    assert "meta l4proto tcp ct original proto-dst @public_tcp accept" in active
    assert "meta l4proto udp ct original proto-dst @public_udp accept" in active
    assert "counter reject with icmpx admin-prohibited" in active
    # Must admit Tailscale and loopback
    assert '"tailscale0"' in active
    assert '"lo"' in active
    assert "41641" in text


def test_firewall_closes_public_ssh_and_untrusted_lan_by_default():
    active = NL.join(_active_lines(FIREWALL_NFT))
    # public_tcp must NOT open port 22 or any default elements
    pub_tcp_line = next(line for line in active.splitlines() if line.startswith("set public_tcp"))
    assert "elements" not in pub_tcp_line
    assert "22" not in pub_tcp_line
    # Must NOT trust arbitrary RFC1918 LAN neighbors on a rented cloud VPS
    assert "10.0.0.0/8" not in active
    assert "192.168.0.0/16" not in active
    assert "172.16.0.0/12" not in active


def test_firewall_preserves_docker_container_egress_without_wildcard_sets():
    active = NL.join(_active_lines(FIREWALL_NFT))
    assert 'iifname "docker0" accept' in active
    assert 'iifname "br-*" accept' in active
    # nftables rejects wildcard interface names inside anonymous sets `{ ... }`
    assert not re.search(r"(?:iifname|oifname)\s*\{[^}]*\*[^}]*\}", active)


def test_provision_installs_nftables_and_writes_agent_sysctls():
    text = PROVISION_SH.read_text()
    assert "nftables" in text
    start = "cat >/etc/sysctl.d/90-agentic-vps.conf <<'SYSCTL'" + NL
    assert start in text
    body = text.split(start, 1)[1].split(NL + "SYSCTL" + NL, 1)[0]
    parsed = dict(
        (k.strip(), v.strip())
        for line in body.splitlines()
        if line.strip() and not line.strip().startswith("#")
        for k, v in [line.split("=", 1)]
    )
    assert parsed == {
        "kernel.apparmor_restrict_unprivileged_userns": "0",
        "kernel.apparmor_restrict_unprivileged_unconfined": "0",
        "fs.inotify.max_user_watches": "524288",
        "fs.inotify.max_user_instances": "1024",
        "vm.max_map_count": "1048576",
    }
    assert "sysctl -e -p /etc/sysctl.d/90-agentic-vps.conf" in text


def test_provision_parses_as_valid_bash():
    res = subprocess.run(["bash", "-n", str(PROVISION_SH)], capture_output=True, text=True)
    assert res.returncode == 0, res.stderr


def test_systemd_firewall_unit_persists_without_flushing_docker_tables():
    unit = (SKILL_ROOT / "scripts" / "agentic-vps-firewall.service").read_text()
    active = NL.join(
        line.strip()
        for line in unit.splitlines()
        if line.strip() and not line.strip().startswith("#")
    )
    assert "Before=network-pre.target" in active
    assert "ExecStart=/usr/sbin/nft -f /etc/nftables.d/agentic-vps.nft" in active
    assert "ExecStop=/usr/sbin/nft delete table inet agentic_vps" in active
    assert "WantedBy=multi-user.target" in active
    assert "flush ruleset" not in active
