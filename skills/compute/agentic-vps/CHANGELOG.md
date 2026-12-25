# Changelog

## [0.2.0] — 2026-12-25
- Added `scripts/firewall.nft` — Docker-safe Tailscale-only `nftables` perimeter guarding both `input` and `forward` via `ct original proto-dst` (prevents `docker run -p` from bypassing UFW while preserving outbound container egress on `docker0`/`br-*` and keeping public TCP/22 closed).
- Updated `scripts/provision.sh` to install `nftables` and configure `/etc/sysctl.d/90-agentic-vps.conf` (AppArmor unprivileged user namespaces + inotify/mmap limits, applied with `sysctl -e -p`).
- Added recommended `docker_firewall_safe` gate and `has_nft_docker_guard()` pure helper in `scripts/verify.py`, plus firewall and sysctl unit tests.

## [0.1.0] — 2026-06-26
- Initial release. Distilled from a production VPS hardening session.
- `scripts/provision.sh` — idempotent capability-preserving provisioning.
- `scripts/staging_check.py` — deterministic lockout-safe staging gate.
- `scripts/verify.py` — capability-preserving invariant evaluator.
