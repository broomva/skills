# Connect a new team chat to T3 Code

Start with a text-only pilot on one computer. The gateway connects to WhatsApp.
T3 runs the project agent. The bundled Python bridge lets the project runner
read one chat and quote a message there. The bridge starts on demand. No
extra MCP package, global server registration or public gateway is needed.

## Before linking a device

[OpenWA](https://github.com/rmyndharis/OpenWA/tree/v0.43.0) uses an unofficial
WhatsApp client. An account can be restricted or banned. Use a dedicated test
number you can afford to lose. The owner pairs it personally. Get consent from
everyone in the test group before connecting. The gateway stores account data
and messages outside the chosen group too. The operator key limits the agent,
not the linked device. Protect the entire gateway data directory.
Use a trusted machine, a fresh project thread with shareable context, and a
single group. Keep QR codes, login keys, webhook URLs, plans and chat data out
of agent prompts, screenshots, tickets and Git.

## 1. Install and rehearse without a phone

Use macOS or Linux. On Windows use WSL2.
Keep T3's command runner, Python and the files in the same environment. Use
the Linux home directory inside WSL. Native Windows ACLs aren't supported by
this setup. Install [Python 3.10+](https://www.python.org/downloads/),
[Node.js LTS](https://nodejs.org/) and [Git](https://git-scm.com/downloads).
Install [T3 Code](https://t3.codes/) and sign in to a supported agent provider.
Confirm you can run a normal agent turn in a new T3 project.
Model calls may incur costs. The offline exercise needs only Python once installed.

From the project directory, for Codex, run the following in a terminal.
If the skill is already installed, start in the directory containing its
SKILL.md and skip the first two lines. With another provider, choose its
agent in the skills installer and use the installation path it reports.

```sh
npx skills add broomva/skills --skill openwa-t3 -a codex
cd .agents/skills/openwa-t3
python3 --version
python3 -B -m unittest discover -s tests -p test_bootstrap.py -v
```

Expect OK from the Python tests. This exercises a simulated conversation,
including a quoted reply and a duplicate, without using any account.
Keep this terminal in the skill directory for the following commands.

## 2. Start one local gateway

Choose **Node.js** or **Docker Compose**. The bundled bridge expects
OpenWA 0.43.0 on `127.0.0.1:12785` for either route. If a gateway already
exists or that port is occupied, identify its owner before proceeding.
Never expose it to the LAN or internet. Never enter a key into an unknown
service. Keep the gateway's first boot output private. It can contain the
administrator key.

### A. Node.js without Docker

Open a second terminal on the same machine. Use Node.js 24 LTS with npm
(OpenWA requires Node 22.19 or newer). On glibc Linux use glibc 2.34+
for the SQLite prebuild. This [source install](https://github.com/rmyndharis/OpenWA/tree/v0.43.0#option-b-local-development)
builds the dashboard and API together so the browser and bridge share one
port. Keep the checkout in a private, unsynced directory outside your
project. The following commands assume a new installation.

```sh
umask 077
GATEWAY="$HOME/.local/state/openwa-t3/gateway"
git clone --depth 1 --branch v0.43.0 https://github.com/rmyndharis/OpenWA.git "$GATEWAY" &&
  cd "$GATEWAY" &&
  test "$(git rev-parse HEAD)" = 07bb1d3ff128b58a0329aa6c81de58e1db34c4e4 &&
  npm ci &&
  npm run build:all
```

Stop if any step fails. With the build complete, run this launch block
in the second terminal. Leave it open. The process runs in the foreground
with output redirected to a private log. Use this same block for restarts.

```sh
umask 077
cd "$HOME/.local/state/openwa-t3/gateway" &&
  mkdir -p data &&
  env -i HOME="$HOME" PATH="$PATH" \
    BIND_HOST=127.0.0.1 PORT=12785 NODE_ENV=production \
    MCP_ENABLED=true MCP_READONLY=false MCP_MAX_RESULT_BYTES=4194304 \
    AUTO_START_SESSIONS=false node dist/main >data/startup.log 2>&1
```

Return to the skill terminal and skip to the gateway check below. If startup
fails, inspect the log privately. Keep the checkout and its `data` directory
between runs. The gateway stores its database and linked sessions there.

### B. Docker Compose

Install [Docker Desktop](https://www.docker.com/products/docker-desktop/)
or Docker Engine with Compose v2. On WSL2 enable Docker Desktop integration
if using Desktop. Start Docker, verify the context is local and check that
the project name `openwa-t3` is unused before starting the service.

```sh
docker compose version
docker context show
docker compose ls -a
```

From the skill directory, start the pinned image with its persistent volume.
Avoid project, port or host overrides. Anyone with Docker access can read
the volume.

```sh
docker compose -f compose.yaml up -d --wait --wait-timeout 120
docker compose -f compose.yaml ps
```

### Check either gateway

From the skill directory, run the check once the server starts.

```sh
python3 -I scripts/setup.py doctor
```

Expect a ready gateway and refusal of anonymous MCP access. If the check
fails, confirm the chosen service started and the port belongs to it.
Do not share the startup log or container logs.

## 3. Pair and grant access in the dashboard

The owner performs these steps in private. An agent must stop here while the
owner handles login. Never ask the owner to paste a credential into chat.

1. Open [the local dashboard](http://127.0.0.1:12785). To sign in, the owner
   reads the initial administrator key **only in a private local terminal**
   using the command for the selected gateway.

   - Node.js — `cat "$HOME/.local/state/openwa-t3/gateway/data/.api-key"`
   - Compose — `docker compose -f compose.yaml exec -T gateway cat /app/data/.api-key`

   The command displays a secret without a trailing newline. Keep it out of
   shared terminals, history captures and recordings. Use it only for the
   dashboard. Clear the display and clipboard after use.
2. Under Sessions create a session, start it and show its QR code. On the
   dedicated phone choose Linked devices, then Link a device and scan it.
   Wait for connection. Open session details for the **full** session ID.
   The card may abbreviate it. Keep this ID privately.
3. Have a consenting participant send a neutral greeting in the test group.
   In Chats, select the session, open the conversation and use Copy chat ID.
   Verify the group and its members. A group ID ends in `@g.us`.
4. Under API Keys, create an **operator** key for exactly that session and
   chat. Empty selections grant broader access. Check both selections before
   saving. Leave the IP list empty for MCP. Where supported, deny capabilities
   other than reading and sending messages. Keep the new key private and
   check both scopes in the dashboard. The bridge checks the chat restriction
   and destination, but cannot prove the key has no additional grants.
   The underlying key can do more than the two operations the bridge exposes.

## 4. Run the owner wizard

Run this yourself from the skill directory. Use a new directory outside source
control, cloud sync and shared folders. Keep the installed skill at this path.

```sh
STATE="$HOME/.local/state/openwa-t3/pilot"
python3 -I scripts/setup.py init "$STATE"
```

Enter the two IDs, a distinctive keyword such as MesaViva, and the **operator**
key at the hidden prompt. A keyword anywhere can forward a message to T3.
Only a keyword at the beginning followed by a boundary can request a reply.
Avoid common substrings and slash commands.

The wizard checks the MCP tools and reads the selected chat. Ask the other
participant to type the random verification phrase exactly as printed.
Wait for it to arrive before pressing Enter. If verification fails, check
the clock, chat, session, key scopes and message direction. Repeat init only
if no deployment was written. It never sends a message.

If a first install stops during a write, keep delivery disabled. Check the
filenames without displaying their contents. If any file is missing or
unreadable and no task or ledger has ever been active, revoke that operator
key, keep the incomplete directory private, correct the permission or disk
issue and start with a new key and a different directory. If a ledger or task
exists, preserve it and reconcile its queue before any migration.

On success the private directory holds bridge.json (contains the key),
config.json (absolute runner arguments) and plan.json (disabled routing plan).
The activation cutoff excludes the setup exchange. Leave the group quiet
until the pilot starts. Never point a new ledger at old history.

```sh
CONFIG="$STATE/config.json"
python3 -I scripts/setup.py check "$STATE"
python3 -I scripts/project.py check "$CONFIG"
```

Expect a successful read with `scopeObserved` true. A successful read does
not verify reply permission or delivery. Keep the key file owner-only
(0600) and directory private (0700). The state contains plaintext credentials.
Use an isolated OS account if the agent can run arbitrary local commands.
Do not enable media or owner messages on this initial installation.

## 5. Connect the T3 thread and verify delivery

Open the project in T3. If the skill isn't listed, restart the agent session
and check its installation path. Give it this request, substituting the
absolute path to the new state directory. Supply no keys or private URLs.

> Use openwa-t3 with the existing private plan in STATE_DIRECTORY. Verify
> project.py check. Prepare one disabled signed webhook task in this thread
> using section 3 of SKILL.md. Use the project runner, incoming text only.
> Disable research, calculations, project files and delegation. Answer from
> the demo brief only. Keep the sender paused until I confirm both filters,
> the signing secret and the exact destination. Do not print the plan or keys.

Use [section 3 of the skill](../SKILL.md#3-connect-the-two-ends) for the
scheduled prompt, filters and signing settings. The task needs a reachable
HTTPS webhook from T3 and a private signing secret shared with the sender.
If T3 cannot offer a webhook or private secret entry, pause here. In the
OpenWA dashboard, configure Webhooks for the same session with the T3 URL,
secret, events and **all** conditions from the plan. If the UI cannot express
them, stop before activation. No inbound internet access to OpenWA is needed.
A Docker container's localhost is not the host computer. Keep SSRF protection
on. Never enable a catch-all webhook to troubleshoot. Verify the task is
bound to the intended thread, signature required, and replies authorized
before enabling the receiver and then the sender.

In the thread, set a fictional brief. Ana rehearses the demo and Luis checks
the slides. Ask a participant to send “MesaViva, who is rehearsing the demo?”
Check one signed wake and one quoted answer naming Ana on the receiving
phone. Swap the assignments **only in T3**. Ask again in a new message and
expect Luis. A casual mention, media and a duplicated event must not produce
a reply. Follow [the verification checklist](../SKILL.md#4-prove-the-reply-path).
Never resend an uncertain reply.

## Restart or stop

Pause the sender first and disable the T3 task. For Node.js press Ctrl+C in
the gateway terminal. For Compose run `docker compose -f compose.yaml stop`.
Keep the gateway data and project ledger. To resume, use the matching
launch command from step 2, manually start the saved
session if needed, repeat both checks and reconcile outstanding requests
before enabling delivery. Never rerun init on the same chat to fix a timeout.
For permanent teardown revoke the operator key and webhook, unlink the
device on the phone, remove the task and stop the gateway. Retain or dispose
of the private data and any Docker volume according to the owner's instructions.
