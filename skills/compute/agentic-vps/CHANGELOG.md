# Changelog

## [0.2.0] — 2026-12-25
- Added `scripts/firewall.nft` and `scripts/agentic-vps-firewall.service` — Docker-safe Tailscale-only `nftables` perimeter guarding both `input` and `forward` via `ct original proto-dst`, persisted across reboots before `network-pre.target` without running `flush ruleset` (preventing `docker run -p` from bypassing UFW without wiping Docker/Tailscale `iptables-nft` tables).
- Updated `scripts/provision.sh` to install `nftables` and configure `/etc/sysctl.d/90-agentic-vps.conf` (AppArmor unprivileged user namespaces + inotify/mmap limits, applied with `sysctl -e -p`).
- Added recommended `docker_firewall_safe` gate (checking live `inet` table `input`+`forward` chain guards and reboot persistence) and `has_nft_docker_guard()` structured parser in `scripts/verify.py`, plus firewall and sysctl unit tests.

## [0.1.0] — 2026-06-26
- Initial release. Distilled from a production VPS hardening session.
- `scripts/provision.sh` — idempotent capability-preserving provisioning.
- `scripts/staging_check.py` — deterministic lockout-safe staging gate.
- `scripts/verify.py` — capability-preserving invariant evaluator.
