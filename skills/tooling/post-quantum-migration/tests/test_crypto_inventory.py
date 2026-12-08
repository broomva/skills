import json
import os

import pytest

import crypto_inventory as ci


# Key headers are assembled from two halves so that a secret scanner reading
# this file does not mistake a fixture for a committed private key.
RSA_KEY_HEADER = "-----BEGIN RSA " + "PRIVATE KEY-----"
EC_KEY_HEADER = "-----BEGIN EC " + "PRIVATE KEY-----"


def rules(text):
    """The uses and protections a text names: every finding that is not switched off."""
    return [(f["rule"], f["match"]) for f in ci.scan_text(text) if f["status"] != ci.SWITCHED_OFF]


def switched_off(text):
    return [(f["rule"], f["match"]) for f in ci.scan_text(text) if f["status"] == ci.SWITCHED_OFF]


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
    # a use that only looks switched off: "!" is boolean negation here, not a cipher string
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
    ("HostKey /etc/ssh/ssh_host_dsa_key", "dsa", "dsa"),
    ("KexAlgorithms mlkem768nistp256-sha256", "hybrid-ssh-kex", "mlkem768nistp256-sha256"),
    ("groups x25519_mlkem768", "hybrid-tls-group", "x25519_mlkem768"),
    ("groups p256_mlkem768", "hybrid-tls-group", "p256_mlkem768"),
    # a protocol version that is selected, not switched off
    ("openssl s_client -tls1_2 -connect h:443", "tls-1.2", "tls1_2"),
    ("curl --tlsv1.2 https://example.test", "tls-1.2", "tlsv1.2"),
    ("SSLProtocol -all +TLSv1.2", "tls-1.2", "TLSv1.2"),
    ("protocols:\n  - TLSv1.1", "legacy-tls", "TLSv1.1"),
    # only what FOLLOWS the key of a deny list is exempt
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


@pytest.mark.parametrize("text", [
    "ssl-default-bind-options no-sslv3 no-tlsv10 no-tlsv11",
    "ssl_ciphers HIGH:!aNULL:!kRSA:!aDSS:!DHE:!aRSA;",
    "ssl_ciphers HIGH:!ECDHE-RSA-AES128-SHA;",
    "ssl_ciphers HIGH:!SSLv3;",
    'ciphers = "!RSA:HIGH"',
    "SSLCipherSuite HIGH:!aNULL:!kRSA   ",
    "PubkeyAcceptedAlgorithms -ssh-rsa,ssh-dss",
    "HostKeyAlgorithms=-ssh-rsa",
    "KexAlgorithms -diffie-hellman-group1-sha1,diffie-hellman-group14-sha1",
    "SSLProtocol all -SSLv3 -TLSv1 -TLSv1.1",
    "Protocol=-TLSv1.2",
    "ctx.options |= ssl.OP_NO_TLSv1 | ssl.OP_NO_TLSv1_1",
    "openssl s_server -no_tls1 -no_tls1_1",
    "jdk.tls.disabledAlgorithms=SSLv3, TLSv1, TLSv1.1, RSA keySize < 2048, DH keySize < 1024",
    'Security.setProperty("jdk.certpath.disabledAlgorithms", "DSA, RSA keySize < 2048")',
    # a post-quantum name that is switched off is not a protection either
    "disable_mlkem = true",
    "Groups = -X25519MLKEM768",
    "features = no-kyber",
    # a classical group removed from a group list
    "Groups = -X25519",
    "Curves = -secp256r1",
])
def test_a_name_that_is_switched_off_is_recorded_but_is_not_a_use(text):
    assert rules(text) == [] and switched_off(text) != []
    assert all(f["of"] in ci.NEEDS_MIGRATION + ci.PROTECTED for f in ci.scan_text(text))


@pytest.mark.parametrize("text,uses,off", [
    # An exemption covers the item it switches off and nothing after it.
    ("ssh -o KexAlgorithms=-diffie-hellman-group1-sha1 -o HostKeyAlgorithms=ssh-rsa,ecdsa-sha2-nistp256 h",
     {"rsa", "ecdsa", "nistp256"}, {"diffie-hellman-group1"}),
    ('export JAVA_OPTS="-Djdk.tls.disabledAlgorithms=SSLv3 -Djdk.tls.client.protocols=TLSv1.2"',
     {"TLSv1.2"}, {"SSLv3"}),
    ("jdk.tls.disabledAlgorithms=SSLv3; legacy.protocol=TLSv1.1", {"TLSv1.1"}, {"SSLv3"}),
    ("ssl_ciphers HIGH:!kRSA:ECDHE-ECDSA-AES128-GCM-SHA256;", {"ECDHE", "ECDSA"}, {"RSA"}),
    ("SSLProtocol all -SSLv3 +TLSv1.2", {"TLSv1.2"}, {"SSLv3"}),
    ("Groups = X25519MLKEM768:-X25519:P-256", {"X25519MLKEM768", "P-256"}, {"X25519"}),
])
def test_an_exemption_stops_at_the_end_of_its_item(text, uses, off):
    assert {m for _, m in rules(text)} == uses and {m for _, m in switched_off(text)} == off


# --- longer names win over the names they contain -------------------------

def test_hybrid_group_is_not_also_a_curve_or_x25519():
    assert rules("SecP256r1MLKEM768") == [("hybrid-tls-group", "SecP256r1MLKEM768")]
    assert rules("X25519MLKEM768") == [("hybrid-tls-group", "X25519MLKEM768")]


@pytest.mark.parametrize("name", ["x25519_mlkem768", "X25519-MLKEM768", "x25519_kyber768",
                                  "mlkem1024nistp384-sha384", "SecP384r1MLKEM1024"])
def test_a_hybrid_name_is_one_finding_however_it_is_spelled(name):
    assert rules(name) == [(rules(name)[0][0], name)] and statuses(name) == {name: "hybrid"}


def test_random_data_does_not_spell_a_protection():
    # Three letters of base64 spell "HQC" by chance. A protection needs a clean
    # break on both sides, so a letter or digit next to it rules it out.
    blob = "qaHQC7xXMSS9" * 8
    assert not [f for f in ci.scan_text(f'logo = "{blob}"') if f["status"] in ci.PROTECTED]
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
    # file and the scripts contain: each rule's examples are in here.
    here = os.path.dirname(os.path.abspath(__file__))
    corpus = []
    for path in (__file__, os.path.join(here, "conftest.py"),
                 os.path.join(here, "..", "scripts", "crypto_inventory.py"),
                 os.path.join(here, "..", "scripts", "tls_probe.py")):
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
    assert inv["summary"] == {"source": {"quantum-vulnerable": 1}, "switched_off": 0, "docs": 1}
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


def test_a_protection_named_only_in_a_changelog_does_not_count(tmp_path):
    before = inventory(tmp_path, "b", {"a.py": "k = rsa.generate_private_key()\n"})
    after = inventory(tmp_path, "a", {"a.py": "k = rsa.generate_private_key()\n",
                                       "CHANGELOG": "Added ML-KEM-768 support\n"})
    assert ci.diff_inventories(before, after)["counts"]["protections_added"] == 0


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


def test_an_exclude_can_name_a_path_that_holds_glob_characters(tmp_path):
    make_tree(tmp_path, {"app/[id]/page.tsx": "RS256\n", "app/x/page.tsx": "pass\n"})
    for pattern in ("app/[id]", "app/[id]/page.tsx"):
        inv = ci.scan_tree(str(tmp_path), excludes=(pattern,))
        assert inv["files"]["app/[id]/page.tsx"] == "excluded-by-pattern" and inv["excludes_unmatched"] == []


def test_utf16_text_with_a_byte_order_mark_is_read(tmp_path):
    make_tree(tmp_path, {"Settings.ps1": "$alg = 'RS256'\n".encode("utf-16"),
                         "bom.py": b"\xef\xbb\xbfalg = 'ES384'\n"})
    inv = ci.scan_tree(str(tmp_path))
    assert inv["files_skipped"] == {} and inv["files"] == {"Settings.ps1": "source", "bom.py": "source"}
    assert sorted((f["path"], f["match"], f["col"]) for f in inv["findings"]) == [
        ("Settings.ps1", "RS256", 9), ("bom.py", "ES384", 8)]


@pytest.mark.skipif(os.geteuid() == 0, reason="root can read a directory with no permissions")
def test_an_unreadable_directory_under_an_exclude_is_excluded_not_a_read_failure(tmp_path):
    make_tree(tmp_path, {"src/a.py": "RS256\n", "ignored/locked/b.py": "RS256\n"})
    os.chmod(tmp_path / "ignored" / "locked", 0)
    try:
        inv = ci.scan_tree(str(tmp_path), excludes=("ignored",))
    finally:
        os.chmod(tmp_path / "ignored" / "locked", 0o755)
    assert inv["files_skipped"] == {"excluded-by-pattern": 1} and inv["excludes_unmatched"] == []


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
    assert inv["files_skipped"] == {"binary": 1, "excluded-directory": 1, "lockfile": 1,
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


def test_scan_excludes_by_pattern_and_records_the_patterns(tmp_path):
    make_tree(tmp_path, {"src/a.py": "RS256\n", "tests/fixtures/keys.py": "RS256\n"})
    inv = ci.scan_tree(str(tmp_path), excludes=("tests/*",))
    assert [f["path"] for f in inv["findings"]] == ["src/a.py"]
    assert inv["excludes"] == ["tests/*"] and inv["files_skipped"] == {"excluded-by-pattern": 1}
    assert ci.scan_tree(str(tmp_path))["excludes"] == []


@pytest.mark.parametrize("pattern", ["tests", "tests/", "tests/fixtures", "tests/fixtures/keys.py",
                                     "tests/*", "*/keys.py"])
def test_an_exclude_names_a_file_a_directory_or_a_glob(tmp_path, pattern):
    make_tree(tmp_path, {"src/a.py": "RS256\n", "tests/fixtures/keys.py": "RS256\n",
                         "tests_extra.py": "RS256\n"})
    inv = ci.scan_tree(str(tmp_path), excludes=(pattern,))
    assert inv["files"]["tests/fixtures/keys.py"] == "excluded-by-pattern"
    assert inv["files"]["tests_extra.py"] == "source"       # a directory name is not a prefix match
    assert inv["excludes_unmatched"] == []


def test_an_exclude_that_matches_nothing_is_reported(tmp_path, capsys):
    make_tree(tmp_path, {"src/a.py": "RS256\n"})
    assert ci.scan_tree(str(tmp_path), excludes=("test",))["excludes_unmatched"] == ["test"]
    assert ci.main(["scan", str(tmp_path), "--exclude", "test"]) == 0
    assert "--exclude 'test' matched no file" in capsys.readouterr().err


# --- scanning a list of blobs (a git commit, without a checkout) -----------

def test_scan_blobs_reads_only_what_the_rules_let_through():
    store = {"k1": b"RS256\n", "k2": b"RS256\n", "k5": b"\x00RS256"}
    asked = []

    def read(keys):
        asked.extend(keys)
        return {k: store[k] for k in keys if k in store}

    inv = ci.scan_blobs([
        ("src/a.py", 6, "k1", "file"),
        ("vendor/lib/b.py", 6, "k2", "file"),
        ("link", 3, "k3", "symlink"),
        ("sub", 0, "k4", "submodule"),
        ("blob.bin", 6, "k5", "file"),
        ("huge.py", 5000, "k6", "file"),
        ("Cargo.lock", 6, "k7", "file"),
        ("tests/t.py", 6, "k8", "file"),
        ("gone.py", 6, "k9", "file"),
    ], read, max_bytes=1000, excludes=("tests",))
    assert sorted(asked) == ["k1", "k5", "k9"]
    assert inv["files"] == {
        "Cargo.lock": "lockfile", "blob.bin": "binary", "gone.py": "unreadable", "huge.py": "too-large",
        "link": "symlink", "src/a.py": "source", "sub": "submodule", "tests/t.py": "excluded-by-pattern",
        "vendor/lib/b.py": "in-excluded-directory"}
    assert inv["files_scanned"] == 1 and [f["path"] for f in inv["findings"]] == ["src/a.py"]


def test_scan_blobs_reads_in_batches(monkeypatch):
    monkeypatch.setattr(ci, "_CHUNK_BYTES", 10)
    calls = []

    def read(keys):
        calls.append(list(keys))
        return {k: b"RS256\n" for k in keys}

    inv = ci.scan_blobs([(f"f{i}.py", 6, f"k{i}", "file") for i in range(3)], read)
    assert calls == [["k0"], ["k1"], ["k2"]] and inv["files_scanned"] == 3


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


def test_a_failure_of_the_tool_is_exit_2_never_an_answer(tmp_path, capsys):
    # exit 1 means "introduced" and exit 3 means "nothing scanned"; an error is neither
    make_tree(tmp_path / "proj", {"main.py": "RS256\n"})
    assert ci.main(["scan", str(tmp_path / "proj"), "--out", str(tmp_path / "no-dir" / "inv.json")]) == 2
    a_list = tmp_path / "list.json"
    a_list.write_text("[]")
    assert ci.main(["diff", str(a_list), str(a_list)]) == 2
    not_json = tmp_path / "bad.json"
    not_json.write_text("{")
    assert ci.main(["diff", str(not_json), str(not_json)]) == 2
    assert capsys.readouterr().err.count("error:") == 3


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
    assert d["counts"] == {"introduced": 1, "resolved": 1, "resolved_file_absent": 0,
                           "resolved_file_unread": 0, "remaining": 2,
                           "protections_added": 1, "protections_removed": 0,
                           "switch_offs_removed": 0, "files_no_longer_read": 0, "files_unreadable": 0,
                           "files_too_large": 0, "files_newly_read": 0}
    assert d["introduced"] == [{"path": "new.py", "rule": "jwt-alg", "match": "ES256", "count": 1}]
    assert d["resolved"] == [{"path": "tls.conf", "rule": "named-curve", "match": "P-256",
                              "count": 1, "now": "source"}]
    assert d["coverage"] == {"before": {"files_scanned": 2, "files_skipped": {}},
                             "after": {"files_scanned": 3, "files_skipped": {}}}


def test_diff_says_what_became_of_the_file_a_finding_left(tmp_path):
    # Three findings are gone. Only one was fixed in a file that is still read.
    before = inventory(tmp_path, "b", {"fixed.py": "RS256\n", "deleted.py": "RS256\n",
                                        "now_binary.py": "RS256\n", "now_prose.py": "RS256\n"})
    after = inventory(tmp_path, "a", {"fixed.py": "ML-DSA-65\n", "now_binary.py": b"\x00RS256",
                                       "now_prose.md": "RS256\n"})
    d = ci.diff_inventories(before, after)
    assert {r["path"]: r["now"] for r in d["resolved"]} == {
        "fixed.py": "source", "deleted.py": "absent", "now_binary.py": "binary", "now_prose.py": "absent"}
    c = d["counts"]
    assert (c["resolved"], c["resolved_file_absent"], c["resolved_file_unread"]) == (4, 2, 1)


def test_diff_respelling_a_name_that_stays_is_not_a_change(tmp_path):
    before = inventory(tmp_path, "b", {"openssl.cnf": "Groups = x25519:secp256r1\n"})
    after = inventory(tmp_path, "a", {"openssl.cnf": "Groups = X25519MLKEM768:X25519:secp256r1\n"})
    c = ci.diff_inventories(before, after)["counts"]
    assert (c["introduced"], c["resolved"], c["remaining"], c["protections_added"]) == (0, 0, 2, 1)


def test_diff_reports_a_switch_off_that_was_removed(tmp_path):
    before = inventory(tmp_path, "b", {"tls.py": "ctx.options |= ssl.OP_NO_SSLv3 | ssl.OP_NO_TLSv1\n",
                                        "java.security": "jdk.tls.disabledAlgorithms=SSLv3, RSA keySize < 2048\n"})
    after = inventory(tmp_path, "a", {"tls.py": "ctx.options |= ssl.OP_NO_SSLv3\n", "java.security": "\n"})
    d = ci.diff_inventories(before, after)
    assert d["counts"]["switch_offs_removed"] == 3 and d["counts"]["introduced"] == 0
    assert {(r["path"], r["match"]) for r in d["switch_offs_removed"]} == {
        ("tls.py", "TLSv1"), ("java.security", "SSLv3"), ("java.security", "RSA")}
    # switching off a post-quantum name, and then removing that line, is not hardening lost
    before = inventory(tmp_path, "b2", {"a.cnf": "disable_mlkem = true\n"})
    after = inventory(tmp_path, "a2", {"a.cnf": "\n"})
    assert ci.diff_inventories(before, after)["counts"]["switch_offs_removed"] == 0


def test_diff_lists_a_file_the_scan_stopped_reading_even_with_no_finding_in_it(tmp_path):
    before = inventory(tmp_path, "b", {"app.conf": "name = app\n", "ok.py": "pass\n"})
    after = inventory(tmp_path, "a", {"app.conf": b"name = app\nalgorithm = RSA\n\x00", "ok.py": "pass\n",
                                       "logo.png": b"\x89PNG\x00"})
    d = ci.diff_inventories(before, after)
    # the file that turned binary is listed; a binary file that is simply new is not
    assert d["files_no_longer_read"] == [{"path": "app.conf", "now": "binary"}]
    assert d["counts"]["files_no_longer_read"] == 1


@pytest.mark.skipif(os.geteuid() == 0, reason="root can read a directory with no permissions")
def test_diff_reports_a_directory_that_could_not_be_opened(tmp_path):
    before = inventory(tmp_path, "b", {"tls.conf": "groups X25519\n"})
    make_tree(tmp_path / "a", {"tls.conf": "groups X25519MLKEM768\n", "config/app.conf": "signature=RS256\n"})
    os.chmod(tmp_path / "a" / "config", 0)
    try:
        after = ci.scan_tree(str(tmp_path / "a"))
    finally:
        os.chmod(tmp_path / "a" / "config", 0o755)
    d = ci.diff_inventories(before, after)
    assert d["counts"]["files_unreadable"] == 1
    assert d["files_unreadable"] == ["after: 1 directory(ies) that could not be opened"]


def test_diff_does_not_count_names_in_a_file_that_only_became_readable(tmp_path):
    # big.conf held the same text on both sides. Only its size changed, so the
    # scan reads it now. Its names are newly visible, not newly written.
    make_tree(tmp_path / "b", {"a.py": "RS256\n", "big.conf": "signature=ML-DSA-65\nold=ES384\n" + "#" * 2000})
    make_tree(tmp_path / "a", {"a.py": "RS256\n", "big.conf": "signature=ML-DSA-65\nold=ES384\n"})
    before, after = (ci.scan_tree(str(tmp_path / side), max_bytes=1000) for side in "ba")
    d = ci.diff_inventories(before, after)
    assert d["files_newly_read"] == ["big.conf"] and d["counts"]["files_newly_read"] == 1
    assert (d["counts"]["protections_added"], d["counts"]["introduced"]) == (0, 0)
    assert any("skipped at the base" in gap for gap in ci.coverage_gaps(d))
    # a file that is simply new is compared as usual
    make_tree(tmp_path / "a", {"new.conf": "signature=ML-DSA-65\n"})
    d = ci.diff_inventories(before, ci.scan_tree(str(tmp_path / "a"), max_bytes=1000))
    assert d["counts"]["protections_added"] == 1


def test_diff_refuses_inventories_taken_with_different_size_limits(tmp_path):
    make_tree(tmp_path, {"a.py": "RS256\n"})
    small, large = ci.scan_tree(str(tmp_path), max_bytes=1000), ci.scan_tree(str(tmp_path), max_bytes=2000)
    with pytest.raises(ValueError, match="different size limits"):
        ci.diff_inventories(small, large)


def test_diff_reports_a_file_that_is_newly_too_large_to_read(tmp_path):
    make_tree(tmp_path / "b", {"tls.conf": "groups X25519\n", "grown.py": "pass\n", "always_big.py": "#" * 2000})
    make_tree(tmp_path / "a", {"tls.conf": "groups X25519MLKEM768\n", "grown.py": "RS256\n" + "#" * 2000,
                               "always_big.py": "#" * 2000, "generated.conf": "signature=RS256\n" + "#" * 2000})
    before, after = (ci.scan_tree(str(tmp_path / side), max_bytes=1000) for side in "ba")
    d = ci.diff_inventories(before, after)
    assert d["files_too_large"] == ["generated.conf", "grown.py"] and d["counts"]["files_too_large"] == 2
    assert d["files_no_longer_read"] == []          # reported once, not twice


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
    for bad in ({"findings": []}, [], None, {**good, "files": None}, {**good, "schema": "other/1"}):
        with pytest.raises(ValueError, match="not a .* inventory"):
            ci.diff_inventories(bad, good)


def test_cli_diff_exit_codes(tmp_path, capsys):
    clean = tmp_path / "clean.json"
    dirty = tmp_path / "dirty.json"
    clean.write_text(json.dumps(inventory(tmp_path, "c", {"x.py": "pass\n"})))
    dirty.write_text(json.dumps(inventory(tmp_path, "d", {"x.py": "RS256\n"})))
    assert ci.main(["diff", str(dirty), str(clean)]) == 0     # resolved
    assert ci.main(["diff", str(clean), str(dirty)]) == 1     # introduced
    hybrid, hardened = tmp_path / "hybrid.json", tmp_path / "hardened.json"
    hybrid.write_text(json.dumps(inventory(tmp_path, "h", {"x.py": "X25519MLKEM768\n"})))
    hardened.write_text(json.dumps(inventory(tmp_path, "o", {"x.py": "OP_NO_TLSv1\n"})))
    assert ci.main(["diff", str(hybrid), str(clean)]) == 1    # a protection removed
    assert ci.main(["diff", str(hardened), str(clean)]) == 1  # a switch-off removed
    assert ci.main(["diff", str(clean), str(tmp_path / "missing.json")]) == 2
    capsys.readouterr()


@pytest.mark.skipif(os.geteuid() == 0, reason="root can read a file with no permissions")
def test_cli_diff_exits_3_when_the_comparison_is_incomplete(tmp_path, capsys):
    # Nothing got worse that the scan could see, and one file could not be
    # read at all. That is not "nothing got worse".
    make_tree(tmp_path / "b", {"tls.conf": "groups X25519\n", "sign.conf": "plain\n"})
    make_tree(tmp_path / "a", {"tls.conf": "groups X25519\n", "sign.conf": "signature=RS256\n"})
    before = ci.scan_tree(str(tmp_path / "b"))
    os.chmod(tmp_path / "a" / "sign.conf", 0)
    try:
        after = ci.scan_tree(str(tmp_path / "a"))
    finally:
        os.chmod(tmp_path / "a" / "sign.conf", 0o644)
    (tmp_path / "b.json").write_text(json.dumps(before))
    (tmp_path / "a.json").write_text(json.dumps(after))
    assert ci.main(["diff", str(tmp_path / "b.json"), str(tmp_path / "a.json")]) == 3
    assert "incomplete:" in capsys.readouterr().err
    assert ci.main(["diff", str(tmp_path / "b.json"), str(tmp_path / "b.json")]) == 0


def test_cli_rules_lists_every_rule(capsys):
    assert ci.main(["rules"]) == 0
    assert [r["rule"] for r in json.loads(capsys.readouterr().out)] == [r[0] for r in ci.RULES]
