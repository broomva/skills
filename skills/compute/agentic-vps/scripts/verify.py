#!/usr/bin/env python3
"""agentic-vps verification gate.

Evaluates whether a provisioned box meets the *capability-preserving* security
invariants (the box IS the sandbox: contained, not leashed).

The evaluation is a PURE function — `evaluate(facts)` — so it is unit-tested
without any host I/O. The CLI wrapper collects `facts` over SSH and feeds them in.

Gate semantics:
  required gates  -> any FAIL => overall FAIL (exit 1)
  recommended     -> FAIL => WARN only (does not fail the gate unless --strict)
"""
from __future__ import annotations
import argparse
import json
import socket
import subprocess

# (key, required?, human description, predicate over facts)
GATES = [
    ("agent_nonroot", True, "agent runs as a non-root user (uid != 0)",
     lambda f: isinstance(f.get("agent_uid"), int) and f["agent_uid"] != 0),
    ("agent_has_sudo", False, "agent has passwordless sudo (capability preserved)",
     lambda f: bool(f.get("agent_passwordless_sudo"))),
    ("resource_caps", True, "user-slice resource caps set (host-survival)",
     lambda f: bool(f.get("slice_memory_max")) and bool(f.get("slice_tasks_max"))),
    ("tailscale_up", True, "Tailscale is up (VPN reachability path)",
     lambda f: bool(f.get("tailscale_ip"))),
    ("public_ssh_closed", True, "public SSH port refuses connections (perimeter closed; inconclusive fails)",
     lambda f: f.get("public_ssh_open") is False),
    ("no_secrets_in_env", True, "no long-lived broad secret in agent env/.bashrc",
     lambda f: f.get("secrets_in_env") == []),
    ("snapshot_exists", False, "a recovery snapshot exists (reversibility)",
     lambda f: bool(f.get("snapshot_exists"))),
    ("claude_config", False, "Claude Code settings present (bypassPermissions)",
     lambda f: f.get("claude_default_mode") == "bypassPermissions"),
]

# secret env var names that must never be present in the agent's environment/shell init
SECRET_ENV_NAMES = ("ANTHROPIC_API_KEY", "GITHUB_TOKEN", "GH_TOKEN", "AWS_SECRET_ACCESS_KEY", "OPENAI_API_KEY")

# Public-SSH probe states. Only a TCP connection refused proves the port closed.
OPEN, CLOSED, INCONCLUSIVE = "open", "closed", "inconclusive"


def probe_tcp(host: str, port: int, timeout: float = 8.0, connect=None) -> str:
    """Probe one TCP port and classify the result for the perimeter gate.

    - connect succeeds                -> OPEN, even if the SSH banner never arrives
    - connection refused (RST)        -> CLOSED
    - connect timeout, no route, network unreachable, DNS failure, or any other
      local/network error             -> INCONCLUSIVE: a dropped packet or a
      verifier with no route says nothing about whether the port is open.

    `connect` is injectable for tests; it defaults to socket.create_connection.
    """
    connect = connect or socket.create_connection
    try:
        sock = connect((host, port), timeout)
    except ConnectionRefusedError:
        return CLOSED
    except (OSError, ValueError):  # timeout, EHOSTUNREACH, ENETUNREACH, gaierror, ...
        return INCONCLUSIVE
    try:
        sock.settimeout(timeout)
        sock.recv(64)  # banner is informational only; a timeout here is still OPEN
    except OSError:
        pass
    finally:
        try:
            sock.close()
        except OSError:
            pass
    return OPEN


def classify_public_ssh(states: list[str]):
    """Pure: fold per-port probe states into the `public_ssh_open` fact.

    True  -> some port is open (gate FAILS)
    False -> every probed port refused the connection (gate passes)
    None  -> anything inconclusive, or nothing probed (gate FAILS closed)
    """
    if any(st == OPEN for st in states):
        return True
    if states and all(st == CLOSED for st in states):
        return False
    return None


def evaluate(facts: dict) -> dict:
    """Pure evaluation of the capability-preserving invariants.

    Returns {"gates": [{key, required, ok, desc}], "ok": bool, "failed_required": [...]}.
    """
    results = []
    failed_required = []
    for key, required, desc, pred in GATES:
        try:
            ok = bool(pred(facts))
        except Exception:
            ok = False
        results.append({"key": key, "required": required, "ok": ok, "desc": desc})
        if required and not ok:
            failed_required.append(key)
    return {"gates": results, "ok": len(failed_required) == 0, "failed_required": failed_required}


def find_secrets_in_env(env_dump: str) -> list[str]:
    """Pure: given a newline dump of env + shell-init contents, return offending secret names."""
    found = []
    for name in SECRET_ENV_NAMES:
        for line in env_dump.splitlines():
            stripped = line.strip()
            if stripped.startswith("#"):
                continue
            # match `NAME=...` or `export NAME=...`
            if stripped.startswith(f"{name}=") or stripped.startswith(f"export {name}="):
                found.append(name)
                break
    return found


# ---------------------------------------------------------------------------
# I/O wrapper (not unit-tested; thin shell around the pure core)
# ---------------------------------------------------------------------------
def _ssh(host: str, cmd: str, timeout: int = 20) -> str:
    out = subprocess.run(
        ["ssh", "-o", "BatchMode=yes", "-o", f"ConnectTimeout={timeout}", host, cmd],
        capture_output=True, text=True, timeout=timeout + 10,
    )
    return out.stdout.strip()


def collect_facts(host: str, public_ip: str | None, public_ports: list[int] | None = None) -> dict:
    facts: dict = {}
    uid = _ssh(host, "id -u")
    facts["agent_uid"] = int(uid) if uid.isdigit() else None
    facts["agent_passwordless_sudo"] = _ssh(host, "sudo -n true 2>/dev/null && echo yes") == "yes"
    auid = _ssh(host, "id -u")
    facts["slice_memory_max"] = _ssh(host, f"systemctl show user-{auid}.slice -p MemoryMax --value 2>/dev/null")
    facts["slice_tasks_max"] = _ssh(host, f"systemctl show user-{auid}.slice -p TasksMax --value 2>/dev/null")
    facts["tailscale_ip"] = _ssh(host, "tailscale ip -4 2>/dev/null | head -1")
    # capture the LOGIN-shell env (where exported secrets actually live) + all shell-init files
    env_dump = _ssh(host, "bash -lc env 2>/dev/null; cat ~/.bashrc ~/.bash_profile ~/.profile ~/.zshrc 2>/dev/null")
    facts["secrets_in_env"] = find_secrets_in_env(env_dump)
    facts["claude_default_mode"] = _ssh(
        host, "python3 -c \"import json;print(json.load(open(__import__('os').path.expanduser('~/.claude/settings.json'))).get('permissions',{}).get('defaultMode',''))\" 2>/dev/null")
    # Public SSH reachability — a TCP probe from THIS machine against the public IP,
    # on every port sshd listens on (falls back to 22 if the port can't be read).
    # Only "connection refused" on every port counts as closed; a timeout or a
    # missing route is inconclusive and fails the gate (see probe_tcp).
    ports = list(public_ports or [])
    if not ports:
        raw = _ssh(host, "sudo -n sshd -T 2>/dev/null | awk '/^port /{print $2}'")
        ports = [int(x) for x in raw.split() if x.isdigit()] or [22]
    facts["public_ssh_ports"] = ports
    if public_ip:
        states = [probe_tcp(public_ip, port) for port in ports]
        facts["public_ssh_probe"] = dict(zip(map(str, ports), states))
        facts["public_ssh_open"] = classify_public_ssh(states)
    else:
        facts["public_ssh_probe"] = {}
        facts["public_ssh_open"] = None
    return facts


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Verify agentic-vps capability-preserving invariants")
    ap.add_argument("--host", help="ssh target over the tailnet, e.g. 100.x.y.z or agent@100.x.y.z")
    ap.add_argument("--user", default="agent",
                    help="agent login used for --host when it has no user@ (default: agent)")
    ap.add_argument("--public-ip", help="public IP to probe; the SSH port(s) there must refuse connections")
    ap.add_argument("--ssh-port", type=int, action="append", dest="ssh_ports",
                    help="public SSH port to probe (repeatable); default: read from `sshd -T` on the host, else 22")
    ap.add_argument("--facts-json", help="evaluate a facts JSON file instead of SSH (testing/offline)")
    ap.add_argument("--strict", action="store_true", help="treat recommended gate failures as failures")
    args = ap.parse_args(argv)

    if args.facts_json:
        with open(args.facts_json) as fh:
            facts = json.load(fh)
    elif args.host:
        host = args.host if "@" in args.host else f"{args.user}@{args.host}"
        facts = collect_facts(host, args.public_ip, args.ssh_ports)
    else:
        ap.error("one of --host or --facts-json is required")

    res = evaluate(facts)
    for g in res["gates"]:
        mark = "PASS" if g["ok"] else ("FAIL" if g["required"] else "WARN")
        tag = "" if g["required"] else " (recommended)"
        print(f"[{mark}] {g['key']}{tag} — {g['desc']}")
        if g["key"] == "public_ssh_closed" and not g["ok"]:
            probe = facts.get("public_ssh_probe") or {}
            detail = ", ".join(f":{p} {st}" for p, st in probe.items()) or "not probed (no --public-ip)"
            print(f"       probe: {detail}")
    ok = res["ok"] and (not args.strict or all(g["ok"] for g in res["gates"]))
    print("\nOVERALL:", "PASS" if ok else "FAIL")
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
