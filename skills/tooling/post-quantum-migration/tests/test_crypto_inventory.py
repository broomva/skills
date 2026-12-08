import json
import os
import subprocess
import sys

import pytest

import crypto_inventory as ci


# Key headers are assembled from two halves so that a secret scanner reading
# this file does not mistake a fixture for a committed private key.
RSA_KEY_HEADER = "-----BEGIN RSA " + "PRIVATE KEY-----"
EC_KEY_HEADER = "-----BEGIN EC " + "PRIVATE KEY-----"


def rules(text):
    """Every name a text holds, as (rule, match)."""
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
    # a header that does not name the key's type is a lead too
    ("-----BEGIN " + "PRIVATE KEY-----", "private-key-block", "-----BEGIN " + "PRIVATE KEY-----"),
    ("-----BEGIN ENCRYPTED " + "PRIVATE KEY-----", "private-key-block", "-----BEGIN ENCRYPTED " + "PRIVATE KEY-----"),
    ("-----BEGIN OPENSSH " + "PRIVATE KEY-----", "private-key-block", "-----BEGIN OPENSSH " + "PRIVATE KEY-----"),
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
    ("sig = fn_dsa_512", "fn-dsa", "fn_dsa"),
    # names as real code spells them: after a lower-case letter, or in upper case
    ("ec.generate_private_key(ec.SECP256R1())", "named-curve", "SECP256R1"),
    ("ec.SECP384R1()", "named-curve", "SECP384R1"),
    ("CurvePreferences: []tls.CurveID{tls.CurveP256}", "named-curve", "P256"),
    ("curve brainpoolP256r1", "named-curve", "brainpoolP256r1"),
    ('Signature.getInstance("SHA256withRSA")', "rsa", "RSA"),
    ('Signature.getInstance("SHA256withECDSA")', "ecdsa", "ECDSA"),
    ("x509.SHA256WithRSA", "rsa", "RSA"),
    ("ssh.KeyAlgoRSA", "rsa", "RSA"),
    ("ssh.KeyAlgoED25519", "eddsa", "ED25519"),
    ("jwt.SigningMethodRS256", "jwt-alg", "RS256"),
    ("alg: ES256K", "jwt-alg", "ES256K"),
    ('KeyPairGenerator.getInstance("EC")', "key-family-name", 'getInstance("EC"'),
    ("KeyAgreement.getInstance('DH')", "key-family-name", "getInstance('DH'"),
    ("openssl genpkey -algorithm EC -out k.pem", "key-family-name", "-algorithm EC"),
    ('{"kty": "EC", "crv": "P-256"}', "key-family-name", '"kty": "EC'),
    ("kty: EC", "key-family-name", "kty: EC"),
    ('KeyPairGenerator.getInstance("XDH")', "key-family-name", 'getInstance("XDH"'),
    ("openssl genpkey -algorithm ec", "key-family-name", "-algorithm ec"),
    ('KeyFactory.getInstance("ec")', "key-family-name", 'getInstance("ec"'),
    ('"private_key_type" => OPENSSL_KEYTYPE_EC', "key-family-name", "KEYTYPE_EC"),
    ("TLS_VERSION_1_2", "tls-1.2", "TLS_VERSION_1_2"),
    ("MIN_TLS_VERSION=1.2", "tls-1.2", "TLS_VERSION=1.2"),
    ("tls_version: 1.1", "legacy-tls", "tls_version: 1.1"),
    ("TLS_DHE_DSS_WITH_AES_128_CBC_SHA", "dsa", "DSS"),
    # .NET, AWS and Go spellings
    ("using var key = ECDsa.Create();", "ecdsa", "ECDsa"),
    ("ECDiffieHellman.Create()", "ecdh", "ECDiffieHellman"),
    ("ECCurve.NamedCurves.nistP256", "named-curve", "nistP256"),
    ("ELBSecurityPolicy-TLS-1-1-2017-01", "legacy-tls", "TLS-1-1"),
    ("ELBSecurityPolicy-TLS-1-2-2017-01", "tls-1.2", "TLS-1-2"),
    ("MinVersion: tls.VersionSSL30", "legacy-tls", "VersionSSL30"),
    ("openssl s_client -ssl3", "legacy-tls", "ssl3"),
    ("SecurityProtocolType.Ssl3", "legacy-tls", "Ssl3"),
    ("ssl-default-bind-options force-tlsv12", "tls-1.2", "tlsv12"),
    ("elliptic.P224()", "named-curve", "P224"),
    ("ec.SECP224R1()", "named-curve", "SECP224R1"),
    ("ec.SECT283K1()", "named-curve", "SECT283K1"),
    ("curve = CURVE_P_256", "named-curve", "P_256"),
    ("KeySpec: ECC_SECG_P256K1", "named-curve", "P256K1"),
    ("import java.security.interfaces.DSAPublicKey;", "dsa", "DSA"),
    ("key = paramiko.DSSKey.from_private_key_file(p)", "dsa", "DSS"),
    # a name after "!"
    ("if (!RSA_verify(NID_sha256, m, len, sig, siglen, rsa)) {", "rsa", "RSA"),
    ("ok = !ecdsa.Verify(pub, hash, r, s)", "ecdsa", "ecdsa"),
    ("if !rsaEnabled {", "rsa", "rsa"),
    ("ok := !RSAKeyUsed;", "rsa", "RSA"),
    ("while !x25519Ready:", "x25519", "x25519"),
    ("SSLCipherSuite !RSA", "rsa", "RSA"),          # reported: not after ":" or a quote
    # the groups a setting lists are uses, though the setting's own name is not
    ("ssl_ecdh_curve X25519:prime256v1;", "x25519", "X25519"),
    ("XMSS-SHA2_10_256", "xmss", "XMSS"),
    ("kem = HQC-128", "hqc", "HQC-128"),
    ("openssl genrsa -out key.pem 2048", "rsa", "genrsa"),
    ("openssl gendsa -out key.pem params.pem", "dsa", "gendsa"),
    ("openssl dhparam -out dh.pem 2048", "finite-field-dh", "dhparam"),
    ("ssl_dhparam /etc/nginx/dh.pem;", "finite-field-dh", "dhparam"),
    ("openssl s_server -dhparam dh.pem", "finite-field-dh", "dhparam"),      # an option, not a removal
    ("const config = {disabledAlgorithms: [], algorithm: RSA};", "rsa", "RSA"),   # outside the empty list
    ("HostKey /etc/ssh/ssh_host_dsa_key", "dsa", "dsa"),
    ("KexAlgorithms mlkem768nistp256-sha256", "hybrid-ssh-kex", "mlkem768nistp256-sha256"),
    ("groups x25519_mlkem768", "hybrid-tls-group", "x25519_mlkem768"),
    ("groups p256_mlkem768", "hybrid-tls-group", "p256_mlkem768"),
    # a name after a hyphen, and a version after a space and a quote
    ("ssl_ciphers ALL:-DSA", "dsa", "DSA"),
    ("openssl dgst -dsa", "dsa", "dsa"),
    ('TLS_VERSION = "1.2"', "tls-1.2", 'TLS_VERSION = "1.2'),
    ('{"tls_version": "1.0"}', "legacy-tls", 'tls_version": "1.0'),
    ('TLS_VERSION = "1-2"', "tls-1.2", 'TLS_VERSION = "1-2'),
    ("tls_version: 1-1", "legacy-tls", "tls_version: 1-1"),
    # a protocol version given as an option
    ("openssl s_client -tls1_2 -connect h:443", "tls-1.2", "tls1_2"),
    ("curl --tlsv1.2 https://example.test", "tls-1.2", "tlsv1.2"),
    ("SSLProtocol -all +TLSv1.2", "tls-1.2", "TLSv1.2"),
    ("protocols:\n  - TLSv1.1", "legacy-tls", "TLSv1.1"),
    ('alg = "RS256"  # see jdk.tls.disabledAlgorithms=', "jwt-alg", "RS256"),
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
    "x = 0x448",                              # a hex literal is not X448
    "PCI DSS 4.0 compliance",                 # the payment standard is not the signature algorithm
    "ssl_ecdh_curve",                         # the name of a setting is not a use
    "SSLOpenSSLConfCmd ECDHParameters",
    "https.createServer({ key, cert, ecdhCurve: groups }, app)",
    "tls.DEFAULT_ECDH_CURVE = groups",
    "ctx = SSL.Context(SSL.SSLv23_METHOD)",   # "v23" means negotiate, not SSLv2 or SSLv3
    "AES256 DES256 HTTP256",                  # ES256 and P256 inside other upper-case names
    "tls_version: 1.3", "MIN_TLS_VERSION=1.3",
])
def test_rule_stays_silent(text):
    assert ci.scan_text(text) == []


@pytest.mark.parametrize("text,rule,match,status", [
    # A finding says that a name appears, not what the line does with it. A
    # line that refuses a name is listed like any other, for a reader to judge.
    ("ssl_ciphers HIGH:!aNULL:!kRSA;", "rsa", "RSA", "quantum-vulnerable"),
    ("ctx.options |= ssl.OP_NO_TLSv1_1", "legacy-tls", "TLSv1_1", "legacy-protocol"),
    ("SSLProtocol all -SSLv3", "legacy-tls", "SSLv3", "legacy-protocol"),
    ("jdk.tls.disabledAlgorithms=DSA", "dsa", "DSA", "quantum-vulnerable"),
    ("PubkeyAcceptedAlgorithms -ssh-rsa", "rsa", "rsa", "quantum-vulnerable"),
    ("Groups = -X25519MLKEM768", "hybrid-tls-group", "X25519MLKEM768", "hybrid"),
])
def test_a_line_that_refuses_a_name_is_listed_like_any_other(text, rule, match, status):
    assert [(f["rule"], f["match"], f["status"]) for f in ci.scan_text(text)] == [(rule, match, status)]


@pytest.mark.parametrize("text", ["x := getRsa()", 'sig = "RSAwithSHA256"', "alg: rs256",
                                  "mlkem768x25519-sha256foo", "TLS_VERSION = '1-3'"])
def test_spellings_the_table_is_known_to_miss(text):
    # SKILL.md lists the first three under "What the scanner cannot see". If a
    # rule starts to match one, this fails: take it off that list. The last two
    # are a longer word and a version that is not 1.2 or older.
    assert rules(text) == []


# --- longer names win over the names they contain -------------------------

def test_a_hybrid_named_the_other_way_round_is_read_as_its_two_parts():
    # SKILL.md says so: the table has the hybrid group names as standardised.
    assert rules("g = MLKEM768X25519") == [("ml-kem", "MLKEM768"), ("x25519", "X25519")]


def test_hybrid_group_is_not_also_a_curve_or_x25519():
    assert rules("SecP256r1MLKEM768") == [("hybrid-tls-group", "SecP256r1MLKEM768")]
    assert rules("X25519MLKEM768") == [("hybrid-tls-group", "X25519MLKEM768")]


@pytest.mark.parametrize("name", ["X25519MLKEM768", "MLKEM768", "MLDSA65", "SLHDSA", "Kyber768"])
def test_a_post_quantum_name_inside_a_camel_case_word_is_read(name):
    # "CurveX25519MLKEM768" is the hybrid group, and not a use of X25519.
    # ... and "X25519MLKEM768Group" is too.
    for word in ("Curve" + name, "prefer" + name, name + "Group", "use" + name + "Key"):
        assert [f["match"] for f in ci.scan_text(word)] == [name] and statuses(word)[name] in ci.POST_QUANTUM


@pytest.mark.parametrize("name", ["x25519_mlkem768", "X25519-MLKEM768", "x25519_kyber768",
                                  "mlkem1024nistp384-sha384", "SecP384r1MLKEM1024"])
def test_a_hybrid_name_is_one_finding_however_it_is_spelled(name):
    assert rules(name) == [(rules(name)[0][0], name)] and statuses(name) == {name: "hybrid"}


def test_random_data_does_not_spell_a_protection():
    # Three letters of base64 spell "HQC" by chance. A protection needs a clean
    # break on both sides, so a letter or digit next to it rules it out.
    blob = "qaHQC7xXMSS9" * 8
    assert not [f for f in ci.scan_text(f'logo = "{blob}"') if f["status"] in ci.POST_QUANTUM]
    assert rules(f"sha256 = {'a1b2c3d4e5f6' * 6}") == []


def test_a_long_identifier_or_path_is_still_read():
    # Nothing is blanked for being long: that would hide these.
    name = "KeyPairGeneratorFactoryForTheSigningServiceAndRegisterItWithTheKeyStoreManagerRSA.create()"
    path = '"/opt/service/config/production/keys/signing/archive/2026/q1/rsa/current.pem"'
    assert rules(name) == [("rsa", "RSA")] and rules(path) == [("rsa", "rsa")]


def test_a_long_line_is_scanned_in_time_proportional_to_its_length():
    import time
    started = time.monotonic()
    assert len(ci.scan_text("RSA " * 20000 + "TLSv1.1 " * 20000)) == 40000
    assert time.monotonic() - started < 10       # it took minutes when each hit re-read the line


def test_an_openssh_list_that_adds_or_reorders_is_still_read():
    assert ("rsa", "rsa") in rules("PubkeyAcceptedAlgorithms +ssh-rsa")
    assert ("dsa", "ssh-dss") in rules("HostKeyAlgorithms ssh-ed25519,ssh-dss")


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


def test_the_fast_path_never_hides_a_finding(request):
    # scan_text skips a line that holds none of the fragments in _CANDIDATE.
    # Compare it with running every rule on every line, over every line this
    # file and the script contain: each rule's examples are in here.
    here = os.path.dirname(os.path.abspath(__file__))
    corpus = []
    for path in (__file__, os.path.join(here, "..", "scripts", "crypto_inventory.py")):
        with open(path, encoding="utf-8") as fh:
            corpus.extend(fh.read().split("\n"))
    corpus += [RSA_KEY_HEADER, EC_KEY_HEADER, "-----BEGIN DSA " + "PRIVATE KEY-----"]
    slow = [f for n, line in enumerate(corpus, 1) for f in ci._scan_line(line, n)]
    assert ci.scan_text("\n".join(corpus)) == slow
    assert {f["rule"] for f in slow} == {r[0] for r in ci.RULES}       # every rule is exercised


@pytest.mark.parametrize("text", ["a\x0cb\nRS256", "a\u2028b\nRS256", "a\r\nRS256\r\n"])
def test_line_numbers_count_newlines_only(text):
    (found,) = ci.scan_text(text)
    assert (found["line"], found["match"]) == (2, "RS256")


def test_every_status_is_classical_or_post_quantum():
    known = set(ci.CLASSICAL) | set(ci.POST_QUANTUM)
    assert {status for _, _, _, status, _ in ci.RULES} <= known and not set(ci.CLASSICAL) & set(ci.POST_QUANTUM)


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
    assert inv["files"] == {"README.md": "docs", "app/auth.py": "source"}


@pytest.mark.parametrize("name,surface", [
    ("README.md", "docs"), ("docs/GUIDE.MD", "docs"), ("notes.markdown", "docs"), ("paper.tex", "docs"),
    ("CHANGELOG", "docs"), ("CHANGELOG.txt", "docs"), ("docs/NOTES", "docs"), ("PLAN.txt", "docs"),
    ("LICENSE", "docs"),
    ("CMakeLists.txt", "source"), ("requirements.txt", "source"), ("changelog.py", "source"),
    ("notes.json", "source"), ("Makefile", "source"), ("src/readme_parser.go", "source"),
])
def test_prose_files_are_docs_and_everything_else_is_source(name, surface):
    assert ci.surface_of(name) == surface


def test_utf32_text_with_a_byte_order_mark_is_read(tmp_path):
    # The little-endian UTF-32 mark starts with the UTF-16 one. Decoded as
    # UTF-16 the text is every other character NUL, and nothing matches.
    make_tree(tmp_path, {"le.conf": "algorithm = RSA\n".encode("utf-32"),
                         "be.conf": b"\x00\x00\xfe\xff" + "key = ecdsa\n".encode("utf-32-be")})
    inv = ci.scan_tree(str(tmp_path))
    assert sorted((f["path"], f["match"]) for f in inv["findings"]) == [("be.conf", "ecdsa"), ("le.conf", "RSA")]


def test_a_nul_byte_in_the_first_8192_bytes_makes_a_file_binary(tmp_path):
    make_tree(tmp_path, {"early.bin": b"RS256\n" + b"x" * 5000 + b"\x00",
                         "late.txt": b"RS256\n" + b"x" * 9000 + b"\x00"})
    assert ci.scan_tree(str(tmp_path))["files"] == {"early.bin": "binary", "late.txt": "source"}


def test_a_file_of_exactly_the_size_limit_is_read(tmp_path):
    make_tree(tmp_path, {"edge.py": "RS256\n" + "#" * 994, "over.py": "RS256\n" + "#" * 995})
    assert ci.scan_tree(str(tmp_path), max_bytes=1000)["files"] == {"edge.py": "source", "over.py": "too-large"}


@pytest.mark.skipif(not hasattr(os, "mkfifo"), reason="this platform has no named pipes")
def test_scan_does_not_block_on_a_named_pipe(tmp_path):
    make_tree(tmp_path, {"a.py": "RS256\n"})
    os.mkfifo(tmp_path / "pipe")
    inv = ci.scan_tree(str(tmp_path))
    assert inv["files"] == {"a.py": "source", "pipe": "not-a-regular-file"}


def test_scan_does_not_read_a_worktree_pointer_file(tmp_path):
    # In a git worktree, ".git" is a file whose text is a path. A path can spell "rsa".
    make_tree(tmp_path, {"a.py": "pass\n", ".git": "gitdir: /repos/rsa-tools/.git/worktrees/tls12\n"})
    inv = ci.scan_tree(str(tmp_path))
    assert inv["findings"] == [] and inv["files"][".git"] == "version-control"


def test_scan_does_not_read_a_nested_repository(tmp_path):
    # A checked-out submodule is another project's tree; git mode does not read it either.
    make_tree(tmp_path, {"a.py": "pass\n", "sub/.git": "gitdir: ../.git/modules/sub\n", "sub/b.py": "RS256\n"})
    inv = ci.scan_tree(str(tmp_path))
    assert inv["findings"] == [] and inv["files_skipped"] == {"nested-repository": 1}


def test_utf16_text_with_a_byte_order_mark_is_read(tmp_path):
    make_tree(tmp_path, {"Settings.ps1": "$alg = 'RS256'\n".encode("utf-16"),
                         "bom.py": b"\xef\xbb\xbfalg = 'ES384'\n"})
    inv = ci.scan_tree(str(tmp_path))
    assert inv["files_skipped"] == {} and inv["files"] == {"Settings.ps1": "source", "bom.py": "source"}
    assert sorted((f["path"], f["match"], f["col"]) for f in inv["findings"]) == [
        ("Settings.ps1", "RS256", 9), ("bom.py", "ES384", 8)]


def test_scan_does_not_read_a_nested_bare_repository(tmp_path):
    # A bare repository has no ".git" inside it: it is one. Its config can name anything.
    make_tree(tmp_path, {"app.conf": "RSA\n", "mirror.git/HEAD": "ref: refs/heads/main\n",
                         "mirror.git/config": "[remote \"origin\"]\n\turl = https://example.test/X25519MLKEM768\n",
                         "mirror.git/objects/info/packs": "", "mirror.git/refs/heads/.keep": ""})
    inv = ci.scan_tree(str(tmp_path))
    assert inv["files"] == {"app.conf": "source"} and inv["files_skipped"] == {"nested-repository": 1}


def test_scan_does_not_follow_a_symlinked_directory(tmp_path):
    make_tree(tmp_path, {"proj/a.py": "pass\n", "outside/secret.py": "RS256\n"})
    os.symlink(tmp_path / "outside", tmp_path / "proj" / "linked")
    inv = ci.scan_tree(str(tmp_path / "proj"))
    assert inv["findings"] == [] and inv["files_skipped"] == {"symlink": 1}


def test_a_txt_file_is_source_not_prose(tmp_path):
    make_tree(tmp_path, {"CMakeLists.txt": "set(KEY_TYPE RSA)\n", "requirements.txt": "rsa==4.9\n"})
    inv = ci.scan_tree(str(tmp_path))
    assert {f["surface"] for f in inv["findings"]} == {"source"} and len(inv["findings"]) == 2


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
    assert inv["files_skipped"] == {"binary": 1, "skipped-directory": 1, "lockfile": 1,
                                    "symlink": 1, "too-large": 1}
    # every file that was looked at is listed with what became of it; the
    # files under a skipped directory are not
    assert inv["files"] == {"big.txt": "too-large", "blob.bin": "binary", "link.go": "symlink",
                            "package-lock.json": "lockfile", "src/a.go": "source"}
    assert inv["files_scanned"] == 1


@pytest.mark.skipif(os.geteuid() == 0, reason="root can read a directory with no permissions")
def test_scan_counts_a_directory_it_could_not_open(tmp_path):
    make_tree(tmp_path, {"src/a.py": "RS256\n", "locked/b.py": "RS256\n"})
    os.chmod(tmp_path / "locked", 0)
    try:
        inv = ci.scan_tree(str(tmp_path))
    finally:
        os.chmod(tmp_path / "locked", 0o755)
    assert inv["files_skipped"] == {"unreadable-directory": 1} and inv["files_scanned"] == 1


@pytest.mark.skipif(os.geteuid() == 0, reason="root can read a file with no permissions")
@pytest.mark.parametrize("locked", ["locked", "locked/b.py"])
def test_cli_scan_exits_3_and_still_writes_when_something_could_not_be_read(tmp_path, capsys, locked):
    # An inventory with a hole in it is not a complete answer, so it is not exit 0.
    make_tree(tmp_path / "proj", {"src/a.py": "RS256\n", "locked/b.py": "RS256\n"})
    out = tmp_path / "inv.json"
    os.chmod(tmp_path / "proj" / locked, 0)
    try:
        code = ci.main(["scan", str(tmp_path / "proj"), "--out", str(out)])
    finally:
        os.chmod(tmp_path / "proj" / locked, 0o755)
    assert code == 3 and "could not be read" in capsys.readouterr().err
    inv = json.loads(out.read_text())
    assert inv["files_scanned"] == 1 and sum(inv["files_skipped"].values()) == 1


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


def test_a_failure_of_the_tool_is_exit_2_never_an_answer(tmp_path, capsys):
    # exit 3 means "nothing scanned"; an error is not that
    make_tree(tmp_path / "proj", {"main.py": "RS256\n"})
    assert ci.main(["scan", str(tmp_path / "proj"), "--out", str(tmp_path / "no-dir" / "inv.json")]) == 2
    assert "error:" in capsys.readouterr().err


@pytest.mark.skipif(os.geteuid() == 0, reason="root can read a directory with no permissions")
def test_a_root_that_cannot_be_read_is_an_error_not_an_empty_scan(tmp_path, capsys):
    make_tree(tmp_path / "no-read", {"a.py": "RS256\n"})
    os.chmod(tmp_path / "no-read", 0)
    try:
        assert ci.main(["scan", str(tmp_path / "no-read")]) == 2
    finally:
        os.chmod(tmp_path / "no-read", 0o755)
    assert "the root cannot be read" in capsys.readouterr().err


@pytest.mark.parametrize("command", [["scan", "."], ["rules"]])
def test_a_reader_that_went_away_is_exit_2(tmp_path, command):
    import subprocess
    make_tree(tmp_path, {"a.py": "RS256\n"})
    script = os.path.join(os.path.dirname(os.path.abspath(ci.__file__)), "crypto_inventory.py")
    reader, writer = os.pipe()
    os.close(reader)
    try:
        r = subprocess.run([sys.executable, script, *command], stdout=writer, stderr=subprocess.PIPE,
                           text=True, cwd=tmp_path)
    finally:
        os.close(writer)
    assert r.returncode == 2 and "scanned 1 file" not in r.stderr


def test_the_scanner_has_no_command_that_judges_a_change(capsys):
    # The scanner reports one tree. Comparing two is done by a reader.
    with pytest.raises(SystemExit) as stop:
        ci.main(["diff", "before.json", "after.json"])
    assert stop.value.code == 2
    capsys.readouterr()


@pytest.mark.parametrize("existing", ["file", "link"])
def test_cli_scan_does_not_write_over_something_that_exists(tmp_path, capsys, existing):
    make_tree(tmp_path / "proj", {"main.py": "RS256\n"})
    out = tmp_path / "proj" / "main.py"
    if existing == "link":
        out = tmp_path / "inv.json"
        os.symlink(tmp_path / "proj" / "main.py", out)
    assert ci.main(["scan", str(tmp_path / "proj"), "--out", str(out)]) == 2
    assert "does not write over a file" in capsys.readouterr().err
    assert (tmp_path / "proj" / "main.py").read_text() == "RS256\n"


def run_cli(*args, cwd=None):
    script = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "scripts", "crypto_inventory.py")
    return subprocess.run([sys.executable, script, *args], capture_output=True, text=True, cwd=cwd, timeout=60)


def test_nothing_the_scanner_writes_says_where_the_tree_is(tmp_path):
    # End to end, in a real process: the inventory and everything printed go
    # into pull requests, so none of it may name a directory on this machine.
    home = tmp_path / "private-checkout"
    make_tree(home / "proj", {"src/main.py": "alg = 'RS256'\n", "README.md": "We use RSA.\n"})
    os.symlink(home / "proj", home / "link")
    out = home / "inv.json"
    runs = [
        run_cli("scan", str(home / "proj"), "--out", str(out)),             # a good scan
        run_cli("scan", str(home / "link")),                                # through a link, to stdout
        run_cli("scan", ".", cwd=home / "proj"),                            # a relative root
        run_cli("scan", str(home / "proj"), "--out", str(out)),             # the file exists now
        run_cli("scan", str(home / "proj"), "--out", str(home / "no-dir" / "inv.json")),
        run_cli("scan", str(home / "absent")),
        run_cli("scan", str(home / "proj" / "README.md")),
        run_cli("scan", str(home / "proj"), "--ouut", str(home / "inv2.json")),
        run_cli("scan", str(home / "proj"), "--exclude", str(home / "proj" / "src")),
        run_cli("scan", str(home / "proj"), "--max-bytes", "-1"),
        run_cli("scan", str(home / "proj"), str(home / "extra")),
        run_cli("diff", str(home / "a.json"), str(home / "b.json")),
    ]
    assert [r.returncode for r in runs] == [0, 0, 0] + [2] * 9
    written = out.read_text() + "".join(r.stdout + r.stderr for r in runs)
    assert "private-checkout" not in written and str(tmp_path) not in written
    assert json.loads(out.read_text())["files"] == {"README.md": "docs", "src/main.py": "source"}


@pytest.mark.skipif(os.geteuid() == 0, reason="root can read a file with no permissions")
@pytest.mark.parametrize("case,code", [
    ("unreadable-file", 3), ("unreadable-directory", 3), ("nothing-to-read", 3), ("only-skipped-files", 3),
    ("no-such-root", 2), ("root-is-a-file", 2), ("unknown-option", 2), ("output-exists", 2),
    ("output-directory-missing", 2), ("size-limit-of-zero", 2), ("empty-output-name", 2),
])
def test_a_scan_that_did_not_finish_never_exits_0(tmp_path, case, code):
    # End to end, in a real process. A caller that checks only the exit status
    # must never take an inventory with a hole in it, or none at all, for a scan.
    proj = tmp_path / "proj"
    make_tree(proj, {"src/a.py": "RS256\n", "locked/b.py": "RS256\n"})
    args, locked = ["scan", str(proj)], None
    if case == "unreadable-file":
        locked = proj / "locked" / "b.py"
    elif case == "unreadable-directory":
        locked = proj / "locked"
    elif case == "nothing-to-read":
        args = ["scan", str(tmp_path / "empty")]
        (tmp_path / "empty").mkdir()
    elif case == "only-skipped-files":
        make_tree(tmp_path / "locks", {"package-lock.json": "RSA\n", "blob.bin": b"\x00RSA"})
        args = ["scan", str(tmp_path / "locks")]
    elif case == "no-such-root":
        args = ["scan", str(tmp_path / "absent")]
    elif case == "root-is-a-file":
        args = ["scan", str(proj / "src" / "a.py")]
    elif case == "unknown-option":
        args += ["--strict"]
    elif case == "output-exists":
        args += ["--out", str(proj / "src" / "a.py")]
    elif case == "output-directory-missing":
        args += ["--out", str(tmp_path / "no-dir" / "inv.json")]
    elif case == "size-limit-of-zero":
        args += ["--max-bytes", "0"]
    elif case == "empty-output-name":
        args += ["--out", ""]                              # what an unset shell variable gives
    if locked:
        os.chmod(locked, 0)
    try:
        r = run_cli(*args)
    finally:
        if locked:
            os.chmod(locked, 0o755)
    assert r.returncode == code and "error:" in r.stderr
    if code == 2:
        assert r.stdout == ""                              # no inventory reads as one that was made
    assert (proj / "src" / "a.py").read_text() == "RS256\n"


def test_the_root_is_the_directory_the_system_opens(tmp_path):
    # "current/../repo" where "current" is a link: the system follows the link
    # and then goes up. Collapsing ".." in the text first names another directory.
    make_tree(tmp_path, {"physical/repo/config.txt": "RS256\n", "lexical/repo/config.txt": "X25519MLKEM768\n"})
    (tmp_path / "physical" / "worktrees").mkdir()
    os.symlink(tmp_path / "physical" / "worktrees", tmp_path / "lexical" / "current")
    inv = ci.scan_tree(str(tmp_path / "lexical" / "current" / ".." / "repo"))
    assert [(f["path"], f["match"]) for f in inv["findings"]] == [("config.txt", "RS256")]


def test_no_error_message_repeats_a_path(tmp_path, capsys):
    # What the scanner prints is pasted into pull requests.
    make_tree(tmp_path / "proj", {"main.py": "RS256\n"})
    assert ci.main(["scan", str(tmp_path / "absent")]) == 2
    assert ci.main(["scan", str(tmp_path / "proj"), "--out", str(tmp_path / "no-such-dir" / "inv.json")]) == 2
    assert ci.main(["scan", str(tmp_path / "proj"), "--out", str(tmp_path / "proj" / "main.py")]) == 2
    printed = capsys.readouterr()
    assert str(tmp_path) not in printed.err + printed.out and printed.err.count("error:") == 3


@pytest.mark.skipif(not hasattr(os, "fork"), reason="needs a file-size limit on the child process")
@pytest.mark.parametrize("command", ["scan", "rules"])
def test_output_that_standard_output_could_not_take_is_exit_2(tmp_path, command):
    # Every command writes through one function, so each fails the same way.
    import resource
    make_tree(tmp_path / "proj", {"main.py": "RS256\n" * 50})
    script = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "scripts", "crypto_inventory.py")
    args = ["scan", str(tmp_path / "proj")] if command == "scan" else ["rules"]
    with open(tmp_path / "stdout.json", "wb") as sink:
        r = subprocess.run([sys.executable, "-B", script, *args], stdout=sink,
                           stderr=subprocess.PIPE, text=True, timeout=60,
                           preexec_fn=lambda: resource.setrlimit(resource.RLIMIT_FSIZE, (100, 100)))
    assert r.returncode == 2 and r.stderr.count("error:") == 1 and "standard output" in r.stderr


@pytest.mark.skipif(not hasattr(os, "fork"), reason="needs a file-size limit on the child process")
def test_an_inventory_that_could_not_be_written_in_full_is_removed(tmp_path):
    # Half an inventory at the path would be taken for one, and would block a retry.
    import resource
    make_tree(tmp_path / "proj", {"main.py": "RS256\n" * 50})
    out = tmp_path / "inv.json"
    script = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "scripts", "crypto_inventory.py")
    r = subprocess.run([sys.executable, "-B", script, "scan", str(tmp_path / "proj"), "--out", str(out)],
                       capture_output=True, text=True, timeout=60,
                       preexec_fn=lambda: resource.setrlimit(resource.RLIMIT_FSIZE, (256, 256)))
    assert r.returncode == 2 and r.stderr.startswith("error:") and not out.exists()
    assert run_cli("scan", str(tmp_path / "proj"), "--out", str(out)).returncode == 0      # and a retry works


def test_cli_scan_writes_the_inventory_to_a_file(tmp_path):
    make_tree(tmp_path / "proj", {"main.py": "RS256\n"})
    out = tmp_path / "inv.json"
    assert ci.main(["scan", str(tmp_path / "proj"), "--out", str(out)]) == 0
    assert json.loads(out.read_text())["files_scanned"] == 1


def test_cli_rules_lists_every_rule(capsys):
    assert ci.main(["rules"]) == 0
    assert [r["rule"] for r in json.loads(capsys.readouterr().out)] == [r[0] for r in ci.RULES]
