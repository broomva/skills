# agentic-vps

Provision and harden a fresh Linux VPS into an **autonomous-agent dev host** using
the **capability-preserving model**: the box *is* the sandbox — full agent autonomy
inside it, contained by isolation (the VPS boundary + VPN-only access + snapshot +
no long-lived secrets), **not** by restricting the agent.

> **The agent account is root-equivalent.** It has passwordless sudo, so the
> Unix account is not a containment boundary. Containment is the VPS/VM itself
> plus network isolation (VPN-only, no public SSH).

> Design principle: *secure, but don't limit capability or autonomy.*

## Install

```
npx skills add broomva/skills --skill agentic-vps
```

## Use

```
# 1. provision (idempotent, run as root). Each remote `curl | bash` installer
#    has a switch: INSTALL_NODE / INSTALL_RUST / INSTALL_BUN / INSTALL_TAILSCALE=0
#    skips it. COPY_ROOT_KEYS=1 merges root's authorized_keys into the agent's
#    (off by default; never removes existing keys).
ssh root@<host> 'AGENT_USER=agent bash -s' < scripts/provision.sh

# 2. perimeter — allow the real sshd port + tailscale0, enable UFW, then a FRESH
#    tailnet login, THEN close public SSH (validate the plan first)
python3 scripts/staging_check.py snapshot oob_console_confirmed vpn_up \
        vpn_ssh_verified allow_public_ssh allow_vpn_ssh firewall_enabled \
        vpn_ssh_verified close_public_ssh

# 3. verify the capability-preserving invariants hold
python3 scripts/verify.py --host <tailnet-ip> --public-ip <public-ip> --user agent
```

## What's deterministic

| Script | Role | Tested |
|---|---|---|
| `scripts/provision.sh` | idempotent install + caps + config | `bash -n` + shellcheck + `tests/test_provision.py` (stubbed commands) |
| `scripts/staging_check.py` | lockout-safe ordering gate (pure `check_sequence`) | `tests/test_staging_check.py` |
| `scripts/verify.py` | invariant evaluator (pure `evaluate`) | `tests/test_verify.py` |

The latent parts (which provider, which toolchains, how the user authenticates)
stay in the agent's judgment per `SKILL.md`.

## Threat model

An agent holding private data, reading untrusted input and able to reach the
outside world can be steered into leaking that data. This design keeps
long-lived secrets out of its reach and makes any compromise contained (an
isolated box reachable only over the VPN) and reversible (snapshot). See `SKILL.md`.

Provenance: distilled from a production hardening session.
