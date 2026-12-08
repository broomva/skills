---
name: post-quantum-migration
tier: D
category: tooling
description: >-
  Migrate a codebase toward post-quantum cryptography and show the evidence.
  Inventories where a repository names RSA, elliptic curves, Diffie-Hellman,
  old TLS versions and classical token algorithms; plans the move one lane at a
  time; makes the change on a branch; then gathers the evidence that it
  worked: the project's own tests on the migrated commit, an inventory before
  and after read against the change, and a handshake with the deployed
  endpoint. Ships one script, crypto_inventory.py, which lists what a tree
  names and judges nothing; the comparison and the handshake are steps a
  reader carries out with git and openssl. USE WHEN asked to make a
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
step 5 for the same commit, and a reviewer has read it. Nothing in this skill
says "done":

- the inventory (`crypto_inventory.py`) lists names in text. They are leads:
  they show where to look. They cannot show what a name does.
- a handshake is an observation of what an endpoint negotiated with one
  client, at that moment.
- the project's own tests, run on the commit, show the old behaviour survived.

## The script

One script, plain Python 3 with no dependencies. It is in this skill's folder,
not in the project being migrated.

The commands in this file were run with git 2.50, OpenSSL 3.6 and 4.1 and
OpenSSH 10.2, on unmodified configurations. A git, ssh or openssl set up to
behave differently (hooks, proxies, jump hosts, a service that starts in
plain text) may give no answer; each check says what counts as an answer, and
anything else is not one.

In every command in this file, a name in angle brackets is yours to fill in,
and no command writes to a fixed path. `<skill>` is the folder this file is
in. `<repository>` is the path of the project's repository on this machine.
`<new file>` must not exist yet: the scanner refuses to write over anything.
Keep the quotes around what you fill in.

| Command | What it reports | Exit codes |
|---|---|---|
| `python3 scripts/crypto_inventory.py scan <repository> --commit <commit>` | Every place that commit names an algorithm, curve, protocol version or typed private key, as JSON | 0 complete · 3 incomplete |
| `python3 scripts/crypto_inventory.py scan <directory>` | The same for a directory as it is on disk, for a tree that is not in git | 0 complete · 3 incomplete |
| `python3 scripts/crypto_inventory.py rules` | The rule table: each rule's family, category and status | 0 |

Exit 3 means the inventory has a hole: no file was scanned, or a file the
scanner set out to read, or a directory, could not be read. With `--commit`
that is usually a file whose content is not in this repository, as in a
partial clone; the scanner does not fetch it, which needs git 2.45 or newer.
A file left out for a reason that was checked makes no hole: a lockfile, a
file under a skipped directory, a link or a submodule, by its name or kind; a
binary or a file over the size limit, by its own content. The inventory is
still written, and `files_skipped` says what was missed.

Exit 2 means there is no inventory: bad arguments, a commit git does not
know, a name with a `:` in it (`HEAD:dir` is a directory of a commit, `:file`
an entry of the index), a clone made without the commit's directories, a
repository git refuses to open, or a failure of the tool itself. It is never
an answer: treat it as "not run".

Every finding has a `status`, and it describes the name, not the line.
`quantum-vulnerable`, `legacy-protocol` and `pre-pq-protocol` (TLS 1.2) are
classical names; `hybrid` and `post-quantum` are the names a migration moves
to. A line that refuses an algorithm (`OP_NO_TLSv1`, `!kRSA`, a deny list)
names it, and is listed like a line that uses it. Reading the line is how you
tell them apart.

With `--commit` the scanner reads the commit's tree and file contents from
git's object store. Nothing is checked out and no file of the working tree is
read, so the inventory is of that commit and of nothing else:

- every path in the commit's tree is in `files`, with `source` or `docs` if
  it was read and the reason if it was not, and the inventory records the
  commit's full id under `commit`. That holds from any directory in which
  git finds the repository;
- an uncommitted edit, an untracked or ignored file, a sparse checkout and a
  filesystem that cannot hold two names differing only in case change
  nothing, because no file of the working tree is read. No `GIT_` variable
  of your shell reaches git, git's system and user configuration files are
  not read unless the repository's own configuration includes them, a local
  `git replace` is ignored, and the only file written is the one you name
  with `--out`. A branch name, `HEAD` or a tag is whatever commit it points at
  when you run the command; the id that was read is in the inventory;
- a file is read as git stores it. One kept in Git LFS is read as its
  pointer, and a filter that rewrites files on checkout is not applied;
- the commit, each directory of it and each file that is read are raw git
  objects, and each is checked against the id that names it, which is the
  hash of its content. An answer from git that is cut short, or is not the
  object asked for, is an error and not an inventory. A file is left out
  of the search only on something that was checked this way: its name or
  kind, or its own content. So exit 0 says every path of the commit was
  searched or was left out for a reason the inventory gives. What is taken
  from git on trust is which object a name stands for: a branch, `HEAD`, a
  tag. A full commit id is not a name: it is read as given, and must be a
  commit;
- a symbolic link and a submodule are entries of the tree: they are listed
  and not followed. Inventory a submodule in its own repository.

Without `--commit` the scanner reads a directory as it is on disk, with all
that the list above rules out. Use that form only for a tree that is not in
git, and say so in the pull request.

## The flow

### 1. Ground rules, before touching anything

- Read the project's own primer and follow its branching, review and merge
  rules. This skill adds a procedure; it does not replace the project's.
- Work on a branch. Record the commit you start from: the base commit.
- Find out which rules the project is under. A system bound to a specific
  profile (for example CNSA 2.0 for US national-security systems) has its
  algorithms and parameter sets chosen for it, and they may exclude options
  that are fine elsewhere.
- Decide with the owner anything in **Owner decisions** below before it comes up.

### 2. Inventory

```bash
python3 "<skill>/scripts/crypto_inventory.py" scan "<repository>" --commit "<base commit>" --out "<new file>"
```

Check that it ended with exit status 0: 3 means the inventory has a hole, 2
that there is none. The commit must be in the repository, so commit before
you inventory.

Read the summary line it prints, including what it skipped. Then open the findings and **read the code at each one**. A finding
is a lead produced by pattern matching, not a fact. For each confirmed finding
write down three things the scanner cannot know: what the cryptography
protects, how long that must stay secret or trusted, and who owns the key or
the peer on the other side.

Test fixtures produce noise, and the scanner has no option to leave a path
out. Read past them, and say in the plan which directories you set aside and
why. Every finding carries its path, so they are easy to tell apart.

The rule table is a finite list; `crypto_inventory.py rules` prints it. A
spelling it lacks is invisible, here and at step 5. So while reading the
findings, also search for how this project's own libraries name their
algorithms. If the scanner misses one, list those uses by hand in the plan and
check them by hand at step 5.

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
tests, and record which commit the run was on. A run on your own machine is
weaker evidence, however it is set up: an uncommitted edit, an ignored file
or a variable in your shell (a search path that points back at your working
tree, for one) can make a test pass there that fails for everyone else. If
the project has no CI, say so in the pull request, and say which commit, which
directory and which environment the tests ran in, so the reviewer can weigh
it.

**b. The inventory, before and after, read against the change.**

```bash
python3 "<skill>/scripts/crypto_inventory.py" scan "<repository>" --commit "<migrated commit>" --out "<new file>"
```

Check that it ended with exit status 0 before going on: 3 means the inventory
has a hole, 2 that there is none. Then, as a separate step:

```bash
git --no-replace-objects diff --ignore-submodules=none "<base commit>" "<migrated commit>"
```

`--no-replace-objects` keeps the diff on the same commits the inventories
were taken of, whatever replacements the repository holds locally.
`--ignore-submodules=none` shows a submodule that moved to another commit,
which a setting in `.gitmodules` can hide; the scanner lists a submodule and
does not read it, so the diff is where such a change shows.

No tool compares the two
inventories for you, because a comparison of names cannot tell a fallback from
a new use, or a deleted file from a moved one. Read the diff with the two
inventories beside it and answer each of these in the pull request:

| Question | Where to look |
|---|---|
| Does every classical name the plan said would go still appear? Where? | The findings for each file the plan named, in both inventories |
| Is a classical name on a line the change added or edited? A fallback kept on purpose, or a new use? | `git diff`. The counts in `summary` cannot tell: one use replacing another leaves them unchanged |
| Is each hybrid or post-quantum name in the second inventory code or configuration in use, and not a note or a comment? | The line each new finding points to |
| Did a name disappear because its file was deleted, moved or renamed? Is it still used from where it went? | `git --no-replace-objects diff --ignore-submodules=none --stat -M "<base commit>" "<migrated commit>"`, and `files` in both inventories |
| Did the change touch a file the scanner did not read? What is in it? | `git --no-replace-objects diff --ignore-submodules=none --name-only "<base commit>" "<migrated commit>"`, against `files` in the second inventory, which lists every path of the commit and gives the reason for each one not read |
| Did anything stop being read between the two inventories, or start? | `files_skipped` and `files` in both |

The most common first step keeps the classical group as a fallback on the line
that gains the hybrid one. Say in the pull request that the fallback is the
owner's decision.

**c. The handshake.** For anything that listens on TLS, deploy the commit
first, then ask the endpoint for the hybrid group the plan chose. This needs
OpenSSL 3.5 or newer:

```bash
openssl list -tls-groups        # must name the group, here X25519MLKEM768
openssl s_client -connect host.example:443 -tls1_3 -groups X25519MLKEM768 </dev/null; echo "exit status: $?"
```

Record the exit status and the two lines named here, not the whole output,
which also prints details of the session. Three things together say the
endpoint negotiated the group: the exit status is 0, a line reads
`Negotiated TLS1.3 group: X25519MLKEM768`, and a line reads
`New, TLSv1.3, Cipher is` followed by a cipher.

An endpoint that does not accept the group ends the handshake: the exit status
is 1 and the line reads `New, (NONE), Cipher is (NONE)`. A handshake ends the
same way for other reasons, such as no cipher in common. So a failure counts
as a refusal of the group only when the same command without
`-groups X25519MLKEM768` completes against the same endpoint, with exit status
0 and `New, TLSv1.3, Cipher is` followed by a cipher. If that fails too, the
check says nothing about the group. A connection that is cut off mid-way ends
the same way once, so run the refused command a second time: a refusal
repeats, an interruption does not. Anything else is no answer; read the
output.

What this check leaves open:

- Every lane but key exchange. It says nothing about signatures, stored data,
  authentication or the protocol floor. For those, say in the pull request
  what shows the change, and what that evidence cannot tell apart. A client
  forced to an old protocol version, for example, is refused by a raised
  floor and also by an endpoint it shares no cipher with.
- An `openssl` that cannot offer the group fails against every endpoint,
  migrated or not. That is why the first command comes first, and why the
  negative control at step 6 is required.
- The client offers one group, so the check shows the endpoint accepts it. It
  does not show what a client that also offers classical groups is given. The
  command without `-groups` shows what this client's defaults get.
- It does not verify the certificate and presents none. An endpoint that
  requires a client certificate may refuse after the lines above are printed.
- Nothing ties the endpoint you name to a commit except you.
- The lines were observed with OpenSSL 3.6 and 4.1. Another version may
  word them differently.

For SSH, offer the one key exchange the plan chose and check that the session
ran. This needs an OpenSSH client that has the algorithm:

```bash
ssh -Q kex                      # must name the algorithm, here mlkem768x25519-sha256
ssh -o ControlMaster=no -o ControlPath=none -o KexAlgorithms=mlkem768x25519-sha256 -v "<host>" exit 2> "<new file>"; echo "ssh exit status: $?"
grep -e 'kex: algorithm' -e 'no matching key exchange' "<that file>"
```

Record the exit status and the `kex: algorithm` line, and for a refusal the
`no matching key exchange` line. Leave the rest of the log out of the pull
request: it names files in your home directory. Two things together say the
host negotiated the algorithm:
the exit status is 0, and the line reads
`kex: algorithm: mlkem768x25519-sha256`. A host that does not accept it ends
the connection: the exit status is 255 and the log reads
`no matching key exchange method found`. The exit status is also 255 when the
login fails for any other reason, so read the log. The two `Control` options
make this run open its own connection: a connection shared with an earlier
session skips the key exchange, and a log with no `kex: algorithm` line is no
answer. Without the `KexAlgorithms` option the same command shows what this
client's defaults negotiate. The lines were observed with OpenSSH 10.2.

If the change has no endpoint (a library, a signing step), say so, and say
what shows instead that the new algorithm is used: a test that exercises it.

**d. The dogfood controls.** Step 6.

### 6. Dogfood

Green checks say the checks ran. Dogfooding is using the changed path the way
a real peer will. Do each of these that applies and record what happened:

- **Controls.** A check counts when the same command gives one answer against
  a deployment of the base commit and the other answer against the migrated
  one. A check that gives the same answer against both has shown nothing: the
  client may be unable to offer the algorithm, or something else may be
  ending the handshake. Which command that is depends on what the step did:
  - *The step added a hybrid group or algorithm.* The command of step 5c,
    which offers only the hybrid. The migrated deployment accepts it: exit
    status 0 and the line that names the group or algorithm. The base
    deployment refuses it: exit status 1 from `openssl`, 255 from `ssh`, with
    the lines step 5c gives for a refusal, while the command without the
    group or algorithm option completes against that same deployment.
  - *The step removed a classical fallback.* The base already accepts the
    hybrid, so the command of step 5c passes against both. Offer only the
    classical name that was removed instead (`-groups X25519`, or
    `-o KexAlgorithms=curve25519-sha256`). The base deployment accepts it and
    the migrated one refuses it, while the command of step 5c still completes
    against the migrated one. For a classical group `openssl` prints no
    `Negotiated TLS1.3 group` line: acceptance is exit status 0 with
    `New, TLSv1.3, Cipher is` and a cipher, and the group is named in a
    `Peer Temp Key` line.
- **Interoperability.** Connect with a real client the project's users run, and
  with one that lacks post-quantum support. Whether the second connects or is
  refused must match the fallback decision the owner made.
- **Rollback.** Revert the change, deploy it, and confirm that the service
  still answers a client and that the control gives the base's answer again.
  An inventory of the revert should read like the one from step 2.

### 7. Deliver

Open the pull request with the test run, the two inventories and your answers
to the questions in step 5b, the handshake output, the dogfood record, the
list of blocked items, and the open owner decisions. Then follow the project's
review and merge rules. The reviewer decides whether the step is done.

Each inventory records the id of the commit it is of, under `commit`: a
reviewer can check it against the commits of the pull request.

Paste the lines this file names, not whole outputs. A full log can hold paths
on your machine or details of a session; the inventory holds neither.

## Owner decisions

Stop and ask before any of these. Prepare the change; do not make it.

- Rotating, reissuing or revoking a production key or certificate.
- Changing deployed infrastructure, DNS, a load balancer or a CDN setting.
- Dropping the classical fallback, which can lock out existing clients.
- Accepting a blocked lane as out of scope.
- Anything the project is contractually or legally bound to keep.

## What the scanner cannot see

- What a line does with a name. A use, a refusal, a comment and a string all
  read the same to it.
- What a name does at run time. A setting loaded through an `include`, an
  algorithm chosen from a variable, an environment value or a negotiation.
- A spelling the rule table lacks. `rules` prints the table. Among the
  spellings it does not match: `getRsa()`, `RSAwithSHA256` and a lower-case
  `rs256`. A hybrid named the other way round (`MLKEM768X25519`) is listed as
  its two parts, ML-KEM and X25519, and not as a hybrid.
- Whether a name is the standard or a draft of it. `Kyber768`, `Dilithium3`
  and `X25519Kyber768Draft00` are listed under the families ML-KEM, ML-DSA and
  ML-KEM hybrid, with a post-quantum or hybrid status. The `match` field keeps the
  spelling: a pre-standard name is itself something to move off.
- What a dependency does internally. It never reads the lockfiles named in
  `SKIP_FILES` or directories named `vendor`, `node_modules`, `build`, `dist`,
  `target`, or the other dependency, build-output and cache directories in
  `SKIP_DIRS`; both lists are at the top of `scripts/crypto_inventory.py`. A
  lockfile with another name is read as source.
- A file it skipped: a binary, anything over 1 MB (`--max-bytes`), a symbolic
  link, a submodule, a file under a skipped directory. The inventory counts
  them by reason (`files_skipped`) and lists every path of the commit with
  what became of it (`files`). Read those before trusting an empty result.
  With `--commit` a file over the size limit is read and checked like any
  other, and then not searched; raise `--max-bytes` to search it. When a
  directory is scanned in place of a commit, a file over the limit is not
  opened, so the tool cannot tell whether it is text; a skipped directory
  counts once and the files under it are not listed; and a nested git
  repository, a pipe and a device are skipped too.
- Text in an encoding it does not recognise. UTF-8, and UTF-16 or UTF-32 with
  a byte-order mark, are read. Anything else with a NUL byte in its first
  8192 bytes is treated as binary.
- Random data. A base64 blob can spell `RSA` by chance and be listed. That
  errs toward a false alarm; set the finding aside when you read it.
- Configuration that lives outside the repository: a cloud console, a secret
  store, a device.
- A family named only by two letters. `EC` and `DH` are read in
  `getInstance("EC")`, `-algorithm EC`, `KEYTYPE_EC` and a JWK `kty`, and
  nowhere else.
- The type of a private key whose header does not name it (`BEGIN PRIVATE
  KEY`, `BEGIN ENCRYPTED PRIVATE KEY`, `BEGIN OPENSSH PRIVATE KEY`). It is
  listed as a classical lead whatever it holds: look at it. A certificate's
  algorithm is not read at all.

Prose is reported as `docs` and counted apart from source in `summary`: files
ending `.md`, `.mdx`, `.markdown`, `.rst`, `.adoc`, `.asciidoc`, `.tex` or
`.org`, and files named like `README`, `CHANGELOG`, `NOTES`, `TODO` or
`LICENSE`, with no extension or as `.txt` (`PROSE_NAMES` in the script has the
list). Every other text file is source, `requirements.txt` and
`CMakeLists.txt` included. A name in a code comment is still source.

Only the matched name is written to the inventory, never the rest of its
line. Every path in it is relative to the root of the commit or of the
directory scanned, and no message the script prints repeats a path or an
argument, other than the id of the commit it scanned and the size limit,
which the inventory records. So neither says where the tree is on your
machine.

## Running the skill's own tests

```bash
python3 -m pytest tests -q
```

The handshake and the comparison are steps a reader carries out, so no test
here covers them. The record of their use is the dogfood in the pull request
that added this skill.

## In a Broomva workspace

Run the migration under `/autonomous`, use `/dogfood` for step 6, pass
`cross-review` before merging, and wait on CI with `p9`. In any other project,
use that project's own equivalents.

## Anti-rationalization

| Excuse | Reality |
|---|---|
| "The scan is clean, so we're done." | Read `files_skipped` and the list above. A clean scan of what it could read is not a clean system. |
| "The counts went down, ship it." | A count cannot tell one use replacing another. Read the diff. |
| "The tests pass, ship it." | Tests show the old behaviour survived. The handshake and the dogfood steps show the new one exists. |
| "The tests pass on my machine." | In which tree, with which variables set? The run that counts is the project's CI on the commit. Anything else, describe. |
| "The handshake printed the group." | With which exit status, against which commit, deployed where? Run it against the base once to see it fail. |
| "That finding is only a deny list." | Then say so in the pull request. The scanner cannot tell, and the reviewer should not have to. |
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
