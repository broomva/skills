# Who gets an answer?

Use the project runner and one persistent thread per chat. Choose before
activation. A direct conversation needs the other person's consent just
as a group needs its members' consent. Only use a thread safe for that audience.

| Mode | What can reach T3 | What pending offers |
| --- | --- | --- |
| `keyword` (default) | Text containing the keyword | Only a leading keyword followed by punctuation, whitespace or the end |
| `mention` | Text containing the keyword | Any case-insensitive substring match, including mid-sentence |
| `mention` with `mentionId` | Every text in scope | Keyword anywhere or a visible @number matching that linked ID |
| `all` | Every text in scope | Agent decides, no keyword needed |

OpenWA 0.43 text filters have no prefix operator. A keyword in the middle
can cost a wake even in strict mode. Use mention mode for questions like
“Could you check, MesaViva?” OpenWA does not reliably preserve structured
mentions in stored rows. The optional ID matches a visible numeric token
only. A token never proves identity. Without the visible token, use the
keyword. Confirm the wider exposure before activating.

For a job marked `decide`, answer a direct question or an invitation to
contribute when the answer helps. Otherwise record `silent`. If the
participant clearly wants help invoking the agent, give one short hint in
their language, e.g. “Puedes empezar tu pregunta con MesaViva”. Never send
a hint for a casual mention in default mode.

Both broader modes coalesce wakes by chat for 30 seconds. Keep the message
ID replay key as well. Read both back in T3 and keep the sender paused if
the client cannot apply them. Always drain pending independently of event
payload. In all mode inspect up to eight earlier text excerpts per job.
Combine related questions into one answer to the best message and mark the
others silent. The runner allows one final text of up to 2,200 characters,
at most one attempt per 30 seconds and 20 per rolling 24 hours per chat.
It counts uncertain attempts. No progress or outbound files in this mode.
A rate-limited request closes silently. Cost and exposure still grow with
traffic. Use this only in a dedicated, consenting chat.

The scheduled worker may run only `pending`, `silent`, `reply` and, if
approved, `context` against its fixed config. For silence, supply only
`message_id` and `version` from an open job as JSON on standard input.
The private ledger records scans, promotions, skips, attempts and sends.
The owner can view the last 100 records with
`"$PYTHON" -I scripts/project.py audit "$CONFIG"`. Each row contains
Unix time, action and a short version digest. T3 delivery history is the
source for actual wakes. Keep an owner-only record of changes to settings.

## Recover a missed mention

In strict mode, the owner can run the following in a **private terminal**
within 15 minutes. Never grant this command to a scheduled worker.

```sh
"$PYTHON" -I scripts/project.py promote "$CONFIG"
```

Select a recent incoming mention by number. This records approval for the
exact revision only. It sends nothing. Ask T3 to run pending immediately
and answer the selected question normally. The runner checks the chat,
cutoff, message version and revocation again. Edits, stale approvals and
withdrawals cannot use that authorization. Never delete the ledger to
force a resend. If the window has passed ask for a fresh question.

## Change mode or include the linked phone

1. Pause the sender and disable the T3 task. Reconcile outstanding jobs,
   including uncertain sends. Back up the private state and preserve
   `project.sqlite`. Get fresh consent for new access.
2. Edit the private config. Set `owner` to true to also accept outgoing
   texts. Keep `ownerUpdates` false unless changes to the thread brief
   from the linked phone are explicitly authorized. Anyone controlling
   that account could then change the brief. Only a job with
   `mayUpdateBrief` true can request a change. This is a task policy,
   not a hardware identity check. Keep permissions and tools fixed.
3. **Advance `since` to one second after the switch** before activating
   owner mode or widening access. Obtain the value with
   `"$PYTHON" -I -c 'import time; print(int(time.time()) + 1)'`.
   Do not copy old history into a new ledger. Remove `history_since`
   unless older evidence remains authorized. Archive the old plan privately.
4. Run `"$PYTHON" -I scripts/project.py plan "$CONFIG"` to write a new
   disabled plan next to the config. Update the existing task, prompt and
   sender in place. Repeat both reads and the signed tests. Check that a
   pre-switch owner question gets no reply, a fresh one gets one and a
   reply beginning with ↩ cannot trigger itself. Enable the receiver first.
