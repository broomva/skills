# Changelog

## [Unreleased]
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
