---
name: pqc-migrate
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
  migration_verify.py (PASS, FAIL or UNVERIFIED; never a pass when nothing was
  checked). USE WHEN asked to make a project quantum-safe or post-quantum
  ready, to find where a codebase uses RSA, ECDSA, ECDH or X25519, to move TLS
  or SSH to hybrid key exchange, to act on a post-quantum deadline or advisory,
  or to check that an earlier migration still holds. NOT FOR a general security
  review, for dependency upgrades unrelated to cryptography, for designing new
  cryptography, or for rotating production keys and certificates, which stays
  with the system's owner.
license: MIT
metadata:
  author: "Broomva <carlosdavidescobar@gmail.com>"
  homepage: "https://github.com/broomva/skills/tree/main/skills/tooling/pqc-migrate"
  repository: "https://github.com/broomva/skills"
---

# pqc-migrate — move a codebase to post-quantum cryptography, and prove it moved

## The one rule

A migration step is done when `migration_verify.py` prints **PASS** for the
migrated commit. FAIL means something observed is wrong. UNVERIFIED means
nothing was wrong but something was not checked. Neither is done.

## The scripts

All three are plain Python 3 with no dependencies. `tls_probe.py` also needs an
`openssl` that can offer a post-quantum TLS group; it checks, and says so when
the local one cannot.

| Script | What it does | Exit codes |
|---|---|---|
| `scripts/crypto_inventory.py scan <root>` | Lists every place the tree names an algorithm, curve, protocol version or typed private key, as JSON | 0 scanned · 2 usage · 3 scanned no file |
| `scripts/crypto_inventory.py diff <before> <after>` | Compares two inventories: introduced, resolved, protections added and removed | 0 nothing introduced · 1 introduced · 2 usage |
| `scripts/crypto_inventory.py rules` | Prints the rule table: each rule's family, category and status | 0 |
| `scripts/tls_probe.py probe HOST[:PORT]` | Handshakes with a live endpoint and reports protocol, key-exchange group and certificate key types | 0 post-quantum or hybrid on TLS 1.3 · 1 not · 2 could not determine |
| `scripts/migration_verify.py --base-ref <ref> --test-cmd "<cmd>"` | Takes both inventories from git commits, runs the tests and probes itself, writes the receipt | 0 PASS · 1 FAIL · 3 UNVERIFIED · 2 usage |

Every finding has a `status`. `quantum-vulnerable`, `legacy-protocol` and
`pre-pq-protocol` (TLS 1.2) are what still has to move. `hybrid` and
`post-quantum` are protections already in place.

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

Read the summary line it prints. Then open the findings and **read the code at
each one**. A finding is a lead produced by pattern matching, not a fact.
For each confirmed finding write down three things the scanner cannot know:
what the cryptography protects, how long that must stay secret or trusted, and
who owns the key or the peer on the other side.

Test fixtures and vendored documents produce noise. Exclude them deliberately,
with `--exclude 'tests/fixtures/*'`. The patterns are stored in the inventory,
and two inventories taken with different excludes cannot be compared.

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
- Commit. The receipt describes commits, not the working tree.

### 5. Verify

```bash
python3 scripts/migration_verify.py --base-ref <commit you started from> \
    --test-cmd "<the project's own test command>" \
    --probe host.example:443 \
    --out receipt.json
```

It scans both commits through `git archive`, so untracked files do not count
and the caller cannot hand it an edited inventory. It runs each `--test-cmd`
through the shell and records the exit code and the size of the output, not
the output. It records the command text as given, so do not put a secret in a
command. Outside git, pass `--before` and `--after` inventories instead; the
receipt then marks them as supplied by the caller.

PASS needs all of: nothing introduced, no protection removed, at least one
finding resolved, every test command exiting 0, every probe passing. With no
test command, a probe that could not determine an answer, or tracked files that
differ from the head commit, the verdict is UNVERIFIED. Use
`--allow-no-progress` only for a step that is meant to change nothing the
scanner can see, and say why in the pull request.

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
- What a dependency does internally. It reads your tree, and it skips lockfiles
  and vendored directories.
- Configuration that lives outside the repository: a cloud console, a secret
  store, a device.
- Whether a name in a comment or a string is used. It reports text.
- An untyped private key (`BEGIN PRIVATE KEY`) or a certificate's algorithm.
- A file it skipped. The inventory counts skipped files by reason
  (`files_skipped`); read that count before trusting an empty result.

## Running the skill's own tests

```bash
python3 -m pytest tests -q -rs      # -rs shows the reason for any skip
./tests/mutation_proof.sh           # each named behaviour has a test that fails without it
```

`tests/test_integration_live_migration.py` performs real handshakes against a local
`openssl s_server`. On an openssl that cannot offer a post-quantum group it is
skipped, and the skip names the reason.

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
| "I'll remove the old algorithm now and add the new one next." | The verifier fails a removed protection for this reason. Replace, verify, then remove. |
| "I know which algorithm to use." | Check the installed library and the project's profile first. Memory is the least current source here. |

## References

- NIST, *Transition to Post-Quantum Cryptography Standards* (IR 8547):
  https://nvlpubs.nist.gov/nistpubs/ir/2026/NIST.IR.8547.pdf
- NIST FIPS 203 (ML-KEM): https://nvlpubs.nist.gov/nistpubs/FIPS/NIST.FIPS.203.pdf
- NIST FIPS 204 (ML-DSA): https://nvlpubs.nist.gov/nistpubs/FIPS/NIST.FIPS.204.pdf
- OpenSSH, post-quantum cryptography: https://www.openssh.org/pq.html
- IETF RFC 9958, post-quantum cryptography for engineers:
  https://datatracker.ietf.org/doc/rfc9958/
