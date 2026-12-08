#!/usr/bin/env bash
# Mutation proof for post-quantum-migration's test suite.
#
# Each arm removes one behaviour from a COPY of the skill and names the test
# that must then fail. A suite that stays green with the behaviour removed does
# not test it.
#
# Red has three causes: the behaviour changed, the mutant is simply broken, or
# the named test never ran. Only the first is a kill. So every mutant must
# still pass a sanity probe (the three scripts import and the scanner still
# inventories a small tree), and only pytest's exit 1 ("tests ran and some
# failed") counts: a node id that does not exist, a collection error or a
# usage error exits with another code and is reported as a FAIL of the proof.
# Two sentinels check that: a deliberately broken script must be REJECTED by
# the sanity probe, and a test that does not exist must be REJECTED as a kill.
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

OFF="$T::test_a_name_that_is_switched_off_is_recorded_but_is_not_a_use"

arm "a no, disable or without prefix switches a name off" crypto_inventory.py "$OFF" \
  'if _OFF_PREFIX.search(before):' 'if False:'

arm "a switched-off item is not a use" crypto_inventory.py "$OFF" \
  'if any(start <= m.start() and m.end() <= end for start, end in spans):' 'if False:'

arm "a switched-off name is recorded, not dropped" crypto_inventory.py "$OFF" \
  'finding.update(status=SWITCHED_OFF, of=status)' 'continue'

arm "a lone hyphen switches off the v spellings" crypto_inventory.py "$OFF" \
  'return hyphen_form and bool(_LONE_HYPHEN.search(before))' 'return False'

arm "a lone hyphen switches off a group name" crypto_inventory.py "$OFF" \
  'hyphen_form = (status in PROTECTED or rid in _GROUP_RULES' \
  'hyphen_form = (rid in _GROUP_RULES'

arm "a lone hyphen switches off a classical group" crypto_inventory.py "$OFF" \
  'hyphen_form = (status in PROTECTED or rid in _GROUP_RULES' \
  'hyphen_form = (status in PROTECTED'

arm "a lone hyphen does not switch off an openssl option" crypto_inventory.py \
  "$T::test_rule_finds" \
  'or (rid in _PROTOCOL_RULES and m.group(0)[3:4] in ("v", "V")))' \
  'or rid in _PROTOCOL_RULES)'

arm "a deny list ends at the next option" crypto_inventory.py \
  "$T::test_an_exemption_stops_at_the_end_of_its_item" \
  '|\s--?[A-Za-z])")' ')")'

arm "a ! counts only after a colon or a quote" crypto_inventory.py \
  "$T::test_rule_finds" \
  're.compile(r"(?<=[:\"'"'"'])!(?P<off>' 're.compile(r"(?<=[:\"'"'"' ])!(?P<off>'

arm "random data does not spell a protection" crypto_inventory.py \
  "$T::test_random_data_does_not_spell_a_protection" \
  'r"(?i)" + _BL + r"HQC(?:[-_]?(?:128|192|256))?" + _X),' '_BU + r"HQC" + _L),'

arm "an OpenSSH list that removes is a deny list" crypto_inventory.py "$OFF" \
  '(?:KexAlgorithms|HostKeyAlgorithms|' '(?:NoSuchSetting|'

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
  'elif os.path.lexists(os.path.join(dirpath, d, ".git")):' 'elif False:'

arm "respelling a name is not a change" crypto_inventory.py \
  "$T::test_diff_respelling_a_name_that_stays_is_not_a_change" \
  'return (f["path"], f["rule"], re.sub(r"[\s_.-]", "", f["match"]).lower())' 'return (f["path"], f["rule"], f["match"])'

arm "a removed switch-off is counted" crypto_inventory.py \
  "$T::test_diff_reports_a_switch_off_that_was_removed" \
  '"switch_offs_removed": sum((b_off - a_off).values()),' '"switch_offs_removed": 0,'

arm "only a switched-off classical name is hardening" crypto_inventory.py \
  "$T::test_diff_reports_a_switch_off_that_was_removed" \
  'return f["status"] == SWITCHED_OFF and f.get("of") in NEEDS_MIGRATION' 'return f["status"] == SWITCHED_OFF'

arm "a file the scan stopped reading is listed" crypto_inventory.py \
  "$T::test_diff_lists_a_file_the_scan_stopped_reading_even_with_no_finding_in_it" \
  'and before["files"].get(path) in ("source", "docs")]' 'and False]'

arm "an unreadable directory under an exclude is excluded" crypto_inventory.py \
  "$T::test_an_unreadable_directory_under_an_exclude_is_excluded_not_a_read_failure" \
  'if pattern is None:' 'if True:'

arm "the name of a Node group setting is not a use" crypto_inventory.py \
  "$T::test_rule_stays_silent" \
  'ECDHE?(?!Parameters|_CURVE|Curve)|Ecdh(?!Curve))|"' 'ECDHE?(?!Parameters)|Ecdh)|"'

arm "a symlinked directory is counted and not followed" crypto_inventory.py \
  "$T::test_scan_does_not_follow_a_symlinked_directory" \
  'elif os.path.islink(os.path.join(dirpath, d)):' 'elif False:'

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
  'if rel == prefix or rel.startswith(prefix + "/"):' 'if rel == prefix:'

arm "an unreadable directory is counted" crypto_inventory.py \
  "$T::test_scan_counts_a_directory_it_could_not_open" \
  'followlinks=False, onerror=unreadable_directory):' 'followlinks=False, onerror=None):'

arm "a commit's files under a skipped directory are not read" crypto_inventory.py \
  "$T::test_scan_blobs_reads_only_what_the_rules_let_through" \
  'elif any(part in SKIP_DIRS for part in rel.split("/")[:-1]):' 'elif False:'

arm "scanning nothing is not a clean result" crypto_inventory.py \
  "$T::test_cli_scan_exits_3_when_nothing_was_scanned" \
  'if inv["files_scanned"] == 0:' 'if False:'

arm "the diff reports what was introduced" crypto_inventory.py \
  "$T::test_diff_counts_resolved_introduced_remaining_and_protections" \
  'introduced = a_need - b_need' 'introduced = Counter()'

arm "docs do not count as introduced" crypto_inventory.py \
  "$T::test_diff_ignores_findings_in_docs" \
  'if f["surface"] == "source" and wanted(f) and' 'if wanted(f) and'

arm "the diff says what became of a resolved finding's file" crypto_inventory.py \
  "$T::test_diff_says_what_became_of_the_file_a_finding_left" \
  'row["now"] = after["files"].get(row["path"], "absent")' 'row["now"] = "source"'

arm "a directory that could not be opened is reported" crypto_inventory.py \
  "$T::test_diff_reports_a_directory_that_could_not_be_opened" \
  'if closed:' 'if False:'

arm "a file newly too large to read is reported" crypto_inventory.py \
  "$T::test_diff_reports_a_file_that_is_newly_too_large_to_read" \
  'if state == "too-large" and before["files"].get(path) != "too-large")' 'if False)'

arm "the diff exits 1 when a protection is removed" crypto_inventory.py \
  "$T::test_cli_diff_exit_codes" \
  'if c["introduced"] or c["protections_removed"] or c["switch_offs_removed"]:' 'if c["introduced"]:'

arm "a file that only became readable is not compared" crypto_inventory.py \
  "$T::test_diff_does_not_count_names_in_a_file_that_only_became_readable" \
  'and wanted(f) and f["path"] not in not_comparable:' 'and wanted(f):'

arm "a file that only became readable blocks the comparison" crypto_inventory.py \
  "$T::test_diff_does_not_count_names_in_a_file_that_only_became_readable" \
  'if c["files_newly_read"]:' 'if False:'

arm "inventories with different size limits are not compared" crypto_inventory.py \
  "$T::test_diff_refuses_inventories_taken_with_different_size_limits" \
  'if before["max_bytes"] != after["max_bytes"]:' 'if False:'

arm "the diff exits 3 when the comparison is incomplete" crypto_inventory.py \
  "$T::test_cli_diff_exits_3_when_the_comparison_is_incomplete" \
  'return 3 if gaps else 0' 'return 0'

arm "inventories with different excludes are not compared" crypto_inventory.py \
  "$T::test_diff_refuses_inventories_taken_with_different_excludes" \
  'if before.get("excludes", []) != after.get("excludes", []):' 'if False:'

arm "a scanner failure is exit 2" crypto_inventory.py \
  "$T::test_a_failure_of_the_tool_is_exit_2_never_an_answer" \
  'except Exception as exc:  # noqa: BLE001' 'except ZeroDivisionError as exc:  # noqa: BLE001'

# --- the probe -------------------------------------------------------------
T=test_tls_probe.py

arm "a classical group fails the probe" tls_probe.py \
  "$T::test_classify_verdict" \
  'if not pq:' 'if False:'

arm "a pre-1.3 protocol fails the probe" tls_probe.py \
  "$T::test_classify_verdict" \
  'if protocol != "TLSv1.3":' 'if False:'

arm "TLS 1.2 with no group named still fails" tls_probe.py \
  "$T::test_classify_verdict" \
  'if protocol != "TLSv1.3":' 'if group and protocol != "TLSv1.3":'

arm "only an https URL is a target" tls_probe.py \
  "$T::test_parse_target_refuses_what_it_does_not_understand" \
  'if url.scheme.lower() != "https":' 'if False:'

arm "a port is digits only" tls_probe.py \
  "$T::test_parse_target_refuses_what_it_does_not_understand" \
  'if not re.fullmatch(r"[0-9]{1,5}", digits):       # int() would accept "4_43" and " 443"' 'if False:'

arm "brackets must close" tls_probe.py \
  "$T::test_parse_target_refuses_what_it_does_not_understand" \
  'if not bracket or (rest and not rest.startswith(":")):' 'if rest and not rest.startswith(":"):'

arm "one post-quantum certificate ends the classical-chain note" tls_probe.py \
  "$T::test_classify_notes_where_a_p256_key_sits_in_the_chain" \
  'if chain and all(c.get("key_algorithm")' 'if chain and any(c.get("key_algorithm")'

arm "an Ed25519 or RSA-PSS certificate is classical" tls_probe.py \
  "$T::test_classify_notes_where_a_p256_key_sits_in_the_chain" \
  'and not _PQ_CERT_KEY.search(c["key_algorithm"]) for c in chain):' 'in ("rsaEncryption", "id-ecPublicKey") for c in chain):'

arm "port 0 in a URL is refused" tls_probe.py \
  "$T::test_parse_target_refuses_what_it_does_not_understand" \
  '443 if url.port is None else url.port' 'url.port or 443'

arm "a connection the server refused is not a verdict" tls_probe.py \
  "$T::test_probe_gives_no_verdict_when_the_server_ended_the_connection_with_an_error" \
  'if rejected:' 'if False:'

arm "an alert counts even when s_client exits 0" tls_probe.py \
  "$T::test_probe_gives_no_verdict_when_the_server_ended_the_connection_with_an_error" \
  'if alert or returncode not in (0, None):' 'if returncode not in (0, None):'

arm "an unverified certificate is noted" tls_probe.py \
  "$T::test_probe_passes_on_a_hybrid_handshake_and_reads_the_chain" \
  'if "Verify return code: 0 (ok)" not in stdout:' 'if False:'

arm "saved output gets the same judgement as a live probe" tls_probe.py \
  "$T::test_cli_parse_gives_saved_output_the_same_judgement_as_a_live_probe" \
  '**judge(text, "", None, [])}' '"handshake": parse_handshake(text), **classify(parse_handshake(text), [])}'

arm "no verdict from a client that cannot ask" tls_probe.py \
  "$T::test_probe_refuses_a_verdict_when_the_client_cannot_offer_a_pq_group" \
  'if not groups:' 'if False:'

arm "the probe offers every post-quantum group" tls_probe.py \
  "$T::test_probe_offers_every_post_quantum_group_the_client_has" \
  '*sni, "-groups", result["offered"],' '*sni,'

arm "a refused handshake has no protocol" tls_probe.py \
  "$T::test_a_handshake_that_did_not_complete_has_no_protocol" \
  'if re.search(r"^New, \(NONE\)", text, re.M):' 'if False:'

arm "the session block's protocol line is read" tls_probe.py \
  "$T::test_parse_handshake_reads_the_indented_protocol_line_of_the_session_block" \
  'first(r"^[ \t]*Protocol\s*:\s*(\S+)") or first' 'first(r"^Protocol\s*:\s*(\S+)") or first'

arm "an IPv6 target keeps its brackets" tls_probe.py \
  "$T::test_probe_connects_to_an_ipv6_address_without_a_server_name" \
  'connect = f"[{host}]:{port}" if ":" in host else f"{host}:{port}"' 'connect = f"{host}:{port}"'

arm "handshake output that is not UTF-8 is survived" tls_probe.py \
  "$T::test_probe_survives_output_that_is_not_utf8" \
  'stderr=subprocess.PIPE, text=True, errors="replace")' 'stderr=subprocess.PIPE, text=True)'

arm "certificate text that is not UTF-8 is survived" tls_probe.py \
  "$T::test_probe_survives_output_that_is_not_utf8" \
  'capture_output=True, text=True, errors="replace", timeout=timeout)' 'capture_output=True, text=True, timeout=timeout)'

arm "a probe failure is exit 2" tls_probe.py \
  "$T::test_cli_never_answers_1_for_its_own_failure" \
  'except Exception as exc:  # noqa: BLE001' 'except ZeroDivisionError as exc:  # noqa: BLE001'

# --- the receipt -----------------------------------------------------------
T=test_migration_verify.py

arm "an introduced finding fails the receipt" migration_verify.py \
  "$T::test_git_mode_fails_a_commit_that_adds_a_classical_algorithm" \
  'if c["introduced"]:' 'if False:'

arm "a removed protection fails the receipt" migration_verify.py \
  "$T::test_decide_fails" \
  'if c["protections_removed"]:' 'if False:'

arm "a failed test command fails the receipt" migration_verify.py \
  "$T::test_git_mode_fails_when_the_projects_tests_fail" \
  'if cmd["outcome"] != "passed":' 'if False:'

arm "a test that timed out is not a failure" migration_verify.py \
  "$T::test_decide_is_unverified_when_something_was_not_checked" \
  'if cmd["outcome"] == "timed out":        # it did not finish, so it showed nothing' 'if False:'

arm "a removed switch-off means unverified until claimed" migration_verify.py \
  "$T::test_git_mode_a_removed_switch_off_is_unverified_until_claimed" \
  'if c["switch_offs_removed"] and not allow_removal:' 'if False:'

arm "a file no longer read means unverified" crypto_inventory.py \
  "$T::test_git_mode_a_file_that_turned_binary_blocks_a_pass_even_with_no_finding_in_it" \
  'if c["files_no_longer_read"]:' 'if False:'

arm "an unreadable file means unverified" crypto_inventory.py \
  "$T::test_decide_is_unverified_when_something_was_not_checked" \
  'if c["files_unreadable"]:' 'if False:'

arm "a timeout must be positive" migration_verify.py \
  "$T::test_git_mode_usage_errors" \
  'if args.timeout <= 0 or args.probe_timeout <= 0:' 'if False:'

arm "a failed probe is not live evidence" migration_verify.py \
  "$T::test_git_mode_runs_the_probe" \
  'live = bool(probes) and all(p["verdict"] == "pass" for p in probes)' 'live = any(p["verdict"] == "pass" for p in probes)'

arm "the size limit applies to the base commit too" migration_verify.py \
  "$T::test_git_mode_the_size_limit_applies_to_both_commits" \
  'before, base_oids, _ = inventory_at(top, base, excludes, args.max_bytes)' 'before, base_oids, _ = inventory_at(top, base, excludes)'

arm "the tests run in the clean checkout" migration_verify.py \
  "$T::test_the_tests_run_on_the_committed_files_not_on_what_is_in_the_working_tree" \
  'commands = [run_command(c, args.timeout, cwd, env) for c in args.test_cmd]' 'commands = [run_command(c, args.timeout) for c in args.test_cmd]'

arm "no checkout hook runs in the clean checkout" migration_verify.py \
  "$T::test_a_checkout_hook_of_the_callers_repository_does_not_run_in_the_clean_checkout" \
  'r = _git(top, *no_hooks, "worktree", "add",' 'r = _git(top, "worktree", "add",'

arm "git location variables do not reach git or the tests" migration_verify.py \
  "$T::test_git_location_variables_from_the_caller_do_not_reach_the_tool_or_the_tests" \
  'return {k: v for k, v in os.environ.items() if k not in _GIT_LOCATION_VARS}' 'return dict(os.environ)'

arm "the clean checkout is made complete" migration_verify.py \
  "$T::test_the_clean_checkout_is_complete_even_when_the_callers_is_sparse" \
  '_git(path, *no_hooks, "sparse-checkout", "disable")' 'pass'

arm "a clean checkout that stays incomplete means unverified" migration_verify.py \
  "$T::test_a_clean_checkout_that_stays_incomplete_means_unverified" \
  'gaps.append("the clean checkout does not hold every tracked file, so the tests ran "' 'str("the clean checkout does not hold every tracked file, so the tests ran "'

arm "the clean checkout gets the pinned submodules" migration_verify.py \
  "$T::test_the_tests_see_the_submodule_revision_the_head_commit_pins" \
  'if submodules:' 'if False:'

arm "a submodule that cannot be checked out means unverified" migration_verify.py \
  "$T::test_a_submodule_that_cannot_be_checked_out_means_unverified" \
  'yield path, gaps' 'yield path, []'

arm "the tests start in the same subdirectory of the checkout" migration_verify.py \
  "$T::test_git_mode_covers_the_whole_repository_from_a_subdirectory" \
  'cwd = os.path.join(tree, subdirectory)' 'cwd = tree'

arm "the original checkout is reachable only by name" migration_verify.py \
  "$T::test_a_command_can_reach_the_callers_checkout_only_by_naming_it" \
  'env = {**_environment(), "MIGRATION_VERIFY_ORIGIN": top}' 'env = _environment()'

arm "uncommitted changes are reported" migration_verify.py \
  "$T::test_git_mode_an_uncommitted_change_is_reported_and_is_not_in_the_receipt" \
  'if _git(top, "status", "--porcelain", "--untracked-files=no").stdout.strip():' 'if False:'

arm "no tests means unverified" migration_verify.py \
  "$T::test_decide_is_unverified_when_something_was_not_checked" \
  'if not commands:' 'if False:'

arm "no probe and no reason means unverified" migration_verify.py \
  "$T::test_decide_is_unverified_when_something_was_not_checked" \
  'if not probes and not no_probe:' 'if False:'

arm "an inventory that read nothing means unverified" crypto_inventory.py \
  "$T::test_git_mode_an_inventory_that_read_nothing_is_never_a_pass" \
  'if diff["coverage"][side]["files_scanned"] == 0:' 'if False:'

arm "a file the scan stopped reading means unverified" crypto_inventory.py \
  "$T::test_git_mode_a_file_the_scan_stopped_reading_never_passes" \
  'if c["resolved_file_unread"]:' 'if False:'

arm "a deleted file means unverified until claimed" migration_verify.py \
  "$T::test_git_mode_a_deleted_file_is_unverified_until_the_removal_is_claimed" \
  'if c["resolved_file_absent"] and not allow_removal:' 'if False:'

arm "a moved file never passes" migration_verify.py \
  "$T::test_git_mode_a_file_moved_where_the_scan_does_not_count_it_never_passes" \
  'if moved:' 'if False:'

arm "a bare removal means unverified until claimed" migration_verify.py \
  "$T::test_git_mode_removing_a_use_without_replacing_it_is_unverified_until_claimed" \
  'if c["resolved"] and not c["protections_added"] and not allow_removal:' 'if False:'

arm "the comparison starts from the merge base" migration_verify.py \
  "$T::test_git_mode_compares_from_the_merge_base_when_the_base_branch_moved_on" \
  'base = merge_base(top, named_base, head)' 'base = named_base'

arm "a classical name on a changed line must be claimed" migration_verify.py \
  "$T::test_git_mode_a_use_that_replaces_another_in_the_same_file_does_not_pass_unseen" \
  'if c["classical_on_changed_lines"] and not allow_kept_classical:' 'if False:'

arm "only changed lines are listed" migration_verify.py \
  "$T::test_git_mode_a_classical_name_on_an_untouched_line_is_not_listed" \
  'for f in findings if ranges is None or any(f["line"] in r for r in ranges)]' 'for f in findings]'

arm "a copy that was already there is not a move target" migration_verify.py \
  "$T::test_git_mode_a_copy_that_was_already_there_does_not_make_a_deletion_a_move" \
  'if base_oids.get(path) != oid:             # only a path this change wrote can be a move'"'"'s target' 'if True:'

arm "a moved and edited file is still a move" migration_verify.py \
  "$T::test_git_mode_a_file_moved_and_edited_is_still_recognised_as_moved" \
  'if path in renamed:' 'if False:'

arm "a new file too large to read means unverified" crypto_inventory.py \
  "$T::test_git_mode_a_new_file_too_large_to_read_means_unverified" \
  'if c["files_too_large"]:' 'if False:'

arm "a file that was too large and changed is listed" migration_verify.py \
  "$T::test_git_mode_a_file_that_was_too_large_and_then_changed_means_unverified" \
  '| set(changed_while_too_large(after, base_oids, head_oids)))' ')'

arm "a command is not held up by a background process" migration_verify.py \
  "$T::test_run_command_does_not_wait_for_a_background_process_the_command_left_behind" \
  'stdout=sink, stderr=sink, timeout=timeout,' 'stdout=subprocess.PIPE, stderr=sink, timeout=timeout,'

arm "nothing is printed when the receipt cannot be written" migration_verify.py \
  "$T::test_the_receipt_cannot_be_written_is_an_error" \
  '    if args.out:' $'    sys.stdout.write(text)\n    if args.out:'

arm "the whole repository is read from a subdirectory" migration_verify.py \
  "$T::test_git_mode_covers_the_whole_repository_from_a_subdirectory" \
  'top = toplevel()' 'top = "."'

arm "an empty test command is refused" migration_verify.py \
  "$T::test_git_mode_usage_errors" \
  'if any(not c.strip() for c in args.test_cmd):' 'if False:'

arm "a bad probe target is refused" migration_verify.py \
  "$T::test_git_mode_usage_errors" \
  'tls_probe.parse_target(target)             # a bad target is an error, not a verdict' 'pass'

arm "a verifier failure is exit 2" migration_verify.py \
  "$T::test_a_failure_of_the_tool_is_exit_2_never_a_verdict" \
  'except Exception as exc:  # noqa: BLE001' 'except ZeroDivisionError as exc:  # noqa: BLE001'

echo
if [ "$fail" -eq 0 ]; then echo "ALL ARMS PASS: each named behaviour has a test that fails without it"
else echo "MUTATION PROOF FAILED"; fi
exit "$fail"
