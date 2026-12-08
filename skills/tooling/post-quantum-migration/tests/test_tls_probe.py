import json
import os

import pytest

import tls_probe as tp
from conftest import (CLASSICAL_HANDSHAKE, EC_CERT_TEXT, FAILED_HANDSHAKE, HYBRID_HANDSHAKE,
                      RSA_CERT_TEXT, TLS12_HANDSHAKE)


# --- the target ------------------------------------------------------------

@pytest.mark.parametrize("target,expected", [
    ("example.test", ("example.test", 443)),
    ("example.test:8443", ("example.test", 8443)),
    (" example.test ", ("example.test", 443)),
    ("192.0.2.7:8443", ("192.0.2.7", 8443)),
    ("[::1]:8443", ("::1", 8443)),
    ("[2001:db8::1]", ("2001:db8::1", 443)),
    ("::1", ("::1", 443)),
    ("https://example.test:8443/health?x=1", ("example.test", 8443)),
    ("https://example.test/", ("example.test", 443)),
    ("https://[::1]:8443/", ("::1", 8443)),
    ("HTTPS://user:pw@example.test:8443/x#frag", ("example.test", 8443)),
    ("b\u00fccher.example:8443", ("xn--bcher-kva.example", 8443)),     # sent in its ASCII form
    ("example.test.", ("example.test", 443)),                          # a fully qualified name
])
def test_parse_target(target, expected):
    assert tp.parse_target(target) == expected


@pytest.mark.parametrize("target", ["", ":443", "example.test:https", "example.test:0",
                                    "example.test:70000", "-connect", "[::1]x", "[::1]:x",
                                    "two words", "https://", "https://example.test:port/",
                                    "localhost:14431:80",            # not an IPv6 address
                                    "[example.test]:443", "http://example.test", "ftp://example.test",
                                    "exa_mple.test", ".example.test", "example.test:-1",
                                    "example.test:4_43", "example.test: 443", "example.test:",
                                    "[::1", "[::1]:4_43",
                                    "https://example.test:0/", "https://[::1]:0/"])
def test_parse_target_refuses_what_it_does_not_understand(target):
    with pytest.raises(ValueError, match="not a probe target"):
        tp.parse_target(target)


# --- parsing ---------------------------------------------------------------

def test_parse_hybrid_handshake():
    assert tp.parse_handshake(HYBRID_HANDSHAKE) == {
        "protocol": "TLSv1.3", "group": "X25519MLKEM768",
        "peer_signature_type": "rsa_pss_rsae_sha256"}


def test_parse_classical_handshake_reads_the_temp_key_line():
    h = tp.parse_handshake(CLASSICAL_HANDSHAKE)
    assert (h["protocol"], h["group"]) == ("TLSv1.3", "X25519, 253 bits")


def test_parse_tls12_handshake_with_the_older_field_names():
    h = tp.parse_handshake(TLS12_HANDSHAKE)
    assert (h["protocol"], h["group"]) == ("TLSv1.2", "ECDH, P-256, 256 bits")


def test_parse_handshake_keeps_the_curve_or_the_family_of_a_classical_key():
    # the size is kept: it is all that tells ffdhe2048 from ffdhe3072
    for line, group in [("Peer Temp Key: ECDH, prime256v1, 256 bits", "ECDH, prime256v1, 256 bits"),
                        ("Peer Temp Key: DH, 2048 bits", "DH, 2048 bits"),
                        ("Peer Temp Key: DH, 3072 bits", "DH, 3072 bits"),
                        ("Peer Temp Key: X25519, 253 bits", "X25519, 253 bits")]:
        assert tp.parse_handshake(f"{line}\nProtocol: TLSv1.3\n")["group"] == group


def test_parse_handshake_of_a_failed_connection_is_all_none():
    assert tp.parse_handshake("connect: Connection refused\n") == {
        "protocol": None, "group": None, "peer_signature_type": None}


def test_parse_handshake_reads_the_indented_protocol_line_of_the_session_block():
    older_client = ("Server Temp Key: ECDH, X25519, 253 bits\n"
                    "New, TLSv1/SSLv3, Cipher is AEAD-CHACHA20-POLY1305-SHA256\n"
                    "SSL-Session:\n    Protocol  : TLSv1.3\n")
    h = tp.parse_handshake(older_client)
    assert (h["protocol"], h["group"]) == ("TLSv1.3", "ECDH, X25519, 253 bits")


def test_a_handshake_that_did_not_complete_has_no_protocol():
    # s_client prints "Protocol: TLSv1.3" even when nothing was negotiated.
    assert tp.parse_handshake(FAILED_HANDSHAKE) == {
        "protocol": None, "group": None, "peer_signature_type": None}


def test_parse_certificate_text():
    assert tp.parse_certificate_text(RSA_CERT_TEXT) == {
        "key_algorithm": "rsaEncryption", "key_bits": 2048, "curve": None}
    assert tp.parse_certificate_text(EC_CERT_TEXT) == {
        "key_algorithm": "id-ecPublicKey", "key_bits": 256, "curve": "P-256"}


# --- verdicts --------------------------------------------------------------

RSA = {"key_algorithm": "rsaEncryption", "key_bits": 2048, "curve": None}
P256 = {"key_algorithm": "id-ecPublicKey", "key_bits": 256, "curve": "P-256"}


@pytest.mark.parametrize("protocol,group,verdict", [
    ("TLSv1.3", "X25519MLKEM768", "pass"),
    ("TLSv1.3", "SecP384r1MLKEM1024", "pass"),
    ("TLSv1.3", "MLKEM1024", "pass"),
    ("TLSv1.3", "X25519", "fail"),
    ("TLSv1.3", "P-256", "fail"),
    ("TLSv1.2", "ECDH", "fail"),
    ("TLSv1.2", "X25519MLKEM768", "fail"),     # a post-quantum group does not excuse the protocol
    ("TLSv1.2", None, "fail"),                 # static RSA key exchange names no group; still a fail
    ("TLSv1.1", None, "fail"),
    (None, None, "indeterminate"),
    ("TLSv1.3", None, "indeterminate"),
])
def test_classify_verdict(protocol, group, verdict):
    assert tp.classify({"protocol": protocol, "group": group}, [])["verdict"] == verdict


def test_classify_notes_where_a_p256_key_sits_in_the_chain():
    hs = {"protocol": "TLSv1.3", "group": "X25519MLKEM768"}
    assert tp.classify(hs, [P256, RSA])["notes"] == ["leaf-key-p256", "classical-certificate-chain"]
    assert tp.classify(hs, [RSA, P256])["notes"] == ["ca-key-p256", "classical-certificate-chain"]
    assert tp.classify(hs, [])["notes"] == []
    # Ed25519 and RSA-PSS keys are classical too
    for algorithm in ("ED25519", "ED448", "rsassaPss"):
        assert tp.classify(hs, [{"key_algorithm": algorithm}])["notes"] == ["classical-certificate-chain"]
    # one post-quantum certificate anywhere in the chain, and it is no longer a classical chain
    assert tp.classify(hs, [{"key_algorithm": "ML-DSA-65"}, RSA])["notes"] == []
    assert tp.classify(hs, [RSA, {"key_algorithm": "ML-DSA-65"}])["notes"] == []


# --- the probe, against a scripted openssl ---------------------------------

def test_probe_passes_on_a_hybrid_handshake_and_reads_the_chain(fake_openssl, monkeypatch):
    monkeypatch.setenv("FAKE_SCLIENT", HYBRID_HANDSHAKE)
    r = tp.probe("example.test", None, 5, fake_openssl)
    assert r["verdict"] == "pass" and r["target"] == "example.test:443"
    assert [c["key_algorithm"] for c in r["chain"]] == ["rsaEncryption", "id-ecPublicKey"]
    assert "ca-key-p256" in r["notes"]
    # the probe does not authenticate the peer, and says so unless openssl did
    assert "certificate-not-verified" in r["notes"]
    monkeypatch.setenv("FAKE_SCLIENT", HYBRID_HANDSHAKE + "Verify return code: 0 (ok)\n")
    assert "certificate-not-verified" not in tp.probe("example.test", None, 5, fake_openssl)["notes"]


def test_probe_fails_on_a_classical_handshake(fake_openssl, monkeypatch):
    monkeypatch.setenv("FAKE_SCLIENT", CLASSICAL_HANDSHAKE)
    r = tp.probe("example.test:8443", None, 5, fake_openssl)
    assert (r["verdict"], r["target"]) == ("fail", "example.test:8443")
    assert "classical" in r["reason"]


def test_probe_refuses_a_verdict_when_the_client_cannot_offer_a_pq_group(fake_openssl, monkeypatch):
    # The server here WOULD negotiate a hybrid group; the answer must still be
    # "cannot tell", because this client could never have asked for one.
    monkeypatch.setenv("FAKE_GROUPS", "x25519:secp256r1\n")
    monkeypatch.setenv("FAKE_SCLIENT", HYBRID_HANDSHAKE)
    r = tp.probe("example.test", None, 5, fake_openssl)
    assert r["verdict"] == "indeterminate" and "no post-quantum" in r["reason"]
    assert r["handshake"] == {}


def test_client_groups_puts_post_quantum_first_and_hybrid_before_pure(fake_openssl, monkeypatch):
    monkeypatch.setenv("FAKE_GROUPS", "secp256r1:x25519:MLKEM768:SecP256r1MLKEM768:X25519MLKEM768\n")
    groups, how = tp.client_groups(fake_openssl, 5)
    assert groups == ["SecP256r1MLKEM768", "X25519MLKEM768", "MLKEM768", "secp256r1", "x25519"]
    assert "MLKEM768" in how
    monkeypatch.setenv("FAKE_GROUPS", "secp256r1:x25519\n")
    assert tp.client_groups(fake_openssl, 5) == ([], tp.client_groups(fake_openssl, 5)[1])
    assert "OpenSSL 3.5" in tp.client_groups(fake_openssl, 5)[1]
    monkeypatch.setenv("FAKE_GROUPS", "X25519MLKEM768\n")
    monkeypatch.setenv("FAKE_LIST_RC", "1")           # an openssl with no `list -tls-groups`
    assert tp.client_groups(fake_openssl, 5)[0] == []


def test_probe_offers_every_post_quantum_group_the_client_has(fake_openssl, monkeypatch, tmp_path):
    # A default client offers one hybrid group. A server that only speaks
    # another one would then look classical, so the probe asks for all of them.
    log = tmp_path / "args.log"
    monkeypatch.setenv("FAKE_ARGS_LOG", str(log))
    monkeypatch.setenv("FAKE_SCLIENT", HYBRID_HANDSHAKE)
    r = tp.probe("example.test", None, 5, fake_openssl)
    assert r["offered"] == "X25519MLKEM768:MLKEM768:secp256r1:x25519"
    s_client = [line for line in log.read_text().splitlines() if line.startswith("s_client")][0]
    assert "-groups X25519MLKEM768:MLKEM768:secp256r1:x25519" in s_client
    assert "-connect example.test:443 -servername example.test" in s_client


def test_probe_connects_to_an_ipv6_address_without_a_server_name(fake_openssl, monkeypatch, tmp_path):
    log = tmp_path / "args.log"
    monkeypatch.setenv("FAKE_ARGS_LOG", str(log))
    monkeypatch.setenv("FAKE_SCLIENT", HYBRID_HANDSHAKE)
    r = tp.probe("[::1]:8443", None, 5, fake_openssl)
    assert (r["verdict"], r["target"]) == ("pass", "[::1]:8443")
    assert "-connect [::1]:8443 -noservername" in log.read_text()


def test_probe_survives_output_that_is_not_utf8(fake_openssl, monkeypatch):
    # A certificate subject can hold any bytes. \udcff is how Python carries byte 0xff.
    monkeypatch.setenv("FAKE_SCLIENT", "subject=O=caf\udcff\udcfe\n" + HYBRID_HANDSHAKE)
    monkeypatch.setenv("FAKE_RSA_CERT", "Subject: O=caf\udcff\n" + RSA_CERT_TEXT)
    r = tp.probe("example.test", None, 5, fake_openssl)
    assert r["verdict"] == "pass" and r["chain"][0]["key_algorithm"] == "rsaEncryption"


def test_probe_is_indeterminate_for_a_target_it_does_not_understand(fake_openssl):
    r = tp.probe("example.test:https", None, 5, fake_openssl)
    assert r["verdict"] == "indeterminate" and "not a probe target" in r["reason"]


def test_probe_is_indeterminate_when_the_handshake_was_refused(fake_openssl, monkeypatch):
    monkeypatch.setenv("FAKE_SCLIENT", FAILED_HANDSHAKE)
    monkeypatch.setenv("FAKE_SCLIENT_RC", "1")
    r = tp.probe("example.test", None, 5, fake_openssl)
    assert r["verdict"] == "indeterminate" and "no handshake completed" in r["reason"]


ALERT = ("40A7C8F001000000:error:0A00045C:SSL routines:ssl3_read_bytes:tlsv13 alert certificate "
         "required:ssl/record/rec_layer_s3.c:916:SSL alert number 116\n")


@pytest.mark.parametrize("code,stderr", [("1", ALERT), ("1", ""), ("0", ALERT)])
def test_probe_gives_no_verdict_when_the_server_ended_the_connection_with_an_error(
        fake_openssl, monkeypatch, code, stderr):
    # s_client prints the hybrid group it negotiated and THEN the server
    # refuses the connection. That output must not be read as a pass.
    monkeypatch.setenv("FAKE_SCLIENT", HYBRID_HANDSHAKE)
    monkeypatch.setenv("FAKE_SCLIENT_RC", code)
    monkeypatch.setenv("FAKE_SCLIENT_ERR", stderr)
    r = tp.probe("example.test", None, 5, fake_openssl)
    assert r["verdict"] == "indeterminate" and "ended the connection with an error" in r["reason"]
    assert r["handshake"]["group"] == "X25519MLKEM768"          # what was seen is still recorded
    if stderr:
        assert "tlsv13 alert certificate required" in r["reason"]
    # the same holds for a classical handshake: not a pass, and not a "fail" either
    monkeypatch.setenv("FAKE_SCLIENT", CLASSICAL_HANDSHAKE)
    assert tp.probe("example.test", None, 5, fake_openssl)["verdict"] == "indeterminate"


def test_the_wait_for_a_refusal_starts_when_the_handshake_is_done(fake_openssl, monkeypatch):
    # The network is slow: 1.3 s pass before the handshake completes, and the
    # server refuses 0.4 s after it. A wait counted from the start would have
    # run out before the handshake and missed the refusal.
    monkeypatch.setenv("FAKE_SCLIENT", HYBRID_HANDSHAKE)
    monkeypatch.setenv("FAKE_SLOW_START", "1.3")
    monkeypatch.setenv("FAKE_LATE_REFUSAL", "0.4")
    monkeypatch.setenv("FAKE_LATE_ALERT", ALERT)
    r = tp.probe("example.test", None, 10, fake_openssl)
    assert r["verdict"] == "indeterminate" and "tlsv13 alert certificate required" in r["reason"]


def test_a_short_timeout_still_answers_for_a_healthy_endpoint(fake_openssl, monkeypatch):
    # The wait for a refusal is part of the time allowed. It must not take all of it.
    monkeypatch.setenv("FAKE_SCLIENT", HYBRID_HANDSHAKE)
    monkeypatch.setenv("FAKE_LATE_REFUSAL", "30")          # the server never refuses; it waits for the client
    monkeypatch.setenv("FAKE_LATE_ALERT", ALERT)
    r = tp.probe("example.test", None, 1, fake_openssl)
    assert r["verdict"] == "pass"


def test_a_probe_that_runs_out_of_time_gets_no_verdict(fake_openssl, monkeypatch):
    monkeypatch.setenv("FAKE_SCLIENT", HYBRID_HANDSHAKE)
    monkeypatch.setenv("FAKE_SLOW_START", "5")
    r = tp.probe("example.test", None, 0.5, fake_openssl)
    assert r["verdict"] == "indeterminate" and "did not finish" in r["reason"]


def test_the_result_never_carries_the_path_the_openssl_was_started_from(fake_openssl, monkeypatch):
    # The result goes into a pull request. A path under someone's home
    # directory would tell every reader who and where they are.
    where = os.path.dirname(fake_openssl)
    monkeypatch.setenv("FAKE_SCLIENT", HYBRID_HANDSHAKE)
    passed = tp.probe("example.test", None, 5, fake_openssl)
    assert passed["verdict"] == "pass" and passed["client"].startswith("`fake-openssl list -tls-groups`")
    monkeypatch.setenv("FAKE_SLOW_START", "5")
    timed_out = tp.probe("example.test", None, 0.5, fake_openssl)
    monkeypatch.delenv("FAKE_SLOW_START")
    monkeypatch.setenv("FAKE_GROUPS", "secp256r1:x25519\n")
    no_groups = tp.probe("example.test", None, 5, fake_openssl)
    for result in (passed, timed_out, no_groups):
        assert where not in json.dumps(result)


def test_a_certificate_that_cannot_be_decoded_keeps_its_place_and_is_noted(fake_openssl, monkeypatch):
    monkeypatch.setenv("FAKE_SCLIENT", HYBRID_HANDSHAKE)
    monkeypatch.setenv("FAKE_X509_FAILS_ON", "AAAA")       # the leaf; the issuer still decodes
    r = tp.probe("example.test", None, 5, fake_openssl)
    assert r["verdict"] == "pass"
    assert [c["key_algorithm"] for c in r["chain"]] == [None, "id-ecPublicKey"]
    assert "certificate-not-read" in r["notes"] and "ca-key-p256" in r["notes"]
    # a chain with an unread certificate is not called classical: that is not known
    assert "classical-certificate-chain" not in r["notes"]


def test_probe_is_indeterminate_when_no_handshake_completes(fake_openssl, monkeypatch):
    monkeypatch.setenv("FAKE_SCLIENT", "connect: Connection refused\n")
    monkeypatch.setenv("FAKE_SCLIENT_RC", "1")
    r = tp.probe("example.test", None, 5, fake_openssl)
    assert r["verdict"] == "indeterminate" and "s_client exit 1" in r["reason"]


def test_probe_is_indeterminate_when_no_openssl_is_installed():
    r = tp.probe("example.test", None, 5, "openssl-that-is-not-installed")
    assert r["verdict"] == "indeterminate" and "could not be run" in r["reason"]


def test_an_openssl_named_by_path_that_will_not_start_is_an_error_not_a_verdict(tmp_path, capsys):
    not_a_program = tmp_path / "openssl"
    not_a_program.write_text("this is a text file, not a program\n")
    not_a_program.chmod(0o755)
    with pytest.raises(ValueError, match="could not be started"):
        tp.probe("example.test", None, 5, str(not_a_program))
    assert tp.main(["probe", "example.test", "--openssl", str(not_a_program)]) == 2
    capsys.readouterr()


# --- command line ----------------------------------------------------------

@pytest.mark.parametrize("handshake,code", [
    (HYBRID_HANDSHAKE, 0), (CLASSICAL_HANDSHAKE, 1), ("garbage\n", 2)])
def test_cli_probe_exit_codes(fake_openssl, monkeypatch, capsys, handshake, code):
    monkeypatch.setenv("FAKE_SCLIENT", handshake)
    assert tp.main(["probe", "example.test", "--openssl", fake_openssl]) == code
    assert json.loads(capsys.readouterr().out)["schema"] == tp.SCHEMA


def test_cli_never_answers_1_for_its_own_failure(tmp_path, capsys, fake_openssl):
    # exit 1 means "the endpoint is classical"
    assert tp.main(["probe", "example.test:https", "--openssl", fake_openssl]) == 2
    assert tp.main(["probe", "example.test", "--openssl", str(tmp_path / "no-such-openssl")]) == 2
    assert "could not be started" in capsys.readouterr().err


def test_the_probe_has_no_command_that_judges_saved_output(capsys):
    # Text alone cannot say whether the connection survived; only a run can.
    with pytest.raises(SystemExit) as stop:
        tp.main(["parse", "saved.txt"])
    assert stop.value.code == 2
    capsys.readouterr()


