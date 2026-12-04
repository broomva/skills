#!/usr/bin/env python3
"""agentic-vps lockout-safety staging checker.

The single hardest-won lesson from a production hardening session: you can lock yourself
(and the agent) out of a box by closing public SSH before the VPN path is proven.
This encodes the safe ordering as a PURE function over a planned step sequence,
so a plan that would cause lockout fails deterministically — before it runs.

Recognized step kinds (order-significant):
  snapshot                  - take a provider snapshot / rollback point
  vpn_up                    - bring up the mesh VPN (tailscale up / wg)
  vpn_ssh_verified          - confirmed ssh over the VPN IP in a fresh session
  allow_public_ssh          - firewall: allow the port sshd actually listens on
                              (`sshd -T | awk '/^port /{print $2}'`), not an assumed 22
  allow_vpn_ssh             - firewall: allow SSH over the VPN interface
                              (`ufw allow in on tailscale0`)
  firewall_enabled          - firewall switched on (`ufw --force enable`)
  close_public_ssh          - firewall/UFW: remove the public SSH rule (UFW + edge)
  oob_console_confirmed     - out-of-band console (Browser Terminal) confirmed

`vpn_ssh_verified` means a FRESH login (a new session, not the one that made the
change). It may appear more than once; closing public SSH needs one AFTER the
last firewall change, because a check from before the firewall went up proves
nothing about the path that firewall leaves open.

A step kind may appear with extra free-text after a colon (ignored).
"""
from __future__ import annotations
import argparse

KINDS = {
    "snapshot", "vpn_up", "vpn_ssh_verified", "allow_public_ssh", "allow_vpn_ssh",
    "firewall_enabled", "close_public_ssh", "oob_console_confirmed",
}

FIREWALL_CHANGES = ("allow_public_ssh", "allow_vpn_ssh", "firewall_enabled")


def _fresh_login_after_last_firewall_change(idx, positions) -> bool:
    close = idx("close_public_ssh")
    if close is None:
        return True
    changes = [i for k in FIREWALL_CHANGES for i in positions(k) if i < close]
    last_change = max(changes, default=-1)
    return any(last_change < i < close for i in positions("vpn_ssh_verified"))


# Each rule: (description, predicate(index_of, positions) -> ok)
# index_of(kind) returns the first index of that kind, or None;
# positions(kind) returns every index of that kind.
RULES = [
    ("snapshot must precede closing public SSH",
     lambda idx, _pos: idx("close_public_ssh") is None or (
         idx("snapshot") is not None and idx("snapshot") < idx("close_public_ssh"))),
    ("VPN must be up before closing public SSH",
     lambda idx, _pos: idx("close_public_ssh") is None or (
         idx("vpn_up") is not None and idx("vpn_up") < idx("close_public_ssh"))),
    ("VPN SSH must be VERIFIED before closing public SSH",
     lambda idx, _pos: idx("close_public_ssh") is None or (
         idx("vpn_ssh_verified") is not None and idx("vpn_ssh_verified") < idx("close_public_ssh"))),
    ("must allow VPN SSH path before closing public SSH",
     lambda idx, _pos: idx("close_public_ssh") is None or (
         idx("allow_vpn_ssh") is not None and idx("allow_vpn_ssh") < idx("close_public_ssh"))),
    ("out-of-band console must be confirmed before closing public SSH",
     lambda idx, _pos: idx("close_public_ssh") is None or (
         idx("oob_console_confirmed") is not None and idx("oob_console_confirmed") < idx("close_public_ssh"))),
    ("VPN must be verified AFTER it is brought up (not assumed)",
     lambda idx, _pos: idx("vpn_ssh_verified") is None or idx("vpn_up") is None or (
         idx("vpn_up") < idx("vpn_ssh_verified"))),
    ("allow the actual sshd port before enabling the firewall",
     lambda idx, _pos: idx("firewall_enabled") is None or (
         idx("allow_public_ssh") is not None and idx("allow_public_ssh") < idx("firewall_enabled"))),
    ("allow SSH on the VPN interface before enabling the firewall",
     lambda idx, _pos: idx("firewall_enabled") is None or (
         idx("allow_vpn_ssh") is not None and idx("allow_vpn_ssh") < idx("firewall_enabled"))),
    ("a FRESH VPN SSH login must succeed after the last firewall change, before closing public SSH",
     _fresh_login_after_last_firewall_change),
]


def normalize(steps: list[str]) -> list[str]:
    """Strip free-text after ':' and whitespace; keep only the kind token."""
    return [s.split(":", 1)[0].strip() for s in steps]


def check_sequence(steps: list[str]) -> dict:
    """Pure: validate a planned step sequence against the lockout-safety rules.

    Returns {"ok": bool, "violations": [desc...], "unknown_steps": [...]}.
    """
    kinds = normalize(steps)
    unknown = [k for k in kinds if k and k not in KINDS]

    def index_of(kind: str):
        return kinds.index(kind) if kind in kinds else None

    def positions(kind: str) -> list[int]:
        return [i for i, k in enumerate(kinds) if k == kind]

    violations = [desc for desc, pred in RULES if not pred(index_of, positions)]
    return {"ok": len(violations) == 0 and not unknown,
            "violations": violations, "unknown_steps": unknown}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Check a provisioning plan for lockout safety")
    ap.add_argument("steps", nargs="*", help="ordered step kinds (see module docstring)")
    ap.add_argument("--plan-file", help="newline-separated steps file")
    args = ap.parse_args(argv)

    steps = list(args.steps)
    if args.plan_file:
        with open(args.plan_file) as fh:
            steps += [ln.strip() for ln in fh if ln.strip()]
    if not steps:
        ap.error("provide steps or --plan-file")

    res = check_sequence(steps)
    if res["unknown_steps"]:
        print("UNKNOWN steps:", ", ".join(res["unknown_steps"]))
    for v in res["violations"]:
        print("[VIOLATION]", v)
    print("\nLOCKOUT-SAFE:", "YES" if res["ok"] else "NO")
    return 0 if res["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
