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
# Everything below deletes under $TMP. If the scratch directory could not be
# made, stop: with TMP empty, "$TMP/s" would be "/s".
TMP="$(mktemp -d)" || { echo "FAIL  could not create a scratch directory"; exit 2; }
case "$TMP" in
  /?*) [ -d "$TMP" ] || { echo "FAIL  the scratch directory does not exist: $TMP"; exit 2; } ;;
  *) echo "FAIL  not an absolute scratch directory: '$TMP'"; exit 2 ;;
esac
trap 'rm -rf "${TMP:?}"' EXIT
fail=0

stage() {
  rm -rf "${TMP:?}/s"; cp -R "$SKILL" "${TMP:?}/s"
  rm -rf "${TMP:?}/s/tests/__pycache__" "${TMP:?}/s/scripts/__pycache__"
}

sane() {
  mkdir -p "$TMP/probe" && printf 'alg = "RS256"\n' > "$TMP/probe/app.py"
  ( cd "$TMP/s/scripts" && python3 -c "import crypto_inventory, tls_probe, inventory_delta" ) >/dev/null 2>&1 || return 1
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
  'else "nested-repository" if os.path.lexists(os.path.join(full, ".git")) else None)' 'else None)'

arm "respelling a name is not a change" crypto_inventory.py \
  "$T::test_compare_respelling_a_name_that_stays_is_not_a_change" \
  'return (f["path"], f["rule"], re.sub(r"[\s_.-]", "", f["match"]).lower())' 'return (f["path"], f["rule"], f["match"])'

arm "only a refusal of a classical name is tracked as one" crypto_inventory.py \
  "$T::test_compare_reports_switch_offs_that_came_and_went" \
  'return f["status"] == SWITCHED_OFF and f.get("of") in NEEDS_MIGRATION' 'return f["status"] == SWITCHED_OFF'

arm "an unreadable directory under an exclude is excluded" crypto_inventory.py \
  "$T::test_an_unreadable_directory_under_an_exclude_is_excluded_not_a_read_failure" \
  'if pattern is None:' 'if True:'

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

arm "docs do not count as introduced" crypto_inventory.py \
  "$T::test_compare_ignores_names_in_prose_in_both_directions" \
  'if f["surface"] == "source" and wanted(f) and' 'if wanted(f) and'

arm "inventories with different size limits are not compared" crypto_inventory.py \
  "$T::test_compare_refuses_what_it_cannot_compare" \
  'if before["max_bytes"] != after["max_bytes"]:' 'if False:'

arm "inventories with different excludes are not compared" crypto_inventory.py \
  "$T::test_compare_refuses_what_it_cannot_compare" \
  'if before.get("excludes", []) != after.get("excludes", []):' 'if False:'

arm "a scanner failure is exit 2" crypto_inventory.py \
  "$T::test_a_failure_of_the_tool_is_exit_2_never_an_answer" \
  'except Exception as exc:  # noqa: BLE001' 'except ZeroDivisionError as exc:  # noqa: BLE001'

arm "a classical name added is reported" crypto_inventory.py \
  "$T::test_compare_sorts_added_removed_and_remaining_names" \
  '"classical_added": rows(a_classical - b_classical),' '"classical_added": rows(Counter()),'

arm "a file read on one side only is left out" crypto_inventory.py \
  "$T::test_compare_leaves_out_a_file_read_on_one_side_only" \
  'if "unreadable" not in (b, a) and (b in _READ) != (a in _READ):' 'if False:'

arm "an unreadable file names every side it could not be read on" crypto_inventory.py \
  "$T::test_compare_names_every_side_a_file_could_not_be_read_on" \
  'if files.get(path) == "unreadable"]' 'if files.get(path) == "unreadable"][:1]'

arm "names in a file that is left out are not scored" crypto_inventory.py \
  "$T::test_compare_leaves_out_a_file_read_on_one_side_only" \
  'if f["surface"] == "source" and wanted(f) and path not in skip:' 'if f["surface"] == "source" and wanted(f):'

arm "a name that left with its file is for a reader" crypto_inventory.py \
  "$T::test_compare_a_name_that_left_with_its_file_is_for_a_reader" \
  'with_file = Counter({key: n for key, n in (gone + protection_gone).items() if key[0] not in af})' 'with_file = Counter()'

arm "a renamed file is compared with itself when told" crypto_inventory.py \
  "$T::test_compare_a_renamed_file_is_compared_with_itself_when_the_caller_says_so" \
  'renamed = dict(renamed or {})' 'renamed = {}'

arm "a refusal that is gone is for a reader" crypto_inventory.py \
  "$T::test_compare_reports_switch_offs_that_came_and_went" \
  '"switch_offs_removed": rows(b_refused - a_refused),' '"switch_offs_removed": rows(Counter()),'

arm "a new refusal is for a reader" crypto_inventory.py \
  "$T::test_compare_reports_switch_offs_that_came_and_went" \
  '"switch_offs_added": rows(a_refused - b_refused),' '"switch_offs_added": rows(Counter()),'

arm "a directory that could not be opened is for a reader" crypto_inventory.py \
  "$T::test_compare_reports_a_directory_that_could_not_be_opened" \
  'for n in [(inv.get("files_skipped") or {}).get("unreadable-directory", 0)] if n]' 'for n in [0] if n]'

arm "a deny list ends at a closing bracket" crypto_inventory.py \
  "$T::test_rule_finds" \
  '(?=$|[\"'"'"';)\]}]|' '(?=$|[\"'"'"';)]|'

arm "a lone hyphen switches off a finite-field group and not an option" crypto_inventory.py "$OFF" \
  'or m.group(0).lower().startswith("ffdhe")        # a group; "-dhparam" is an option' 'or False'

arm "the without prefix switches a name off" crypto_inventory.py "$OFF" \
  '(?:no|disabled?|without)[_-]$' '(?:no|disabled?)[_-]$'

arm "the disable prefix switches a name off" crypto_inventory.py "$OFF" \
  '(?:no|disabled?|without)[_-]$' '(?:no|without)[_-]$'

arm "a protection that left with its file is for a reader" crypto_inventory.py \
  "$T::test_compare_a_protection_that_left_with_its_file_is_for_a_reader_too" \
  '"protections_removed": rows(protection_gone - with_file),' '"protections_removed": rows(protection_gone),'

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
  'if alert or returncode != 0:' 'if returncode != 0:'

arm "an unverified certificate is noted" tls_probe.py \
  "$T::test_probe_passes_on_a_hybrid_handshake_and_reads_the_chain" \
  'if "Verify return code: 0 (ok)" not in stdout:' 'if False:'

arm "the wait for a refusal starts when the handshake is done" tls_probe.py \
  "$T::test_the_wait_for_a_refusal_starts_when_the_handshake_is_done" \
  'if through_at is None and _HANDSHAKE_DONE.search("".join(out)):' 'if through_at is None:'

arm "the wait for a refusal takes at most half the time allowed" tls_probe.py \
  "$T::test_a_short_timeout_still_answers_for_a_healthy_endpoint" \
  'linger = min(linger, timeout / 2)' 'linger = linger'

arm "a probe that runs out of time gets no verdict" tls_probe.py \
  "$T::test_a_probe_that_runs_out_of_time_gets_no_verdict" \
  'if now >= deadline:' 'if False:'

arm "the result names the program and not its path" tls_probe.py \
  "$T::test_the_result_never_carries_the_path_the_openssl_was_started_from" \
  'name = os.path.basename(openssl) or "openssl"' 'name = openssl'

arm "a certificate that could not be decoded is noted" tls_probe.py \
  "$T::test_a_certificate_that_cannot_be_decoded_keeps_its_place_and_is_noted" \
  'if unread:' 'if False:'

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

# --- the report on a change -------------------------------------------------
T=test_inventory_delta.py

arm "a classical name added is WORSE" crypto_inventory.py \
  "$T::test_worse_when_a_classical_name_is_added" \
  'if comparison["worse"]["classical_added"] or comparison["worse"]["protections_removed"]:' \
  'if comparison["worse"]["protections_removed"]:'

arm "a protection gone is WORSE" crypto_inventory.py \
  "$T::test_worse_when_a_protection_is_gone" \
  'protection_gone = b_protected - a_protected' 'protection_gone = Counter()'

arm "something for a reader is REVIEW, not CLEAN" crypto_inventory.py \
  "$T::test_review_when_a_classical_name_sits_on_a_changed_line" \
  'return "REVIEW" if review_items(comparison) else "CLEAN"' 'return "CLEAN"'

arm "only changed lines are listed" inventory_delta.py \
  "$T::test_a_classical_name_on_an_untouched_line_is_not_listed" \
  'for f in findings if ranges is None or any(f["line"] in r for r in ranges)]' 'for f in findings]'

arm "a file that cannot be compared is not listed line by line too" inventory_delta.py \
  "$T::test_a_file_that_only_became_readable_is_not_compared" \
  '                and f["path"] not in skip:' '                and True:'

arm "a renamed file is compared with itself" inventory_delta.py \
  "$T::test_a_renamed_file_is_compared_with_itself" \
  'if before["files"].get(old) == "source" and after["files"].get(new) == "source"}' 'if False}'

arm "an exclude comes before every other reason in a commit" crypto_inventory.py \
  "$T::test_an_exclude_covers_a_lockfile_a_link_and_a_skipped_directory_too" \
  $'        if inv.excluded(rel):\n            inv.skip(rel, "excluded-by-pattern")           # before' \
  $'        if False:\n            inv.skip(rel, "excluded-by-pattern")           # before'

arm "without file contents only exact renames are looked for" inventory_delta.py \
  "$T::test_a_partial_clone_with_a_file_deleted_and_another_added_still_gets_a_report" \
  'r, similar = _git(top, "diff", "--name-status", "-M100%", "-z", base, head), False' 'similar = False'

arm "the comparison starts from the merge base" inventory_delta.py \
  "$T::test_compares_from_the_merge_base_when_the_base_branch_moved_on" \
  'base = merge_base(top, named_base, head)' 'base = named_base'

arm "a git replacement does not stand in for a commit" inventory_delta.py \
  "$T::test_a_git_replacement_does_not_stand_in_for_the_commit_named" \
  'env.update(GIT_NO_REPLACE_OBJECTS="1", GIT_NO_LAZY_FETCH="1")' 'env.update(GIT_NO_LAZY_FETCH="1")'

arm "a partial clone is not made to fetch" inventory_delta.py \
  "$T::test_a_partial_clone_is_not_made_to_fetch" \
  'env.update(GIT_NO_REPLACE_OBJECTS="1", GIT_NO_LAZY_FETCH="1")' 'env.update(GIT_NO_REPLACE_OBJECTS="1")'

arm "a file written where the scan does not read is listed" inventory_delta.py \
  "$T::test_anything_written_where_the_scan_does_not_read_is_listed" \
  'return [{"path": path, "state": state} for path, state in sorted(after["files"].items())' 'return [{"path": path, "state": state} for path, state in []'

arm "an unread file this change did not touch is not listed" inventory_delta.py \
  "$T::test_an_unread_file_this_change_did_not_touch_is_not_listed" \
  'and identity(base_oids, base_modes, path) != identity(head_oids, head_modes, path)]' 'and True]'

arm "a change of file mode alone counts as a change" inventory_delta.py \
  "$T::test_a_change_of_file_mode_alone_counts_as_a_change" \
  'return oids.get(path), modes.get(path)' 'return oids.get(path)'

arm "a path the caller excluded is not listed as unread" inventory_delta.py \
  "$T::test_a_file_moved_away_is_a_name_that_left_with_its_file" \
  'if state not in _READ and state != "excluded-by-pattern"' 'if state not in _READ'

arm "paths that differ in bytes that are not UTF-8 stay apart" inventory_delta.py \
  "$T::test_two_paths_that_differ_only_in_bytes_that_are_not_utf8_stay_two_files" \
  'entries.append((path.decode("utf-8", errors="surrogateescape"),' 'entries.append((path.decode("utf-8", errors="replace"),'

arm "a repository setting does not merge hunks" inventory_delta.py \
  "$T::test_a_repository_setting_cannot_turn_an_unchanged_line_into_a_changed_one" \
  '"-U0", "--inter-hunk-context=0", "--no-color"' '"-U0", "--no-color"'

arm "git location variables do not reach git" inventory_delta.py \
  "$T::test_git_location_variables_from_the_caller_do_not_reach_git" \
  'env = {k: v for k, v in os.environ.items() if k not in _GIT_LOCATION_VARS}' 'env = dict(os.environ)'

arm "the whole repository is read from a subdirectory" inventory_delta.py \
  "$T::test_covers_the_whole_repository_from_a_subdirectory" \
  'top = toplevel()' 'top = "."'

arm "the size limit applies to the base commit too" inventory_delta.py \
  "$T::test_a_file_that_only_became_readable_is_not_compared" \
  'before, base_oids, base_modes = inventory_at(top, base, excludes, args.max_bytes)' 'before, base_oids, base_modes = inventory_at(top, base, excludes)'

arm "nothing is printed when the report cannot be written" inventory_delta.py \
  "$T::test_nothing_reads_as_a_result_when_the_report_cannot_be_written" \
  '    if args.out:' $'    sys.stdout.write(text)\n    if args.out:'

arm "a reader that went away is exit 2" inventory_delta.py \
  "$T::test_a_reader_that_went_away_is_exit_2_with_no_result_line" \
  '    except BrokenPipeError:' '    except ZeroDivisionError:'

arm "a failure of the delta tool is exit 2" inventory_delta.py \
  "$T::test_a_failure_of_the_tool_is_exit_2_never_a_result" \
  'except Exception as exc:  # noqa: BLE001' 'except ZeroDivisionError as exc:  # noqa: BLE001'

arm "an inventory that read nothing is reported" crypto_inventory.py \
  "$T::test_an_inventory_that_read_nothing_is_reported" \
  'if inv["files_scanned"] == 0]' 'if False]'

echo
if [ "$fail" -eq 0 ]; then echo "ALL ARMS PASS: each named behaviour has a test that fails without it"
else echo "MUTATION PROOF FAILED"; fi
exit "$fail"
