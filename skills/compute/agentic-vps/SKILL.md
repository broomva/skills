---
name: agentic-vps
category: compute
description: >-
  Provision and harden a fresh Linux VPS into an autonomous-agent dev host using
  the capability-preserving model — the box IS the sandbox: full agent autonomy
  inside it (passwordless-sudo user, open egress, YOLO mode, any toolchain),
  contained by ISOLATION (the VPS boundary + VPN-only access + snapshot + no
  long-lived secrets), not by restricting the agent. Composes an idempotent provisioning script, a
  staged firewall/VPN lockout-safe sequence, and a deterministic verification gate.
  USE WHEN setting up a new VPS/cloud box for Claude Code / agentic development,
  hardening a machine to run coding agents unattended, "set up another machine
  like the last one", provisioning an agent dev host, or auditing whether a box
  meets the agentic-host security invariants. NOT FOR generic server hardening
  with no agent on it (that's standard CIS/Lynis), desktop/laptop setup, or
  Kubernetes/multi-tenant clusters. Triggers on "set up a vps for agents",
  "agent dev host", "harden a box for autonomous agents", "new agent machine",
  "provision agentic vps", "agentic-vps".
latent_only: false
metadata:
  version: 0.1.0
  provenance: distilled from a production hardening session (2026-06)
---

# agentic-vps — provision & harden a box for autonomous agentic development

The verb for "make me another machine like the one we just set up." Distilled
from a production hardening session. It does **not** reimplement server
hardening — it encodes the *capability-preserving model* and the *lockout-safe
staging sequence* so a future agent reaches for it instead of re-deriving it.

## The one invariant

> **The box IS the sandbox.** Security comes from *containing the blast radius*
> (the VPS/VM boundary · VPN-only access · snapshot rollback · no long-lived
> secrets in the agent's reach), **not** from *restricting the agent* (no tight
> egress allowlist, no permission prompts, no seccomp leashes). The agent gets
> the same freedom it has on a local machine — full sudo, open network, any dep,
> YOLO mode — because a compromise is *contained and reversible*, not *prevented*.

Design principle: **secure, but don't limit capability or autonomy.**

**The agent account is not a boundary.** With passwordless sudo (and the docker
group) the agent user is root-equivalent on the VPS: anything it runs can become
root. Running it as a separate login keeps root's own files and keys out of
casual reach and makes its actions attributable; it does not contain it.
Containment is the VPS/VM boundary plus network isolation (VPN-only access, no
public SSH). Do not put anything on this box that a root compromise must not
see.

Threat model in two lines: an agent that holds private data, reads untrusted
input, and can talk to the outside world can be steered into leaking that data
(the "lethal trifecta"). This design denies the first leg — no long-lived broad
secret in the agent's reach — and makes any compromise contained (an isolated
box reachable only over the VPN) and reversible (snapshot), instead of leashing
the agent.

## Hard rules (the lockout-safety sequence)

These are non-negotiable ordering constraints. `scripts/staging_check.py`
enforces them deterministically — a plan that violates them fails the gate.

1. **Snapshot before any risky change.** A rollback point must exist first.
2. **VPN up + verified BEFORE closing public SSH.** Bring up the mesh VPN
   (Tailscale/WireGuard), then in a *new, independent* session confirm
   `ssh agent@<vpn-ip>` works. That login must happen *after* the firewall is
   enabled — a check from before UFW went up proves nothing about the path it
   leaves open. *Only then* remove the public SSH rule.
3. **Allow the new path before removing the old.** UFW: allow the port sshd
   actually listens on and `allow in on tailscale0` *before* `ufw --force
   enable`, and delete the public rule last. Edge firewall: add the VPN rule,
   verify, then drop the public SSH port and sync.
4. **Verify on a fresh connection after every SSH/firewall change** — never
   assume the change is safe from the session that made it.
5. **Out-of-band recovery must exist** (cloud Browser Terminal / recovery mode)
   before public SSH is closed, since there is no SSH fallback afterward.

## Procedure

### Phase 0 — pre-flight (latent: per-provider control plane)
- Identify the provider control plane (Hostinger VPS MCP, AWS, etc.).
- **Snapshot** the box (Hostinger: `VPS_createSnapshotV1`).
- Confirm out-of-band console access exists.

### Phase 1 — provision (deterministic: `scripts/provision.sh`)
Run as root over SSH — idempotent, safe to re-run:
```
ssh root@<host> 'AGENT_USER=agent bash -s' < scripts/provision.sh
```
Creates the agent user (passwordless sudo + docker, so root-equivalent on the
box — see above), installs the
toolchain (Node, Bun, Rust, gh, Docker, Claude Code + sandbox-runtime),
generous resource caps (host-survival, not throttle), a `bypassPermissions`
Claude config, and git identity. Tailscale is installed but **auth is
interactive** (prints a login URL).

It does **not** touch the agent's `~/.ssh/authorized_keys` unless you opt in
with `COPY_ROOT_KEYS=1`. Then every key line in `/root/.ssh/authorized_keys`
that the agent's file lacks is appended (mode `600`); existing agent keys are
never removed or rewritten, and a re-run adds nothing. Prune root's file first
if it carries keys the agent login should not accept.

It runs four remote installers as `curl | bash`. Each runs only when its switch
is `1` (the default); set it to `0` to skip the step and install by hand after
reviewing the script:

| Switch | Installer | Runs as |
|---|---|---|
| `INSTALL_NODE` | NodeSource `deb.nodesource.com/setup_22.x` | root |
| `INSTALL_RUST` | rustup `sh.rustup.rs` | agent user |
| `INSTALL_BUN` | Bun `bun.sh/install` | agent user |
| `INSTALL_TAILSCALE` | Tailscale `tailscale.com/install.sh` | root |

`INSTALL_DOCKER=0` skips Docker. gh and Docker come from their signed apt
repositories.

> The config also sets `denyRead` on credential dirs, but that **only takes
> effect if you flip `sandbox.enabled=true`** — in the default capability-
> preserving (sandbox-off) mode it is inert. The *primary* secrets protection is
> **no long-lived secret in the agent's env** (Phase 2: interactive OAuth, scoped
> tokens), which `verify.py`'s `no_secrets_in_env` gate actually checks.

### Phase 2 — credentials (latent: user authenticates interactively)
The user SSHes in and logs into the CLIs themselves — **never paste long-lived
broad keys into env**:
- `claude` → `/login` (OAuth, stored in `~/.claude/.credentials.json`)
- `gh auth login && gh auth setup-git` (prefer a **fine-grained PAT** scoped to
  specific repos over a broad `repo` OAuth token)

### Phase 3 — perimeter (deterministic order; see Hard rules)
Precondition: out-of-band console access (Phase 0) is confirmed. After this
phase there is no SSH fallback.

1. `tailscale up --hostname=<name>` → the user authorizes the printed URL.
   Confirm `ssh agent@<tailnet-ip>` works from a new session.
2. Read the port sshd really listens on — it is not always 22:
   `SSH_PORT=$(sudo sshd -T | awk '/^port /{print $2}' | head -1)`
   (if this prints several ports, allow each one).
3. Stage the rules while public SSH still works, then enable:
   ```
   sudo ufw default deny incoming
   sudo ufw default allow outgoing
   sudo ufw allow "$SSH_PORT"/tcp       # the current public path
   sudo ufw allow in on tailscale0      # SSH over the tailnet
   sudo ufw allow 41641/udp             # Tailscale direct connections
   sudo ufw --force enable
   ```
4. **Fresh login over the tailnet, now.** Open a *new* SSH session (not the one
   that ran step 3) to `agent@<tailnet-ip>`. If it fails, fix it from the still-open
   public session or the console; do not continue.
5. Only after step 4 succeeds: `sudo ufw delete allow "$SSH_PORT"/tcp`, then
   one more new tailnet login to confirm.
6. Edge firewall: add UDP 41641, verify, remove the public SSH port, sync.

`staging_check.py` encodes this order (`allow_public_ssh`, `allow_vpn_ssh`,
`firewall_enabled`, then a `vpn_ssh_verified` after the last firewall change,
then `close_public_ssh`). Sources: Tailscale, "Use UFW to lock down an Ubuntu
server" (https://tailscale.com/kb/1077/secure-server-ubuntu, also at
https://tailscale.com/docs/how-to/secure-ubuntu-server-with-ufw); Ubuntu UFW
documentation (https://help.ubuntu.com/community/UFW).

> **Docker-published ports bypass UFW.** Docker writes its own iptables rules, so
> `-p 8080:8080` is reachable from the internet even with UFW denying it. Bind
> container ports to `127.0.0.1` or the tailnet IP (`-p 127.0.0.1:8080:8080`).

### Phase 4 — verify (deterministic: `scripts/verify.py`)
Collect facts from the box and assert the capability-preserving invariants:
```
python3 scripts/verify.py --host <tailnet-ip> --public-ip <ip> [--user agent] [--ssh-port N]
```
`--user` (default `agent`) is the login used for `--host` when it has no
`user@`. The public check is a TCP probe from your machine to each SSH port
(read with `sshd -T` on the host, else 22; `--ssh-port` overrides). A completed
TCP connection is **open** even if no banner arrives; only *connection refused*
counts as **closed**. A connect timeout, no route, DNS failure or local network
error is **inconclusive** and fails the gate: a dropped packet and a verifier
with no network look the same, so neither proves the port is closed.

Gates (required): agent login is not uid 0 · resource caps set · Tailscale up ·
public SSH closed (needs `--public-ip`; without it, or when inconclusive, the
gate fails) · no long-lived secret in agent env. Recommended (WARN only, FAIL with `--strict`):
passwordless sudo · Claude settings in `bypassPermissions` mode · snapshot
exists. The snapshot lives in the provider's control plane, so `verify.py`
cannot see it over SSH; it reports WARN unless you pass it in `--facts-json`.

## What's deterministic vs latent

| Deterministic (scripts + tested) | Latent (agent judgment) |
|---|---|
| `provision.sh` — idempotent install steps | which provider / control plane |
| `staging_check.py` — lockout-safe ordering | which toolchains this box needs |
| `verify.py` — invariant evaluation | how the user authenticates (OAuth vs PAT) |
| the 5 hard rules | when to defer Tier-3 monitoring |

## Anti-rationalization

| Excuse | Reality |
|---|---|
| "Just close :22, the VPN's up." | Not until `ssh agent@<vpn-ip>` is verified in a *second* session. `staging_check.py` fails the plan otherwise. |
| "Lock the agent down hard." | That violates the one invariant. Contain the blast radius; don't leash the agent. |
| "Put the API key in `.bashrc` so it's always there." | Long-lived broad secret in the agent's reach = leakable by any injected command. `verify.py` fails on it. |
| "Skip the snapshot, it's a fresh box." | The snapshot is the only reversibility. Hard rule 1. |

## References
- `scripts/provision.sh`, `scripts/staging_check.py`, `scripts/verify.py` — the
  deterministic parts, in this folder.
- Tests live in the source repo (github.com/broomva/skills):
  `python3 -m pytest tests/ -v`.
