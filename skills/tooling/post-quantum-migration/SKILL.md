---
name: post-quantum-migration
tier: D
category: tooling
description: >-
  Migrate a codebase toward post-quantum cryptography and prove the result.
  Inventories where a repository names RSA, elliptic curves, Diffie-Hellman,
  old TLS versions and classical token algorithms; plans the move one lane at a
  time; makes the change on a branch; then verifies it with a receipt that
  re-reads both commits, runs the project's own tests and handshakes with the
  deployed endpoint. Ships three scripts: crypto_inventory.py (scan and diff),
  tls_probe.py (does a live endpoint negotiate a post-quantum key exchange) and
  migration_verify.py (PASS, FAIL or UNVERIFIED; never a pass when something
  was not checked). USE WHEN asked to make a project quantum-safe or
  post-quantum ready, to find where a codebase uses RSA, ECDSA, ECDH or X25519,
  to move TLS or SSH to hybrid key exchange, to act on a post-quantum deadline
  or advisory, or to check that an earlier migration still holds. NOT FOR a
  general security review, for dependency upgrades unrelated to cryptography,
  for designing new cryptography, or for rotating production keys and
  certificates, which stays with the system's owner.
license: MIT
metadata:
  author: "Broomva <carlosdavidescobar@gmail.com>"
  homepage: "https://github.com/broomva/skills/tree/main/skills/tooling/post-quantum-migration"
  repository: "https://github.com/broomva/skills"
---

# post-quantum-migration — move a codebase to post-quantum cryptography, and prove it moved

## The one rule

A migration step is done when `migration_verify.py` prints **PASS** for the
migrated commit. FAIL means something observed is wrong. UNVERIFIED means
nothing was wrong but something was not checked. Neither is done.

A PASS says what it rests on. `names, tests and a live handshake` means an
endpoint was seen negotiating a post-quantum key exchange. `names and tests
only` means the text of the repository moved and the project's tests pass,
and nothing was seen on the wire.

## The scripts

All three are plain Python 3 with no dependencies. `migration_verify.py` works
only inside a `git` repository; for a tree that is not one, `git init` it and
commit the state before and the state after. `tls_probe.py` needs an `openssl` that can offer a post-quantum TLS
group, which means OpenSSL 3.5 or newer; it checks, and gives no verdict when
the local one cannot. If the first `openssl` on the path is older, pass
`--openssl /path/to/a/newer/one` to either script.

| Script | What it does | Exit codes |
|---|---|---|
| `scripts/crypto_inventory.py scan <root>` | Lists every place the tree names an algorithm, curve, protocol version or typed private key, as JSON | 0 scanned · 3 scanned no file |
| `scripts/crypto_inventory.py diff <before> <after>` | Compares two inventories: introduced, resolved, protections added and removed | 0 nothing got worse · 1 a finding introduced, or a protection or a switch-off removed · 3 nothing got worse, but a file was read on one side only, was unreadable or was too large |
| `scripts/crypto_inventory.py rules` | Prints the rule table: each rule's family, category and status | 0 |
| `scripts/tls_probe.py probe <target>` | Handshakes with a live endpoint and reports protocol, key-exchange group and certificate key types. The target is `HOST`, `HOST:PORT`, `[IPV6]:PORT` or an `https://` URL | 0 post-quantum or hybrid on TLS 1.3 · 1 not · 2 could not determine |
| `scripts/tls_probe.py parse <file>` | Gives saved `openssl s_client ... 2>&1` output the same judgement as a live probe | as `probe` |
| `scripts/migration_verify.py --base-ref <ref> --test-cmd "<cmd>" --probe <target>` | Takes both inventories from git commits, runs the tests in a clean checkout of the migrated commit, probes, writes the receipt | 0 PASS · 1 FAIL · 3 UNVERIFIED |

In all three, exit 2 means bad arguments or a failure of the tool itself. It is
never an answer: treat it as "not run".

Every finding has a `status`. `quantum-vulnerable`, `legacy-protocol` and
`pre-pq-protocol` (TLS 1.2) are what still has to move. `hybrid` and
`post-quantum` are protections already in place. `switched-off` is a name the
text refuses (`OP_NO_TLSv1`, `!kRSA`, `disable_mlkem`): it is recorded, with
the status it would otherwise have under `of`, and counts as neither.

## The flow

### 1. Ground rules, before touching anything

- Read the project's own primer and follow its branching, review and merge
  rules. This skill adds a procedure; it does not replace the project's.
- Work on a branch. Record the commit you start from; it is the `--base-ref`.
- Find out which rules the project is under. A system bound to a specific
  profile (for example CNSA 2.0 for US national-security systems) has its
  algorithms and parameter sets chosen for it, and they may exclude options
  that are fine elsewhere.
- Decide with the owner anything in **Owner decisions** below before it comes up.

### 2. Inventory

```bash
python3 scripts/crypto_inventory.py scan . --out /tmp/before.json
```

Read the summary line it prints, including what it skipped. Then open the
findings and **read the code at each one**. A finding is a lead produced by
pattern matching, not a fact. For each confirmed finding write down three
things the scanner cannot know: what the cryptography protects, how long that
must stay secret or trusted, and who owns the key or the peer on the other side.

Test fixtures produce noise. Exclude them deliberately with `--exclude`, which
takes a file, a directory (`--exclude tests/fixtures`) or a glob. The patterns
are stored in the inventory, two inventories taken with different excludes
cannot be compared, and a pattern that matched nothing is reported.

The rule table is a finite list; `crypto_inventory.py rules` prints it. A
spelling it lacks is invisible, and adding that spelling later will not fail a
receipt. So while reading the findings, also search for how this project's own
libraries name their algorithms. If the scanner misses one, list those uses by
hand in the plan and check them by hand at step 5.

### 3. Plan, one lane at a time

Sort the confirmed findings into lanes and order them by exposure:

1. **Key exchange in transit** (TLS, SSH, VPN). Traffic recorded today can be
   decrypted later, so this lane comes first.
2. **Stored data and backups** whose keys are wrapped or exchanged with a
   classical public-key algorithm. Data protected only by a strong symmetric
   key is not in scope.
3. **Signatures on long-lived things**: releases, firmware, documents.
4. **Authentication**: certificates, tokens, device identity.
5. **Protocol floor**: anything still allowing TLS 1.2 or older.

For each lane, choose the target from three checks, in this order:

- what the project's runtime and libraries support **at the versions actually
  installed** (read their documentation or run them; do not answer from memory);
- what the project's governing profile requires;
- current guidance from the standards body. This field moves; a target that
  was right when this skill was written may not be right now.

Write the plan where the project keeps plans, or in the pull request. Mark as
**blocked** every item the ecosystem cannot serve yet, with what it waits on. A
blocked item written down is a result; a silent gap is not.

### 4. Migrate

- One lane per change. Prefer a configuration change to a code change, and a
  library upgrade to new code.
- Never implement an algorithm. Use a maintained library and its defaults.
- Put the algorithm choice in configuration so the next change is cheap.
- Do not remove a classical mechanism until its replacement is in place and
  verified. The verifier fails a change that removes a `hybrid` or
  `post-quantum` use.
- Do not rename or move a file that holds findings in the same change. The
  verifier reads it as one file gone and a new one added, and will not pass it.
- Commit. The receipt describes commits, not the working tree.

### 5. Verify

```bash
python3 scripts/migration_verify.py --base-ref <commit you started from> \
    --test-cmd "<the project's own test command>" \
    --probe host.example:443 \
    --out receipt.json
```

It reads every tracked file of both commits from git's object store. That
covers the whole repository whichever directory it is started in, ignores
untracked files, and leaves the caller no inventory to edit. The comparison
starts from the merge base of the two refs, so a base branch that has moved on
does not earn the branch credit for changes it never made; the receipt records
the commit actually compared from.

It runs each `--test-cmd` through the shell in a **clean checkout of the head
commit** that it creates and removes, starting in the same subdirectory you
ran it from. Nothing in your working tree reaches the tests: not an
uncommitted edit, not an ignored file, not a submodule at another revision.
The checkout gets the submodules the head commit pins. So the command has to
do its own setup, as it would in CI:

```bash
--test-cmd "npm ci && npm test"
--test-cmd 'ln -s "$MIGRATION_VERIFY_ORIGIN/node_modules" . && npm test'
```

`MIGRATION_VERIFY_ORIGIN` is the path of your checkout. A command that needs
something from it (an installed dependency directory, a local settings file)
has to fetch it by name, and the receipt records the command text as given.
For the same reason, do not put a secret in a command. The receipt records the
exit code and the size of the output, not the output. `--timeout` bounds each
test command (default 1800 s) and `--probe-timeout` each probe (default 20 s).

The checkout is made without running the repository's git hooks, and git's
location variables (`GIT_DIR` and the like) are not passed on. In a
repository configured for a sparse checkout, the clean checkout is made
complete anyway; if it still does not hold every tracked file, the verdict is
UNVERIFIED.

Uncommitted changes are reported as a warning and are not part of the receipt.

**PASS** needs all of these:

- nothing introduced, and no `hybrid` or `post-quantum` use removed;
- progress: a finding resolved, or a protection added;
- every resolved finding sits in a file that is still read as source. Each
  resolved row in the receipt carries `now`, which says what became of its file;
- no classical name on a line the change added or edited. The receipt lists
  them under `classical_on_changed_lines`;
- no switch-off of a classical name or an old protocol removed
  (`switch_offs_removed`);
- the two inventories compare like with like: both read at least one file;
  every file read at the base is still read at the head
  (`files_no_longer_read`); no file is read at the head that was skipped at
  the base (`files_newly_read`), because its names are then newly visible, not
  newly written; no file or directory was unreadable (`files_unreadable`); and
  no text file added or changed in the range was too large to read
  (`files_too_large`; the limit is `--max-bytes`, default 1 MB);
- at least one test command, and every one exits 0 in the clean checkout. One
  that times out showed nothing, so it gives UNVERIFIED, not FAIL. If the head
  commit's submodules cannot be checked out there, that is UNVERIFIED too;
- at least one probe, and every one passes. The probe shows what the endpoint
  you name negotiates. Nothing ties that endpoint to the head commit, so
  deploy the head commit first (step 6).

Anything on that list that was not checked makes the verdict UNVERIFIED.

Four options each stand for one claim the tool cannot check. The receipt
records them under `waivers`, so state the reason in the pull request.

| Option | The claim you are making | It never waives |
|---|---|---|
| `--no-probe "<reason>"` | the change has no endpoint to handshake with (a library, a signing step, a client), and you have read every row of `protections_added` and each is code or configuration in use, which a handshake would otherwise have shown | a probe that was given and failed |
| `--allow-kept-classical` | you have read every row of `classical_on_changed_lines`, and each is a fallback kept on purpose, not a new use | a classical name in a new file, or one more use of a name in a file, which is `introduced` and fails |
| `--allow-removal` | what this change removed was removed on purpose and leaves nothing weaker: a deleted file, a use that nothing replaces, a switch-off that is gone because something at least as strict replaced it | a file git still recognises as moved or renamed to where the scan does not count it, or one the scan stopped reading |
| `--allow-no-progress` | the step is meant to change nothing the scanner can see | anything introduced or removed |

The most common first step keeps the classical group as a fallback on the line
that gains the hybrid one. The first run is then UNVERIFIED and lists that
line. Confirm the fallback is the owner's decision, say so in the pull
request, and run again with `--allow-kept-classical`.

The inventory counts each name per file. A use that replaces another use of
the same name in the same file leaves the count unchanged, which is why the
changed lines are listed and have to be claimed.

**SSH and other protocols.** The probe speaks TLS. For SSH, check the
negotiated key exchange yourself (`ssh -v <host> exit 2>&1 | grep 'kex: algorithm'`),
record the line in the pull request, and pass it as the `--no-probe` reason.

### 6. Dogfood

A green receipt says the checks ran. Dogfooding is using the changed path the
way a real peer will. Do each of these that applies and record what happened:

- **Positive control.** Probe the deployed migrated commit: exit 0.
- **Negative control.** Probe a deployment of the base commit: exit 1. A probe
  that has never been seen to fail has not been shown to work.
- **Interoperability.** Connect with a real client the project's users run, and
  with one that lacks post-quantum support. Whether the second connects or is
  refused must match the fallback decision the owner made.
- **Rollback.** Revert the change and confirm the service still works and the
  verifier now reports what was lost.

### 7. Deliver

Open the pull request with the receipt, the inventory counts before and after,
the list of blocked items, and the open owner decisions. Then follow the
project's review and merge rules.

## Owner decisions

Stop and ask before any of these. Prepare the change; do not make it.

- Rotating, reissuing or revoking a production key or certificate.
- Changing deployed infrastructure, DNS, a load balancer or a CDN setting.
- Dropping the classical fallback, which can lock out existing clients.
- Accepting a blocked lane as out of scope.
- Anything the project is contractually or legally bound to keep.

## What the scanner cannot see

- An algorithm chosen at run time, from a variable, an environment value or a
  negotiation.
- What a dependency does internally. It reads your tree, and it never reads
  lockfiles or directories named `vendor`, `node_modules`, `build`, `dist`,
  `target`, or the other dependency, build-output and cache directories in
  `SKIP_DIRS` at the top of `scripts/crypto_inventory.py`.
- A file it skipped: a binary, anything over 1 MB (`--max-bytes`), a symbolic
  link, a submodule or other nested repository, a pipe or device. The
  inventory counts the skipped ones by reason (`files_skipped`) and lists
  each file it looked at with what became of it (`files`). Read those before
  trusting an empty result. In `scan`, a skipped directory counts once and
  the files under it are not listed; the verifier's own inventories list
  every tracked file. A new binary file does not block a PASS; a file that
  was read and no longer is, and a new text file that is too large, do.
- Text in an encoding it does not recognise. UTF-8, and UTF-16 or UTF-32 with
  a byte-order mark, are read. Anything else with a NUL byte in its first
  8192 bytes is treated as binary.
- Random data. A base64 blob can spell `RSA` by chance and be reported as a
  use. That errs toward a false alarm; exclude the data file if it happens.
- Configuration that lives outside the repository: a cloud console, a secret
  store, a device.
- Whether a name in a comment or a string is used. It reports text.
- A family named only by two letters. `EC` and `DH` are read in
  `getInstance("EC")`, `-algorithm EC` and a JWK `"kty"`, and nowhere else.
- A private key whose header does not name its type (`BEGIN PRIVATE KEY`,
  `BEGIN ENCRYPTED PRIVATE KEY`, `BEGIN OPENSSH PRIVATE KEY`), or a
  certificate's algorithm.
- A switch-off it does not recognise. It knows these forms: a `no`, `disable`
  or `without` prefix; `!` before an item of a cipher string, where it follows
  a `:` or a quote (`!rsaEnabled` in code is a use); a lone `-`
  before a protocol version, a group or curve name, or any hybrid or
  post-quantum name; the value of
  `disabledAlgorithms`; an OpenSSH algorithm list that starts with `-`. Each
  covers the one item or list it is attached to, on one line. Any other way
  of refusing a name, and a deny list continued on a later line, is reported
  as a use.
- What a git filter writes on checkout. The scanner reads files as git stores
  them. Where a filter (Git LFS, a smudge filter) rewrites content on
  checkout, the tests see the rewritten file and the scanner the stored one.
- What a probe did not ask. `tls_probe.py` reports the key exchange. It notes a
  classical certificate chain but does not fail on one, and it does not
  authenticate the peer: when openssl did not verify the certificate the
  result carries the note `certificate-not-verified`.
- An endpoint that refuses the probe. If the server ends the connection with
  an error after the key exchange, which is what one that requires a client
  certificate does, the probe gives no verdict (exit 2), whatever group was
  negotiated first.

Prose is reported as `docs` and does not count in a diff, in either direction:
files ending `.md`, `.mdx`, `.markdown`, `.rst`, `.adoc`, `.asciidoc`, `.tex` or
`.org`, and files named like `README`, `CHANGELOG`, `NOTES`, `TODO` or
`LICENSE`, with no extension or as `.txt` (`PROSE_NAMES` in the script has the
list). Every other text file is source, `requirements.txt` and
`CMakeLists.txt` included. A name in a code comment is still source: the
scanner reports text, so read `protections_added` in the receipt and confirm
each row is code or configuration, not a note.

## Running the skill's own tests

```bash
python3 -m pytest tests -q -rs      # -rs shows the reason for any skip
./tests/mutation_proof.sh           # each named behaviour has a test that fails without it
```

`tests/test_integration_live_migration.py` performs real handshakes against a
local `openssl s_server`. On an openssl that cannot offer a post-quantum group
it is skipped, and the skip names the reason. Set `REQUIRE_LIVE_HANDSHAKES=1`
to make that an error instead.

## In a Broomva workspace

Run the migration under `/autonomous`, use `/dogfood` for step 6, pass
`cross-review` before merging, and wait on CI with `p9`. In any other project,
use that project's own equivalents.

## Anti-rationalization

| Excuse | Reality |
|---|---|
| "The scan is clean, so we're done." | Read `files_skipped` and the list above. A clean scan of what it could read is not a clean system. |
| "The tests pass, ship it." | Tests show the old behaviour survived. The probe and the dogfood steps show the new one exists. |
| "The probe passes on my machine." | Against which commit, deployed where? Probe the deployment of the migrated commit, and probe the base once to see it fail. |
| "UNVERIFIED is close enough." | It means a check did not run. Run it, or state in the pull request exactly what is unverified. |
| "One more option and it passes." | Each waiver is a claim that you checked something the tool could not. It is written into the receipt. Use one only when the claim is true, and say why. |
| "I'll remove the old algorithm now and add the new one next." | The verifier fails a removed protection and holds back a bare removal for this reason. Replace, verify, then remove. |
| "I know which algorithm to use." | Check the installed library and the project's profile first. Memory is the least current source here. |

## References

- NIST, *Transition to Post-Quantum Cryptography Standards* (IR 8547):
  https://nvlpubs.nist.gov/nistpubs/ir/2026/NIST.IR.8547.pdf
- NIST FIPS 203 (ML-KEM): https://nvlpubs.nist.gov/nistpubs/FIPS/NIST.FIPS.203.pdf
- NIST FIPS 204 (ML-DSA): https://nvlpubs.nist.gov/nistpubs/FIPS/NIST.FIPS.204.pdf
- OpenSSH, post-quantum cryptography: https://www.openssh.org/pq.html
- IETF RFC 9958, post-quantum cryptography for engineers:
  https://datatracker.ietf.org/doc/rfc9958/
