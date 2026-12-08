import json
import os

import pytest

import crypto_inventory as ci


# Key headers are assembled from two halves so that a secret scanner reading
# this file does not mistake a fixture for a committed private key.
RSA_KEY_HEADER = "-----BEGIN RSA " + "PRIVATE KEY-----"
EC_KEY_HEADER = "-----BEGIN EC " + "PRIVATE KEY-----"


def rules(text):
    return [(f["rule"], f["match"]) for f in ci.scan_text(text)]


def statuses(text):
    return {f["match"]: f["status"] for f in ci.scan_text(text)}


# --- what the rules find --------------------------------------------------

@pytest.mark.parametrize("text,rule,match", [
    ("key = rsa.generate_private_key(65537, 2048)", "rsa", "rsa"),
    ("use rsa::RsaPrivateKey;", "rsa", "Rsa"),
    ("ssh-rsa AAAAB3Nza", "rsa", "rsa"),
    ("KeyPairGenerator.getInstance(\"RSA\")", "rsa", "RSA"),
    ("algorithm='RS256'", "jwt-alg", "RS256"),
    ("alg: ES384", "jwt-alg", "ES384"),
    ("alg: PS512", "jwt-alg", "PS512"),
    ("ecdsa.GenerateKey(elliptic.P256(), rand.Reader)", "ecdsa", "ecdsa"),
    ("elliptic.P256()", "named-curve", "P256"),
    ("ssl_ecdh_curve prime256v1;", "named-curve", "prime256v1"),
    ("curve: secp256k1", "named-curve", "secp256k1"),
    ("ECDHE-RSA-AES256-GCM-SHA384", "ecdh", "ECDHE"),
    ("KexAlgorithms curve25519-sha256", "x25519", "curve25519"),
    ("Ed25519PrivateKey.generate()", "eddsa", "Ed25519"),
    ("alg: EdDSA", "eddsa", "EdDSA"),
    ("diffie-hellman-group14-sha256", "finite-field-dh", "diffie-hellman-group14"),
    ("ssl_dhparam ffdhe2048.pem", "finite-field-dh", "ffdhe2048"),
    ("import \"crypto/dsa\"", "dsa", "dsa"),
    ("HostKeyAlgorithms ssh-dss", "dsa", "ssh-dss"),
    (EC_KEY_HEADER, "private-key-block", EC_KEY_HEADER),
    ("ssl_protocols TLSv1.1;", "legacy-tls", "TLSv1.1"),
    ("ssl_protocols TLSv1;", "legacy-tls", "TLSv1"),
    ("MinVersion: tls.VersionTLS10", "legacy-tls", "VersionTLS10"),
    ("options SSLv3", "legacy-tls", "SSLv3"),
    ("minVersion: 'TLSv1.2'", "tls-1.2", "TLSv1.2"),
    ("MinVersion: tls.VersionTLS12", "tls-1.2", "VersionTLS12"),
    ("groups X25519MLKEM768", "hybrid-tls-group", "X25519MLKEM768"),
    ("KexAlgorithms mlkem768x25519-sha256", "hybrid-ssh-kex", "mlkem768x25519-sha256"),
    ("sntrup761x25519-sha512@openssh.com", "hybrid-ssh-kex", "sntrup761x25519-sha512@openssh.com"),
    ("HostKeyAlgorithms ssh-mldsa44-ed25519", "hybrid-ssh-signature", "ssh-mldsa44-ed25519"),
    ("kem = ML-KEM-768", "ml-kem", "ML-KEM-768"),
    ("sig = ML_DSA_65", "ml-dsa", "ML_DSA_65"),
    ("SLH-DSA-SHA2-128s", "slh-dsa", "SLH-DSA"),
    ("FN-DSA-512", "fn-dsa", "FN-DSA"),
])
def test_rule_finds(text, rule, match):
    assert (rule, match) in rules(text)


@pytest.mark.parametrize("text", [
    "the universal persa ERSA dataset",       # rsa inside other words
    "ssl_protocols TLSv1.3;",                 # the current protocol is not a finding
    "MinVersion: tls.VersionTLS13",
    "tls13 TLS13",
    "cipher AES-256-GCM with SHA-384",        # symmetric and hash names
    "width: 256px; height: 384px",
    "address 10.0.0.1",
])
def test_rule_stays_silent(text):
    assert rules(text) == []


# --- longer names win over the names they contain -------------------------

def test_hybrid_group_is_not_also_a_curve_or_x25519():
    assert rules("SecP256r1MLKEM768") == [("hybrid-tls-group", "SecP256r1MLKEM768")]
    assert rules("X25519MLKEM768") == [("hybrid-tls-group", "X25519MLKEM768")]


def test_ecdsa_eddsa_and_ml_dsa_are_not_also_dsa():
    found = rules("ECDSA EdDSA ML-DSA-65 SLH-DSA FN-DSA")
    assert not any(rule == "dsa" for rule, _ in found)


def test_private_key_header_is_one_finding_and_not_also_rsa():
    assert rules(RSA_KEY_HEADER) == [
        ("private-key-block", RSA_KEY_HEADER)]


def test_a_mixed_line_keeps_each_status():
    got = statuses("groups X25519MLKEM768:X25519:P-256")
    assert got == {"X25519MLKEM768": "hybrid", "X25519": "quantum-vulnerable",
                   "P-256": "quantum-vulnerable"}


def test_every_status_is_one_the_diff_knows():
    known = set(ci.NEEDS_MIGRATION) | set(ci.PROTECTED)
    assert {status for _, _, _, status, _ in ci.RULES} <= known


# --- scanning a tree -------------------------------------------------------

def make_tree(root, files):
    for rel, content in files.items():
        path = os.path.join(root, rel)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        mode = "wb" if isinstance(content, bytes) else "w"
        with open(path, mode) as fh:
            fh.write(content)


def test_scan_reports_relative_paths_lines_and_surface(tmp_path):
    make_tree(tmp_path, {"app/auth.py": "x = 1\nalg = 'RS256'\n", "README.md": "We use RSA.\n"})
    inv = ci.scan_tree(str(tmp_path))
    assert inv["schema"] == ci.SCHEMA and inv["files_scanned"] == 2
    by_path = {f["path"]: f for f in inv["findings"]}
    assert by_path["app/auth.py"]["line"] == 2 and by_path["app/auth.py"]["surface"] == "source"
    assert by_path["README.md"]["surface"] == "docs"
    assert inv["summary"] == {"source": {"quantum-vulnerable": 1}, "docs": 1}


def test_scan_never_records_the_rest_of_the_line(tmp_path):
    make_tree(tmp_path, {"cfg.env": "JWT_ALG=RS256 JWT_SECRET=hunter2-do-not-leak\n"})
    blob = json.dumps(ci.scan_tree(str(tmp_path)))
    assert "RS256" in blob and "hunter2" not in blob and str(tmp_path) not in blob


def test_scan_skips_and_counts_what_it_did_not_read(tmp_path):
    make_tree(tmp_path, {
        "src/a.go": "import \"crypto/rsa\"\n",
        "node_modules/x/index.js": "RSA\n",
        "package-lock.json": "node-rsa RSA\n",
        "blob.bin": b"\x00\x01RSA\x00",
        "big.txt": "RSA " * 400,
    })
    os.symlink(os.path.join(tmp_path, "src", "a.go"), os.path.join(tmp_path, "link.go"))
    inv = ci.scan_tree(str(tmp_path), max_bytes=1000)
    assert [f["path"] for f in inv["findings"]] == ["src/a.go"]
    assert inv["files_skipped"] == {"binary": 1, "excluded-directory": 1, "lockfile": 1,
                                    "symlink": 1, "too-large": 1}


def test_scan_excludes_by_pattern_and_records_the_patterns(tmp_path):
    make_tree(tmp_path, {"src/a.py": "RS256\n", "tests/fixtures/keys.py": "RS256\n"})
    inv = ci.scan_tree(str(tmp_path), excludes=("tests/*",))
    assert [f["path"] for f in inv["findings"]] == ["src/a.py"]
    assert inv["excludes"] == ["tests/*"] and inv["files_skipped"] == {"excluded-by-pattern": 1}
    assert ci.scan_tree(str(tmp_path))["excludes"] == []


def test_diff_refuses_inventories_taken_with_different_excludes(tmp_path):
    make_tree(tmp_path, {"src/a.py": "RS256\n", "tests/t.py": "RS256\n"})
    narrow, wide = ci.scan_tree(str(tmp_path), excludes=("tests/*",)), ci.scan_tree(str(tmp_path))
    with pytest.raises(ValueError, match="different excludes"):
        ci.diff_inventories(wide, narrow)


def test_scan_is_deterministic(tmp_path):
    make_tree(tmp_path, {"b.py": "ES256 RS256\n", "a.py": "ECDSA\nRSA\n"})
    first, second = ci.scan_tree(str(tmp_path)), ci.scan_tree(str(tmp_path))
    assert first == second
    assert [(f["path"], f["line"], f["col"]) for f in first["findings"]] == [
        ("a.py", 1, 1), ("a.py", 2, 1), ("b.py", 1, 1), ("b.py", 1, 7)]


def test_cli_scan_exits_3_when_nothing_was_scanned(tmp_path, capsys):
    assert ci.main(["scan", str(tmp_path)]) == 3
    assert "no file was scanned" in capsys.readouterr().err


def test_cli_scan_exits_0_on_a_clean_tree_and_2_on_a_missing_root(tmp_path, capsys):
    make_tree(tmp_path, {"main.py": "print('hello')\n"})
    assert ci.main(["scan", str(tmp_path)]) == 0
    assert json.loads(capsys.readouterr().out)["findings"] == []
    assert ci.main(["scan", str(tmp_path / "missing")]) == 2


def test_cli_scan_writes_the_inventory_to_a_file(tmp_path):
    make_tree(tmp_path / "proj", {"main.py": "RS256\n"})
    out = tmp_path / "inv.json"
    assert ci.main(["scan", str(tmp_path / "proj"), "--out", str(out)]) == 0
    assert json.loads(out.read_text())["files_scanned"] == 1


# --- comparing two inventories --------------------------------------------

def inventory(tmp_path, name, files):
    root = tmp_path / name
    make_tree(root, files)
    return ci.scan_tree(str(root))


def test_diff_counts_resolved_introduced_remaining_and_protections(tmp_path):
    before = inventory(tmp_path, "b", {"tls.conf": "groups X25519:P-256\n", "jwt.py": "RS256\n"})
    after = inventory(tmp_path, "a", {"tls.conf": "groups X25519MLKEM768:X25519\n",
                                       "jwt.py": "RS256\n", "new.py": "ES256\n"})
    d = ci.diff_inventories(before, after)
    assert d["counts"] == {"introduced": 1, "resolved": 1, "remaining": 2,
                           "protections_added": 1, "protections_removed": 0}
    assert d["introduced"] == [{"path": "new.py", "rule": "jwt-alg", "match": "ES256", "count": 1}]
    assert d["resolved"] == [{"path": "tls.conf", "rule": "named-curve", "match": "P-256", "count": 1}]


def test_diff_is_a_multiset_so_a_second_use_in_the_same_file_counts(tmp_path):
    before = inventory(tmp_path, "b", {"x.py": "RS256\n"})
    after = inventory(tmp_path, "a", {"x.py": "RS256\nRS256\n"})
    assert ci.diff_inventories(before, after)["counts"]["introduced"] == 1


def test_diff_reports_a_removed_protection(tmp_path):
    before = inventory(tmp_path, "b", {"tls.conf": "groups X25519MLKEM768\n"})
    after = inventory(tmp_path, "a", {"tls.conf": "groups\n"})
    d = ci.diff_inventories(before, after)
    assert d["counts"]["protections_removed"] == 1 and d["counts"]["introduced"] == 0


def test_diff_ignores_findings_in_docs(tmp_path):
    before = inventory(tmp_path, "b", {"README.md": "plain\n", "x.py": "pass\n"})
    after = inventory(tmp_path, "a", {"README.md": "We migrated off RSA and RS256.\n", "x.py": "pass\n"})
    assert ci.diff_inventories(before, after)["counts"]["introduced"] == 0


def test_diff_treats_a_renamed_file_as_introduced(tmp_path):
    before = inventory(tmp_path, "b", {"old.py": "RS256\n"})
    after = inventory(tmp_path, "a", {"new.py": "RS256\n"})
    c = ci.diff_inventories(before, after)["counts"]
    assert (c["introduced"], c["resolved"]) == (1, 1)


def test_diff_refuses_something_that_is_not_an_inventory(tmp_path):
    good = inventory(tmp_path, "g", {"x.py": "pass\n"})
    with pytest.raises(ValueError):
        ci.diff_inventories({"findings": []}, good)


def test_cli_diff_exit_codes(tmp_path, capsys):
    clean = tmp_path / "clean.json"
    dirty = tmp_path / "dirty.json"
    clean.write_text(json.dumps(inventory(tmp_path, "c", {"x.py": "pass\n"})))
    dirty.write_text(json.dumps(inventory(tmp_path, "d", {"x.py": "RS256\n"})))
    assert ci.main(["diff", str(dirty), str(clean)]) == 0     # resolved
    assert ci.main(["diff", str(clean), str(dirty)]) == 1     # introduced
    assert ci.main(["diff", str(clean), str(tmp_path / "missing.json")]) == 2
    capsys.readouterr()


def test_cli_rules_lists_every_rule(capsys):
    assert ci.main(["rules"]) == 0
    assert [r["rule"] for r in json.loads(capsys.readouterr().out)] == [r[0] for r in ci.RULES]
