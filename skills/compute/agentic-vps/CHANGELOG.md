# Changelog

## [Unreleased]
- `provision.sh`: every remote `curl | bash` installer has a switch
  (`INSTALL_NODE`, `INSTALL_RUST`, `INSTALL_BUN`, new `INSTALL_TAILSCALE`).
  Root's keys reach the agent only with `COPY_ROOT_KEYS=1`, merged without
  removing existing keys (idempotent). Tested with stubbed commands.
- Docs: the agent account is root-equivalent (passwordless sudo); containment
  is the VPS boundary plus network isolation.
- Phase 3: detect the real sshd port, allow it and `tailscale0` before
  `ufw --force enable`, require a fresh tailnet login after enabling, then close.
  `staging_check.py` gains `allow_public_ssh` / `firewall_enabled` and enforces it.
- `verify.py`: public SSH probe is a TCP connect; only "refused" is closed,
  timeouts / no route / DNS errors are inconclusive and fail the gate.
  `--ssh-port`; `--user` no longer applies to the public probe.
- `verify.py --user` (default `agent`) replaces the hardcoded `agent@` login.
- Docs: UFW enable before closing public SSH; Docker-published ports bypass UFW;
  vendor `curl | bash` installers listed; gate list matches `verify.py`.
- `provision.sh`: git identity set via `sudo -u "$AGENT_USER" -H git config`
  (no shell re-quoting of `GIT_NAME` / `GIT_EMAIL`).

## [0.1.0] — 2026-06-26
- Initial release. Distilled from a production hardening session.
- `scripts/provision.sh` — idempotent capability-preserving provisioning.
- `scripts/staging_check.py` — deterministic lockout-safe staging gate.
- `scripts/verify.py` — capability-preserving invariant evaluator.
