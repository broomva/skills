# Choose how the assistant participates

Use this after pairing in [First installation](first-install.md). Pick one
consenting group or person and a new thread with context safe for them.
Start with the defaults unless the owner explicitly approves more access.
Ask in the owner's language before preparing a file or answering prompts.

- Should the agent answer the linked phone too? **No** by default.
  If yes, separately decide whether the phone may edit the thread brief.
  Anyone with access to that phone could then change it. This permission
  never includes changing tools, credentials, policy or recipients.
- Which texts should the agent consider? **Keyword** means start with a
  distinctive name like MesaViva. A casual mention can still wake T3.
  **Mention** accepts the name elsewhere too. For direct @mentions include
  the exact linked account ID when supported. **All** lets T3 decide on
  every text, with more exposure and potential model costs. Confirm
  participant consent for the chosen scope.
- Read this chat's history since activation, including unrelated messages,
  photos, documents, stickers, voice notes, audio and video, for each
  question? **No** by default. This is what enabling inbox permits.
  Ask separately whether attachments can start a request. In all mode
  even a voice note with no caption can then wake T3. Sending approved
  files is another separate choice, also **no** by default.

## Interactive setup

From the installed skill directory select an existing Python 3.10+.
The resolver checks the current PATH, Homebrew and installed uv interpreters
without downloading anything. Stop if it cannot find a compatible Python.

```sh
PYTHON="$(sh scripts/python.sh)"
STATE="$HOME/.local/state/openwa-t3/pilot"
"$PYTHON" -I scripts/setup.py init "$STATE"
```

Enter the restricted operator key privately. Ask another participant to send
the exact verification phrase as a new text in that chat within ten minutes.
Wait for it to arrive before pressing Enter. Never paste the key into T3.

## Agent-assisted setup without a terminal prompt

An authorized local process can supply the same settings through a private
JSON file. Use a new file owned by the current user with mode 0600 in a
private 0700 directory outside Git, cloud sync and the destination directory.
Use the owner's private secret input or a trusted local credential writer.
Never pass a key as a command argument or put it in chat, history, or logs.
If no private input path exists, use the interactive wizard.

The only required JSON fields are `session` (exact ID), `chat` (exact ID
including its suffix) and `key` (operator key restricted to both). Optional
fields are `keyword` (defaults to MesaViva), `mode` (keyword, mention or all),
`mentionId` (linked ID for mention mode), and the boolean switches `owner`,
`ownerUpdates` (requires owner), `inbox`, `attachmentRequests` (requires inbox) and `outbox`. All switches default
to false. Only enable what the owner approved. The wizard creates any
enabled file directories inside the new state directory.

With PYTHON and STATE as above, set PRIVATE_INPUT to the absolute file path.
Run this command **twice**.

```sh
"$PYTHON" -I scripts/setup.py init "$STATE" --input "$PRIVATE_INPUT"
```

1. The first run checks the gateway and key, leaves a private `.proof`
   file beside the input, and prints a random verification phrase. A
   successful exit with “Waiting for proof” means setup is incomplete.
   Have a participant send exactly that text from a different account in
   the selected chat.
2. Repeat after it arrives. The wizard checks the incoming message and
   saves a disabled plan only after verification. If ten minutes have
   elapsed or any settings changed, use a new private input filename.
   Once setup succeeds, have the owner remove the temporary input and
   proof securely. Preserve the installed state, including bridge.json.

Both routes print the absolute Python path on success. Use it in the T3
task so a different PATH cannot select an older Python. Return to the
[installation checks](first-install.md#4-run-the-owner-wizard). An empty
read proves connectivity only. Keep delivery paused until both checks
confirm the intended chat. Never repeat setup on an existing deployment.
