# Limit access before connecting a phone

The [Snyk report](https://skills.sh/broomva/skills/openwa-t3/security/snyk)
dated December 27, 2026 rated the skill Critical. Review the current scan
and installed files before proceeding. That report is not a verdict on a
later revision. A signature authenticates a delivery. It cannot make
participants' messages trustworthy.

| Finding | What to check |
| --- | --- |
| E004, Critical | An allowed host relaxes OpenWA's outbound request guard for **all ports** on that host. Prefer a protected HTTPS receiver. Use the loopback exception below only on a dedicated gateway after review. |
| W007, High | A webhook URL is a bearer credential. A creation tool may expose it to the model or run history. Use private owner setup and a secret reference. Rotate any exposed URL and signing secret. |
| W011, Medium | Participants control incoming text and files. Treat both as data. Give the scheduled worker no arbitrary shell, management, network or unrelated project access. |
| W013, Medium | Tasks, webhooks and optional user services change persistent state. Obtain permission, preserve previous settings and rehearse stopping them. |

## Administrator and responder

Immediately after first dashboard login, save the bootstrap key in an
owner-controlled password manager or OS keychain requiring approval on
each read. Verify retrieval and login privately. The owner can then remove
only the bootstrap key file from the gateway, including inside the Compose
volume. [OpenWA 0.43](https://github.com/rmyndharis/OpenWA/blob/v0.43.0/src/modules/auth/bootstrap-key-file.ts)
does not read it to authenticate. Removing a file does not revoke its key.
Protect startup logs and backups too. If any copies were exposed, rotate
through the dashboard. Never give the worker an administrator key.

Prefer separate OS accounts for gateway management and the responder.
A 0600 file is readable by every process running as its owner. For
unattended use isolate the worker from the gateway database, logs,
admin credentials and unrelated files. Run the local bridge through a
trusted supervisor or a sandbox with fixed project commands. A prompt
alone cannot enforce this. If you cannot restrict access, keep the pilot
supervised. The underlying operator key allows more than the bridge.

## Webhook destination

Use a verified T3 HTTPS webhook by default. Keep URLs, tokens, signatures
and webhook bodies out of chat, logs and command arguments. Have the owner
copy the private URL directly from the T3 task into OpenWA. Use the host's
private input for signing. If a tool returns a URL into model context and
that exposure isn't acceptable, create the receiver in the private UI
instead. Pause if private entry or signing is unavailable.

Without T3 Connect, some T3 builds expose the **same signed task** on a
local route of the form `http://127.0.0.1:<T3-port>/api/hooks/<private-route>`.
Use only a route verified privately for that task by the owner. Never
guess a token or scan ports. If unavailable, use T3 Connect or keep
delivery paused. This option requires native OpenWA and T3 on the same
trusted computer. HTTP here is unencrypted and must stay on loopback.
Docker's loopback is inside the container.

The exception below allows **every port on 127.0.0.1** for requests
covered by this gateway's host list. It can expose other local services.
Do not apply it automatically or on a shared gateway. With the owner's
explicit approval for this risk, pause the webhook and T3 receiver, stop
the original foreground process, then use this block for the dedicated
native checkout in place of its normal launch. Keep the SSRF guard on.

```sh
umask 077
cd "$HOME/.local/state/openwa-t3/gateway" &&
  env -i HOME="$HOME" PATH="$PATH" \
    BIND_HOST=127.0.0.1 PORT=12785 NODE_ENV=production \
    MCP_ENABLED=true MCP_READONLY=false MCP_MAX_RESULT_BYTES=4194304 \
    AUTO_START_SESSIONS=false SSRF_ALLOWED_HOSTS=127.0.0.1 \
    node dist/main >data/startup.log 2>&1
```

Restart only the intended saved session. Repeat doctor and both scope
checks. Verify that an unsigned request is rejected, a signed built-in
test is accepted but filtered, and the verified receiver is bound to the
right thread. Never relax signing. To undo the exception, pause both ends
and restart with the ordinary block. Repeat the checks.

## Retention

Linking can store messages from **other chats on this account**. A scoped
operator key does not constrain collection by the gateway. Leave the
optional archive off unless needed. If enabled, choose a positive
`CHAT_MEDIA_ARCHIVE_TTL_DAYS`. Zero means no expiry. This affects archived
media only. Review retention of the message database, logs, task history,
proof files, work, evidence and backups separately.

At permanent teardown pause both ends, revoke the scoped key, delete the
webhook and task, unlink on the phone and stop or uninstall the service.
After verifying no other session depends on the data, the owner can remove
the dedicated gateway's data directory or volume, private pilot state and
unneeded copies according to the agreed retention policy. Never clear
credentials, a shared volume or an active ledger to troubleshoot.
