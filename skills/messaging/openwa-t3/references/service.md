# Keep the local gateway running

A foreground OpenWA process stops when its terminal closes. A user service
can restart **the gateway** after a crash. The person managing WhatsApp
still starts the saved session and verifies delivery after each restart.
Sleep, a network outage or a stopped T3 host will interrupt replies. For
continuous service use an awake, trusted host with the approved project,
private state and T3 running. A loopback hook needs T3 on this same host.

## Native service (optional)

Use the native [first installation](first-install.md) first. This service
manages only the pinned checkout under `~/.local/state/openwa-t3/gateway`
with its existing private `data` directory. It requires a macOS GUI login
or a Linux user systemd manager, including on WSL2. Use the same account
that owns the gateway. Keep the service account separate from untrusted
tasks. Never run service setup as root or give it the admin key.

Get the owner's permission for background operation and login startup.
Pause the OpenWA webhook first, then disable the T3 receiver. Stop the
foreground gateway with Ctrl+C. Check that port 12785 is free. From the
installed skill directory, resolve Python and run each step separately.

```sh
PY="$(sh scripts/python.sh)"
"$PY" -I scripts/setup.py service install
"$PY" -I scripts/setup.py service start
"$PY" -I scripts/setup.py service status
"$PY" -I scripts/setup.py doctor
```

For an approved same-machine HTTP hook only, use `service install --local-hook`
in place of `service install`. It sets `SSRF_ALLOWED_HOSTS=127.0.0.1` and
allows OpenWA to reach **every port** on that host. Confirm the private
T3 destination, require signing and keep the guard on. Leave the flag off
for public HTTPS hooks. To change this choice, pause delivery, uninstall
the service and install it again.

The service uses the absolute Node path resolved at install, a clean
environment, loopback port 12785 and `data/service.log`. Protect that file
like a credential. Inspect and rotate it privately with the service stopped.
Installation refuses existing files. The macOS LaunchAgent loads at login
and restarts on exit. Linux enables the user unit on start and restarts on
failure. Neither guarantees operation while logged out. If a command fails,
inspect `local.openwa-t3.gateway` in the user service manager privately.
Do not paste logs, manager output or configuration into a thread.

## Recovery and checks

1. After a crash, pause the webhook and disable the task before resuming.
   Confirm this service owns the listener. Wait for readiness and run
   `doctor`. In the dashboard select **only the previously paired session**
   by its full ID and start it. Keep `AUTO_START_SESSIONS=false`. The
   [0.43.0 session controller](https://github.com/rmyndharis/OpenWA/blob/v0.43.0/src/modules/session/session.controller.ts)
   permits a chat-scoped key to inspect the session, but its start route
   lacks the chat permission required by the
   [API key guard](https://github.com/rmyndharis/OpenWA/blob/v0.43.0/src/modules/auth/guards/api-key.guard.ts).
   Do not broaden the key or supply an admin credential to a worker.
2. From the responder account, with `STATE` set to the existing private
   deployment directory, run the two scope checks below. The optional
   service check applies when the service manager and existing state are
   accessible to the same authorized user. It checks both session readiness
   and a loaded engine. It does not confirm webhook or T3 status.

   ```sh
   "$PY" -I scripts/setup.py service status --state "$STATE"
   "$PY" -I scripts/setup.py check "$STATE" --require-scope
   "$PY" -I scripts/project.py check "$STATE/config.json"
   ```

3. Require observed scope before resuming. Recheck signing, both filters,
   task binding and the exact destination. Review outstanding requests
   privately. The 15-minute webhook age limit can discard stale events.
   A later wake or an approved manual `project.py pending` run can still
   discover older messages stored since the last checkpoint. It cannot
   recover messages the gateway never stored. Reconcile any uncertain
   sends before enabling the T3 receiver and then the OpenWA webhook.
   Never reset the ledger, rerun init or blindly replay missed events.
4. With separate authorization, schedule a private T3 health check to run
   the status command and verify the T3 task is enabled. Have the gateway
   owner confirm the webhook is active in the dashboard. The scoped key
   cannot inspect webhooks. Record unavailable checks as unknown. Alert
   only the owner in a private thread on a failure or unknown status. Never
   send a probe to the chat. No periodic task is installed here. An offline
   T3 host cannot report its own outage.

## Stop or remove

Pause delivery in the same order first. Run one of the following commands.

```sh
"$PY" -I scripts/setup.py service stop
"$PY" -I scripts/setup.py service uninstall
```

Stop unloads the agent until the next login on macOS and disables the user
unit on Linux. Uninstall stops the service and removes its generated file.
Both retain the account, logs, credentials and project ledger. Follow the
[disconnect steps](first-install.md#restart-or-stop) to revoke access.

## Compose and upgrades

Compose uses `restart: unless-stopped`. The Docker engine must be running.
Use `docker compose -f compose.yaml stop` to keep it stopped. Resume with
the Compose launch command in the guide. Repeat the dashboard and scope
checks above, using Compose status in place of native service status.

Before changing Node or OpenWA, pause delivery and uninstall the old native
service with the old skill. Stop the container if using Compose. Back up the
entire stopped gateway data directory or volume, required private settings,
and deployment directory including the SQLite ledger. Encrypt the backup.
Use the next reviewed skill's matching pin, verify its commit, run `npm ci`
and `npm run build:all` in the native checkout, or use the new pinned
Compose image with the existing volume. Reinstall the service if needed.
Repeat the recovery checks before enabling delivery. If migration fails,
keep delivery paused and restore the compatible gateway and backup together.
Reconcile messages since backup before any automatic sends.
