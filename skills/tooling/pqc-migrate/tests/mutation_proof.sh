#!/usr/bin/env bash
# Mutation proof for pqc-migrate's test suite.
#
# Each arm removes one behaviour from a COPY of the skill and names the test
# that must then fail. A suite that stays green with the behaviour removed does
# not test it.
#
# Red has two causes: the behaviour changed, or the mutant is simply broken. So
# every mutant must still pass a sanity probe (the three scripts import and the
# scanner still inventories a small tree), and arm 0 is a deliberately broken
# script that must be REJECTED by that probe, not counted as a kill.
#
# What this shows: each named behaviour has a test that fails without it.
# What it does not show: that every behaviour is covered.
set -uo pipefail

SKILL="$(cd "$(dirname "$0")/.." && pwd)"
TMP="$(mktemp -d)"; trap 'rm -rf "$TMP"' EXIT
fail=0

stage() { rm -rf "$TMP/s"; cp -R "$SKILL" "$TMP/s"; rm -rf "$TMP/s/tests/__pycache__" "$TMP/s/scripts/__pycache__"; }

sane() {
  mkdir -p "$TMP/probe" && printf 'alg = "RS256"\n' > "$TMP/probe/app.py"
  ( cd "$TMP/s/scripts" && python3 -c "import crypto_inventory, tls_probe, migration_verify" ) >/dev/null 2>&1 || return 1
  python3 "$TMP/s/scripts/crypto_inventory.py" scan "$TMP/probe" >"$TMP/sane.json" 2>/dev/null || return 1
  python3 -c "import json,sys; d=json.load(open(sys.argv[1])); sys.exit(0 if d['files_scanned']==1 else 1)" "$TMP/sane.json"
}

runtest() { ( cd "$TMP/s" && python3 -m pytest "tests/$1" -q -p no:cacheprovider >"$TMP/out" 2>&1 ); echo $?; }

arm() { # name, script, test node id, exact text to find, replacement
  local name="$1" script="$2" test="$3" find="$4" repl="$5"
  stage
  FIND="$find" REPL="$repl" python3 - "$TMP/s/scripts/$script" <<'PY'
import os, pathlib, sys
p = pathlib.Path(sys.argv[1]); s = p.read_text()
find, repl = os.environ["FIND"], os.environ["REPL"]
assert s.count(find) == 1, "anchor must match exactly once"
p.write_text(s.replace(find, repl))
PY
  if [ $? -ne 0 ]; then echo "FAIL  $name: mutation did not apply (stale anchor)"; fail=1; return; fi
  if ! sane; then echo "FAIL  $name: the mutant does not run, so a red test proves nothing"; fail=1; return; fi
  if [ "$(runtest "$test")" -ne 0 ]; then
    echo "PASS  $name: $test fails without it"
  else
    echo "FAIL  $name: $test stayed green"; fail=1
  fi
}

# --- control: the unmutated copy must be green, and the probe must accept it
stage
if sane && [ "$(runtest "")" -eq 0 ]; then echo "PASS  control: the unmutated suite is green"
else echo "FAIL  control: the unmutated suite is red; every arm below is meaningless"; tail -5 "$TMP/out"; fail=1; fi

# --- arm 0: a broken script must be rejected by the sanity probe
stage; printf 'import sys\nsys.exit(3)\n' > "$TMP/s/scripts/crypto_inventory.py"
if sane; then echo "FAIL  mutant0 sentinel: a broken script passed the sanity probe"; fail=1
else echo "PASS  mutant0 sentinel: a broken script is rejected, not scored as a kill"; fi

arm "mutant1 longer names mask shorter ones" crypto_inventory.py \
  "test_crypto_inventory.py::test_hybrid_group_is_not_also_a_curve_or_x25519" \
  'masked = rx.sub(lambda m: "\x00" * len(m.group(0)), masked)' 'masked = masked'

arm "mutant2 only the matched token is recorded" crypto_inventory.py \
  "test_crypto_inventory.py::test_scan_never_records_the_rest_of_the_line" \
  '"status": status, "match": m.group(0)})' '"status": status, "match": line})'

arm "mutant3 scanning nothing is not a clean result" crypto_inventory.py \
  "test_crypto_inventory.py::test_cli_scan_exits_3_when_nothing_was_scanned" \
  'if inv["files_scanned"] == 0:' 'if False:'

arm "mutant4 the diff reports what was introduced" crypto_inventory.py \
  "test_crypto_inventory.py::test_diff_counts_resolved_introduced_remaining_and_protections" \
  'introduced, resolved = a_need - b_need, b_need - a_need' 'introduced, resolved = Counter(), b_need - a_need'

arm "mutant5 docs do not count as introduced" crypto_inventory.py \
  "test_crypto_inventory.py::test_diff_ignores_findings_in_docs" \
  'if f["surface"] == "source" and f["status"] in statuses)' 'if f["status"] in statuses)'

arm "mutant13 inventories with different excludes are not compared" crypto_inventory.py \
  "test_crypto_inventory.py::test_diff_refuses_inventories_taken_with_different_excludes" \
  'if before.get("excludes", []) != after.get("excludes", []):' 'if False:'

arm "mutant6 a classical group fails the probe" tls_probe.py \
  "test_tls_probe.py::test_classify_verdict" \
  'if not pq:' 'if False:'

arm "mutant7 a pre-1.3 protocol fails the probe" tls_probe.py \
  "test_tls_probe.py::test_classify_verdict" \
  'if protocol != "TLSv1.3":' 'if False:'

arm "mutant8 no verdict from a client that cannot ask" tls_probe.py \
  "test_tls_probe.py::test_probe_refuses_a_verdict_when_the_client_cannot_offer_a_pq_group" \
  'if not able:' 'if False:'

arm "mutant9 a failed test command fails the receipt" migration_verify.py \
  "test_migration_verify.py::test_git_mode_fails_when_the_projects_tests_fail" \
  'if cmd["outcome"] != "passed":' 'if False:'

arm "mutant10 no tests means unverified" migration_verify.py \
  "test_migration_verify.py::test_decide_is_unverified_without_a_test_command" \
  'if not commands:' 'if False:'

arm "mutant11 uncommitted changes mean unverified" migration_verify.py \
  "test_migration_verify.py::test_git_mode_is_unverified_without_tests_and_with_uncommitted_changes" \
  'if tree_differs_from(head):' 'if False:'

arm "mutant12 an introduced finding fails the receipt" migration_verify.py \
  "test_migration_verify.py::test_git_mode_fails_a_commit_that_adds_a_classical_algorithm" \
  'if c["introduced"]:' 'if False:'

arm "mutant14 a removed protection fails the receipt" migration_verify.py \
  "test_migration_verify.py::test_decide_fails" \
  'if c["protections_removed"]:' 'if False:'

echo
if [ "$fail" -eq 0 ]; then echo "ALL ARMS PASS: each named behaviour has a test that fails without it"
else echo "MUTATION PROOF FAILED"; fi
exit "$fail"
