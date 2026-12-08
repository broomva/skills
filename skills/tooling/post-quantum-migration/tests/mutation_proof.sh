#!/usr/bin/env bash
# Mutation proof for post-quantum-migration's test suite.
#
# Each arm removes one behaviour from a COPY of the skill and names the test
# that must then fail. A suite that stays green with the behaviour removed does
# not test it.
#
# Red has three causes: the behaviour changed, the mutant is simply broken, or
# the named test never ran. Only the first is a kill. So every mutant must
# still pass a sanity probe (the script imports and still inventories a small
# tree), and only pytest's exit 1 ("tests ran and some
# failed") counts: a node id that does not exist, a collection error or a
# usage error exits with another code and is reported as a FAIL of the proof.
# Two sentinels check that: a deliberately broken script must be REJECTED by
# the sanity probe, and a test that does not exist must be REJECTED as a kill.
#
# What this shows: each named behaviour has a test that fails without it.
# What it does not show: that every behaviour is covered.
set -uo pipefail

SKILL="$(cd "$(dirname "$0")/.." && pwd)"
# Everything below deletes under $TMP. If the scratch directory could not be
# made, stop: with TMP empty, "$TMP/s" would be "/s".
TMP="$(mktemp -d)" || { echo "FAIL  could not create a scratch directory"; exit 2; }
case "$TMP" in
  /?*) [ -d "$TMP" ] || { echo "FAIL  the scratch directory does not exist: $TMP"; exit 2; } ;;
  *) echo "FAIL  not an absolute scratch directory: '$TMP'"; exit 2 ;;
esac
# The copy keeps the skill's permissions, and a read-only checkout must not
# stop the arms from editing it or the scratch directory from being removed.
trap 'chmod -R u+w "${TMP:?}" 2>/dev/null; rm -rf "${TMP:?}"' EXIT
fail=0

stage() { # a fresh copy of the skill. If any step fails, what follows would not be about the skill.
  { [ ! -e "${TMP:?}/s" ] || chmod -R u+w "${TMP:?}/s"; } && rm -rf "${TMP:?}/s" \
    && cp -R "$SKILL" "${TMP:?}/s" && chmod -R u+w "${TMP:?}/s" \
    && rm -rf "${TMP:?}/s/tests/__pycache__" "${TMP:?}/s/scripts/__pycache__" \
    || { echo "FAIL  could not stage a copy of the skill"; exit 2; }
}

sane() {
  mkdir -p "$TMP/probe" && printf 'alg = "RS256"\n' > "$TMP/probe/app.py"
  ( cd "$TMP/s/scripts" && python3 -c "import crypto_inventory" ) >/dev/null 2>&1 || return 1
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
  judge "$name" "$test"
}

judge() { # name, test node id: PASS only when the test RAN and FAILED on the staged copy
  local name="$1" test="$2" code
  code="$(runtest "$test")"
  case "$code" in
    1) echo "PASS  $name: $test fails without it" ;;
    0) echo "FAIL  $name: $test stayed green"; fail=1 ;;
    *) echo "FAIL  $name: $test did not run (pytest exit $code), so nothing was shown"; fail=1 ;;
  esac
}

# --- control: the unmutated copy must be green, and the probe must accept it
stage
if sane && [ "$(runtest "")" -eq 0 ]; then echo "PASS  control: the unmutated suite is green"
else echo "FAIL  control: the unmutated suite is red; every arm below is meaningless"; tail -5 "$TMP/out"; fail=1; fi

# --- arm 0: a broken script must be rejected by the sanity probe
stage; printf 'import sys\nsys.exit(3)\n' > "$TMP/s/scripts/crypto_inventory.py"
if sane; then echo "FAIL  mutant0 sentinel: a broken script passed the sanity probe"; fail=1
else echo "PASS  mutant0 sentinel: a broken script is rejected, not scored as a kill"; fi

# --- the scanner -----------------------------------------------------------
T=test_crypto_inventory.py

# --- sentinel: a test that does not exist must not count as a kill
stage; sed -i.bak 's/if inv\["files_scanned"\] == 0:/if False:/' "$TMP/s/scripts/crypto_inventory.py"
if (judge "sentinel" "does_not_exist.py::test_never_ran") | grep -q "^FAIL  sentinel: .* did not run"; then
  echo "PASS  missing-test sentinel: a test that never ran is rejected, not scored as a kill"
else echo "FAIL  missing-test sentinel: a test that never ran was scored as a kill"; fail=1; fi

arm "longer names mask shorter ones" crypto_inventory.py \
  "$T::test_hybrid_group_is_not_also_a_curve_or_x25519" \
  'masked = rx.sub(lambda m: "\x00" * len(m.group(0)), masked)' 'masked = masked'

arm "only the matched token is recorded" crypto_inventory.py \
  "$T::test_scan_never_records_the_rest_of_the_line" \
  '"category": cat, "status": status, "match": m.group(0)}' '"category": cat, "status": status, "match": line}'

arm "a name after a lower-case letter is still a name" crypto_inventory.py \
  "$T::test_rule_finds" \
  '_BU = r"(?<![A-Z0-9])"' '_BU = r"(?<![A-Za-z0-9])"'

arm "random data does not spell a protection" crypto_inventory.py \
  "$T::test_random_data_does_not_spell_a_protection" \
  'r"(?i)" + _BL + r"HQC(?:[-_]?(?:128|192|256))?" + _X),' '_BU + r"HQC" + _L),'

arm "a notes file is prose" crypto_inventory.py \
  "$T::test_prose_files_are_docs_and_everything_else_is_source" \
  'or (stem in PROSE_NAMES and extension in ("", "txt")):' 'or False:'

arm "UTF-16 text is read" crypto_inventory.py \
  "$T::test_utf16_text_with_a_byte_order_mark_is_read" \
  'elif raw[:2] in (b"\xff\xfe", b"\xfe\xff"):' 'elif False:'

arm "UTF-32 text is read" crypto_inventory.py \
  "$T::test_utf32_text_with_a_byte_order_mark_is_read" \
  'if raw[:4] in (b"\xff\xfe\x00\x00", b"\x00\x00\xfe\xff"):' 'if False:'

arm "the binary test reads the first 8192 bytes" crypto_inventory.py \
  "$T::test_a_nul_byte_in_the_first_8192_bytes_makes_a_file_binary" \
  'elif b"\x00" in raw[:8192]:' 'elif b"\x00" in raw[:100]:'

arm "a file of exactly the size limit is read" crypto_inventory.py \
  "$T::test_a_file_of_exactly_the_size_limit_is_read" \
  'if size is not None and size > self.max_bytes:' 'if size is not None and size >= self.max_bytes:'

arm "a worktree pointer file is not read" crypto_inventory.py \
  "$T::test_scan_does_not_read_a_worktree_pointer_file" \
  'if name == ".git":                             # a worktree'"'"'s pointer to its repository' 'if False:'

arm "a nested repository is not read" crypto_inventory.py \
  "$T::test_scan_does_not_read_a_nested_repository" \
  'else "nested-repository" if os.path.lexists(os.path.join(full, ".git")) else None)' 'else None)'

arm "an unreadable directory under an exclude is excluded" crypto_inventory.py \
  "$T::test_an_unreadable_directory_under_an_exclude_is_excluded_not_a_read_failure" \
  'inv.skip(None, "excluded-by-pattern" if rel and inv.excluded(rel) else "unreadable-directory")' 'inv.skip(None, "unreadable-directory")'

arm "the name of a Node group setting is not a use" crypto_inventory.py \
  "$T::test_rule_stays_silent" \
  'ECDHE?(?!Parameters|_CURVE|Curve)|Ecdh(?!Curve))|"' 'ECDHE?(?!Parameters)|Ecdh)|"'

arm "a symlinked directory is counted and not followed" crypto_inventory.py \
  "$T::test_scan_does_not_follow_a_symlinked_directory" \
  'else "symlink" if os.path.islink(full)' 'else "symlink" if False'

arm "the fast path is checked against the slow one" crypto_inventory.py \
  "$T::test_the_fast_path_never_hides_a_finding" \
  'r"(?i)rsa|dsa|dss|ecdh|' 'r"(?i)dsa|dss|ecdh|'

arm "line numbers count newlines only" crypto_inventory.py \
  "$T::test_line_numbers_count_newlines_only" \
  'enumerate(text.split("\n"), start=1)' 'enumerate(text.splitlines(), start=1)'

arm "a .txt file is source" crypto_inventory.py \
  "$T::test_a_txt_file_is_source_not_prose" \
  '".rst", ".adoc", ".asciidoc", ".tex", ".org")' '".rst", ".adoc", ".asciidoc", ".tex", ".org", ".txt")'

arm "an exclude without a glob covers a directory" crypto_inventory.py \
  "$T::test_an_exclude_names_a_file_a_directory_or_a_glob" \
  'if prefix in paths:' 'if prefix == rel:'

arm "an unreadable directory is counted" crypto_inventory.py \
  "$T::test_scan_counts_a_directory_it_could_not_open" \
  'followlinks=False, onerror=unreadable_directory):' 'followlinks=False, onerror=None):'

arm "scanning nothing is not a clean result" crypto_inventory.py \
  "$T::test_cli_scan_exits_3_when_nothing_was_scanned" \
  'if inv["files_scanned"] == 0:' 'if False:'

arm "a scanner failure is exit 2" crypto_inventory.py \
  "$T::test_a_failure_of_the_tool_is_exit_2_never_an_answer" \
  'except Exception as exc:  # noqa: BLE001' 'except ZeroDivisionError as exc:  # noqa: BLE001'

arm "every exclude that covers a file counts as matched" crypto_inventory.py \
  "$T::test_two_excludes_that_cover_the_same_file_both_count_as_matched" \
  'matching = [pattern for pattern in self.excludes if _matching_exclude(rel, (pattern,))]' \
  'matching = [p for p in [_matching_exclude(rel, self.excludes)] if p]'

arm "a root that cannot be read is an error" crypto_inventory.py \
  "$T::test_a_root_that_cannot_be_read_is_an_error_not_an_empty_scan" \
  'if not os.access(args.root, os.R_OK | os.X_OK):' 'if False:'

arm "a scanner whose reader went away is exit 2" crypto_inventory.py \
  "$T::test_a_reader_that_went_away_is_exit_2" \
  '    except BrokenPipeError:' '    except ZeroDivisionError:'

arm "an exclude comes before every other reason in a tree" crypto_inventory.py \
  "$T::test_an_exclude_comes_before_every_other_reason_a_path_is_skipped" \
  'elif inv.excluded(os.path.relpath(full, root).replace(os.sep, "/")):' 'elif False:'

arm "a file that could not be read makes the scan incomplete" crypto_inventory.py \
  "$T::test_cli_scan_exits_3_and_still_writes_when_something_could_not_be_read" \
  'for reason in ("unreadable", "unreadable-directory"))' 'for reason in ())'

arm "an exclude that points outside the tree is refused" crypto_inventory.py \
  "$T::test_an_exclude_that_points_outside_the_tree_is_refused_and_not_repeated" \
  'if any(_outside_the_tree(pattern) for pattern in args.exclude):' 'if False:'

arm "a glob that matches a directory covers what is under it" crypto_inventory.py \
  "$T::test_an_exclude_names_a_file_a_directory_or_a_glob" \
  'any(fnmatch.fnmatch(path, prefix) for path in paths)' 'fnmatch.fnmatch(rel, pattern)'

arm "a post-quantum name inside a camelCase word is read" crypto_inventory.py \
  "$T::test_a_post_quantum_name_inside_a_camel_case_word_is_read" \
  '_BC = r"(?:(?-i:(?<![A-Z0-9])(?=[A-Z]))|(?<![A-Za-z0-9]))"' '_BC = _BL'

arm "DSA after a hyphen is read" crypto_inventory.py \
  "$T::test_rule_finds" \
  'r"(?:" + _BU + r"DSA|" + _BL + r"(?:dsa|gendsa|ssh-dss))"' 'r"(?:(?<![A-Z0-9-])DSA|(?<![A-Za-z0-9-])(?:dsa|gendsa)|" + _BL + r"ssh-dss)"'

arm "a TLS version after a space and a quote is read" crypto_inventory.py \
  "$T::test_rule_finds" \
  '{1,5}1[._-]2)' '{1,3}1[._-]2)'

arm "every exclude that covers an unreadable directory counts as matched" crypto_inventory.py \
  "$T::test_an_unreadable_directory_under_an_exclude_is_excluded_not_a_read_failure" \
  'if rel and inv.excluded(rel) else' 'if rel and _matching_exclude(rel, inv.excludes[:1]) and not inv.used_excludes.update(inv.excludes[:1]) else'

arm "an exclude with a leading ./ means the same path" crypto_inventory.py \
  "$T::test_an_exclude_written_with_a_leading_dot_slash_means_the_same_path" \
  'excludes = tuple(re.sub(r"^(?:\./+)+", "", pattern) for pattern in args.exclude)' 'excludes = tuple(args.exclude)'

arm "the scanner does not write over something that exists" crypto_inventory.py \
  "$T::test_cli_scan_does_not_write_over_something_that_exists" \
  'if args.out and os.path.lexists(args.out):' 'if False:'

arm "an SSH hybrid name ends at a word break" crypto_inventory.py \
  "$T::test_spellings_the_table_is_known_to_miss" \
  'sntrup761x25519-sha512)(?:@openssh\.com)?" + _X),' 'sntrup761x25519-sha512)(?:@openssh\.com)?"),'

arm "a TLS version written with a hyphen is read" crypto_inventory.py \
  "$T::test_rule_finds" \
  '{1,5}1[._-]2)" + _X),' '{1,5}1[._]2)" + _X),'

arm "an error does not repeat a path" crypto_inventory.py \
  "$T::test_no_error_message_repeats_a_path" \
  'reason = exc.strerror if isinstance(exc, OSError) and exc.strerror else exc' 'reason = exc'

echo
if [ "$fail" -eq 0 ]; then echo "ALL ARMS PASS: each named behaviour has a test that fails without it"
else echo "MUTATION PROOF FAILED"; fi
exit "$fail"
