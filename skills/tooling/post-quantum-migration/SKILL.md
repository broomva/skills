---
name: post-quantum-migration
tier: D
category: tooling
description: >-
  Migrate a codebase toward post-quantum cryptography and show the evidence.
  Inventories where a repository names RSA, elliptic curves, Diffie-Hellman,
  old TLS versions and classical token algorithms; plans the move one lane at a
  time; makes the change on a branch; then gathers the evidence that it
  worked: the project's own tests on the migrated commit, a handshake with the
  deployed endpoint, and a report of what the names in the repository did
  between the two commits. Ships three scripts that report and do not certify:
  crypto_inventory.py (what a tree names), inventory_delta.py (what changed
  between two commits, and what needs a reader) and tls_probe.py (does a live
  endpoint negotiate a post-quantum key exchange). USE WHEN asked to make a
  project quantum-safe or post-quantum ready, to find where a codebase uses
  RSA, ECDSA, ECDH or X25519, to move TLS or SSH to hybrid key exchange, to
  act on a post-quantum deadline or advisory, or to check that an earlier
  migration still holds. NOT FOR a general security review, for dependency
  upgrades unrelated to cryptography, for designing new cryptography, or for
  rotating production keys and certificates, which stays with the system's
  owner.
license: MIT
metadata:
  author: "Broomva <carlosdavidescobar@gmail.com>"
  homepage: "https://github.com/broomva/skills/tree/main/skills/tooling/post-quantum-migration"
  repository: "https://github.com/broomva/skills"
---

# post-quantum-migration — move a codebase to post-quantum cryptography, and show the evidence

## The one rule

A migration step is done when the pull request shows all of the evidence in
step 5 for the same commit, and a reviewer has read it. No script in this
skill says "done". Each one reports what it observed:

- names in text (`crypto_inventory.py`, `inventory_delta.py`) are leads. They
  show where to look and what changed. They cannot show what a name does.
- a handshake (`tls_probe.py`) is an observation of what an endpoint
  negotiated with this client, at that moment.
- the project's own tests, run on the commit, show the old behaviour survived.

A report that says CLEAN means the tool saw nothing worse. It does not mean
the migration is complete or correct.

## The scripts

All three are plain Python 3 with no dependencies. `inventory_delta.py` works
only inside a `git` repository; for a tree that is not one, `git init` it and
commit the state before and the state after. `tls_probe.py` needs an
`openssl` that can offer a post-quantum TLS group, which means OpenSSL 3.5 or
newer; it checks, and gives no answer when the local one cannot. If the first
`openssl` on the path is older, pass `--openssl /path/to/a/newer/one`.

| Script | What it reports | Exit codes |
|---|---|---|
| `scripts/crypto_inventory.py scan <root>` | Every place a tree names an algorithm, curve, protocol version or typed private key, as JSON | 0 scanned · 3 scanned no file |
| `scripts/crypto_inventory.py rules` | The rule table: each rule's family, category and status | 0 |
| `scripts/inventory_delta.py --base-ref <ref>` | What the names did between two commits, sorted into `worse`, `review` and `info` | 0 CLEAN · 1 WORSE · 3 REVIEW |
| `scripts/tls_probe.py probe <target>` | Protocol, key-exchange group and certificate key types of a live handshake. The target is `HOST`, `HOST:PORT`, `[IPV6]:PORT` or an `https://` URL | 0 post-quantum or hybrid on TLS 1.3 · 1 not · 2 could not determine |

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
are stored in the inventory, and a pattern that matched nothing is reported.
Pass the same patterns to `inventory_delta.py` at step 5.

The rule table is a finite list; `crypto_inventory.py rules` prints it. A
spelling it lacks is invisible, here and in the report at step 5. So while
reading the findings, also search for how this project's own libraries name
their algorithms. If the scanner misses one, list those uses by hand in the
plan and check them by hand at step 5.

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
  shown to work.
- Commit. The evidence in step 5 is about commits, not the working tree.

### 5. Gather the evidence

Four things, all for the same commit. Put each in the pull request.

**a. The project's tests.** Push the commit and let the project's CI run its
tests. If the project has no CI, run its test command in a fresh clone of the
commit (`git clone` it to a temporary directory and check the commit out), not
in your working tree: an uncommitted edit, an ignored file or a variable in
your shell can make a test pass there that fails for everyone else. Record
which commit the run was on.

**b. The report on the names.**

```bash
python3 scripts/inventory_delta.py --base-ref <commit you started from> --out delta.json
```

It reads every tracked file of both commits from git's object store. That
covers the whole repository whichever directory it is started in and ignores
untracked and uncommitted files. The comparison starts from the merge base of
the two refs, so a base branch that has moved on does not earn the branch
credit for changes it never made. A file git recognises as renamed is compared
with itself.

Read the result and then read the report:

| Result | What the tool saw | What you do |
|---|---|---|
| WORSE | a classical name added, or a hybrid or post-quantum name gone from a file that is still there and still read | Fix it, or explain in the pull request why the row is not what it looks like |
| REVIEW | nothing worse, and rows under `review` | Settle every row, in writing, in the pull request |
| CLEAN | nothing worse and nothing under `review` | Nothing more for this report. It is still only about names |

The `review` rows, and the question each one asks:

| Row | The question |
|---|---|
| `classical_on_changed_lines` | A classical name sits on a line this change added or edited. A fallback kept on purpose, or a new use? The count per file cannot tell: one use replacing another leaves it unchanged. |
| `removed_with_file` | A name, classical or post-quantum, left together with its file. Deleted on purpose, or moved to where the scan does not read and still used from there? |
| `changed_but_not_read` | This change added or changed a file the scan does not read: under `vendor`, a lockfile, a binary, a file over the size limit, a link, a submodule. A change of file mode alone counts. What is in it, and is anything loaded from it? The tool does not guess where content went; it lists everything written out of its sight. A path you excluded with `--exclude` is not listed, whatever kind of file it is. |
| `not_comparable` | A file was read in one commit and not in the other (it grew past the size limit, turned binary), or could not be read at all. Its names are left out of the comparison in both directions. Read the file yourself. |
| `switch_offs_removed` | A refusal of a classical name is gone. Did something at least as strict replace it? |
| `switch_offs_added` | A new refusal of a classical name. Is it really one? The scanner recognises the form, not the meaning. |
| `unreadable_directories`, `inventory_read_no_file` | The scan could not open something, or read nothing at all. |

The most common first step keeps the classical group as a fallback on the line
that gains the hybrid one. The result is then REVIEW with that line listed.
Confirm the fallback is the owner's decision and say so in the pull request.

`info` lists what moved the right way by name: classical names gone from files
that are still read, and hybrid or post-quantum names added. Check that each
`protections_added` row is code or configuration in use and not a note: the
tool reports text.

A file that arrives where the scan reads is reported as it now reads, whether
it was written here or moved in from `vendor`: its classical names count as
added. Say so in the pull request if that is what happened.

In a partial clone the tool does not fetch what is missing (git 2.45 or
newer); a file whose content is not present locally is listed under
`not_comparable`. Without the contents git can recognise only exact renames,
and the report carries a warning that says so.

**c. The handshake.** For anything that listens:

```bash
python3 scripts/tls_probe.py probe host.example:443
```

Deploy the commit first. The probe shows what the endpoint you name
negotiates; nothing ties that endpoint to a commit except you. Its output
names the openssl program it used and not the path it was started from, so it
can go into a pull request as it is.

For SSH, check the negotiated key exchange yourself, and check that the
connection went through. The line naming the algorithm is printed before the
key exchange finishes, so on its own it proves nothing:

```bash
ssh -v <host> exit 2> ssh.log; echo "ssh exit status: $?"
grep 'kex: algorithm' ssh.log
```

Record both: the exit status, which must be 0, and the line. If
the change has no endpoint (a library, a signing step), say so, and say what
shows instead that the new algorithm is used: a test that exercises it.

**d. The dogfood controls.** Step 6.

### 6. Dogfood

Green checks say the checks ran. Dogfooding is using the changed path the way
a real peer will. Do each of these that applies and record what happened:

- **Positive control.** Probe the deployed migrated commit: exit 0.
- **Negative control.** Probe a deployment of the base commit: exit 1. A probe
  that has never been seen to fail has not been shown to work.
- **Interoperability.** Connect with a real client the project's users run, and
  with one that lacks post-quantum support. Whether the second connects or is
  refused must match the fallback decision the owner made.
- **Rollback.** Revert the change and confirm the service still works and the
  probe reports classical again. `inventory_delta.py --base-ref <the migrated
  commit>` on the revert shows what was lost: WORSE, with the protection under
  `protections_removed`, when the migration edited a file that is still
  there; REVIEW, with it under `removed_with_file`, when the migration had
  added the file and the revert deleted it. Against the original base it sees
  no difference, because the revert is the original.

### 7. Deliver

Open the pull request with the test run, `delta.json` and what you wrote about
each of its `worse` and `review` rows, the probe output, the dogfood record,
the list of blocked items, and the open owner decisions. Then follow the
project's review and merge rules. The reviewer decides whether the step is
done; the scripts do not.

## Owner decisions

Stop and ask before any of these. Prepare the change; do not make it.

- Rotating, reissuing or revoking a production key or certificate.
- Changing deployed infrastructure, DNS, a load balancer or a CDN setting.
- Dropping the classical fallback, which can lock out existing clients.
- Accepting a blocked lane as out of scope.
- Anything the project is contractually or legally bound to keep.

## What the scripts cannot see

- What a name does. A setting loaded from a file the scan does not read, an
  `include`, an algorithm chosen at run time from a variable, an environment
  value or a negotiation: none of it is visible in a comparison of names.
- What a dependency does internally. The scan reads your tree, and it never
  reads lockfiles or directories named `vendor`, `node_modules`, `build`,
  `dist`, `target`, or the other dependency, build-output and cache
  directories in `SKIP_DIRS` at the top of `scripts/crypto_inventory.py`.
- A file it skipped: a binary, anything over 1 MB (`--max-bytes`), a symbolic
  link, a submodule or other nested repository, a pipe or device. The
  inventory counts the skipped ones by reason (`files_skipped`) and lists
  each file it looked at with what became of it (`files`). Read those before
  trusting an empty result. In `scan`, a skipped directory counts once and the
  files under it are not listed; `inventory_delta.py` lists every tracked
  file. A file over the size limit is not opened, so the tool cannot tell
  whether it is text.
- Text in an encoding it does not recognise. UTF-8, and UTF-16 or UTF-32 with
  a byte-order mark, are read. Anything else with a NUL byte in its first
  8192 bytes is treated as binary. For UTF-16 and UTF-32 files git gives no
  line diff, so every classical name in a changed one is listed under
  `classical_on_changed_lines`.
- Random data. A base64 blob can spell `RSA` by chance and be reported as a
  use. That errs toward a false alarm; exclude the data file if it happens.
- Configuration that lives outside the repository: a cloud console, a secret
  store, a device.
- Whether a name in a comment or a string is used. It reports text.
- A family named only by two letters. `EC` and `DH` are read in
  `getInstance("EC")`, `-algorithm EC`, `KEYTYPE_EC` and a JWK `kty`, and
  nowhere else.
- A private key whose header does not name its type (`BEGIN PRIVATE KEY`,
  `BEGIN ENCRYPTED PRIVATE KEY`, `BEGIN OPENSSH PRIVATE KEY`), or a
  certificate's algorithm.
- A switch-off it does not recognise. It knows these forms: a `no`, `disable`
  or `without` prefix; `!` before an item of a cipher string, where it follows
  a `:` or a quote (`!rsaEnabled` in code is a use); a lone `-` before a
  protocol version, a group or curve name, or any hybrid or post-quantum
  name; the value of `disabledAlgorithms`, up to a quote, a `;`, a closing
  bracket or the next option; an OpenSSH algorithm list that starts with `-`.
  Each covers the one item or list it is attached to, on one line. Any other
  way of refusing a name, and a deny list continued on a later line, is
  reported as a use.
- What a git filter writes on checkout. The scanner reads files as git stores
  them. Where a filter (Git LFS, a smudge filter) rewrites content on
  checkout, a build sees the rewritten file and the scanner the stored one.
- What the probe did not ask. `tls_probe.py` reports the key exchange. It notes
  a classical certificate chain but does not fail on one, and it does not
  authenticate the peer: when openssl did not verify the certificate the
  result carries the note `certificate-not-verified`. A certificate it could
  not decode keeps its place in `chain` with nothing known about it, and the
  result carries the note `certificate-not-read`.
- A connection the server refuses late. Once the handshake is done the probe
  waits one more second (half of `--timeout`, if that is shorter) for the
  server to refuse the connection, which is
  what one that requires a client certificate does; it then gives no answer
  (exit 2). A refusal that arrives later than that is not seen, and the probe
  reports the group that was negotiated. `--timeout` bounds each step of a
  probe, not the whole run.

Prose is reported as `docs` and does not count in a comparison, in either
direction: files ending `.md`, `.mdx`, `.markdown`, `.rst`, `.adoc`,
`.asciidoc`, `.tex` or `.org`, and files named like `README`, `CHANGELOG`,
`NOTES`, `TODO` or `LICENSE`, with no extension or as `.txt` (`PROSE_NAMES` in
the script has the list). Every other text file is source, `requirements.txt`
and `CMakeLists.txt` included. A name in a code comment is still source.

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
| "The report says CLEAN, ship it." | CLEAN means the tool saw no name get worse. It ran no test and contacted no server. |
| "The tests pass, ship it." | Tests show the old behaviour survived. The probe and the dogfood steps show the new one exists. |
| "The tests pass on my machine." | In which tree, with which variables set? A run counts when it is on the commit: CI, or a fresh clone. |
| "The probe passes on my machine." | Against which commit, deployed where? Probe the deployment of the migrated commit, and probe the base once to see it fail. |
| "REVIEW is just noise." | Each row is a question the tool could not answer. Answer it in the pull request, or the reviewer has to. |
| "I'll remove the old algorithm now and add the new one next." | Replace, show it works, then remove. |
| "I know which algorithm to use." | Check the installed library and the project's profile first. Memory is the least current source here. |

## References

- NIST, *Transition to Post-Quantum Cryptography Standards* (IR 8547):
  https://nvlpubs.nist.gov/nistpubs/ir/2026/NIST.IR.8547.pdf
- NIST FIPS 203 (ML-KEM): https://nvlpubs.nist.gov/nistpubs/FIPS/NIST.FIPS.203.pdf
- NIST FIPS 204 (ML-DSA): https://nvlpubs.nist.gov/nistpubs/FIPS/NIST.FIPS.204.pdf
- OpenSSH, post-quantum cryptography: https://www.openssh.org/pq.html
- IETF RFC 9958, post-quantum cryptography for engineers:
  https://datatracker.ietf.org/doc/rfc9958/
