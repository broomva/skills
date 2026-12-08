import json

import pytest

import tls_probe as tp
from conftest import (CLASSICAL_HANDSHAKE, EC_CERT_TEXT, HYBRID_HANDSHAKE, RSA_CERT_TEXT,
                      TLS12_HANDSHAKE)


# --- parsing ---------------------------------------------------------------

def test_parse_hybrid_handshake():
    assert tp.parse_handshake(HYBRID_HANDSHAKE) == {
        "protocol": "TLSv1.3", "group": "X25519MLKEM768",
        "peer_signature_type": "rsa_pss_rsae_sha256"}


def test_parse_classical_handshake_reads_the_temp_key_line():
    h = tp.parse_handshake(CLASSICAL_HANDSHAKE)
    assert (h["protocol"], h["group"]) == ("TLSv1.3", "X25519")


def test_parse_tls12_handshake_with_the_older_field_names():
    h = tp.parse_handshake(TLS12_HANDSHAKE)
    assert (h["protocol"], h["group"]) == ("TLSv1.2", "ECDH")


def test_parse_handshake_of_a_failed_connection_is_all_none():
    assert tp.parse_handshake("connect: Connection refused\n") == {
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


# --- the probe, against a scripted openssl ---------------------------------

def test_probe_passes_on_a_hybrid_handshake_and_reads_the_chain(fake_openssl, monkeypatch):
    monkeypatch.setenv("FAKE_SCLIENT", HYBRID_HANDSHAKE)
    r = tp.probe("example.test", None, 5, fake_openssl)
    assert r["verdict"] == "pass" and r["target"] == "example.test:443"
    assert [c["key_algorithm"] for c in r["chain"]] == ["rsaEncryption", "id-ecPublicKey"]
    assert "ca-key-p256" in r["notes"]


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


def test_probe_is_indeterminate_when_no_handshake_completes(fake_openssl, monkeypatch):
    monkeypatch.setenv("FAKE_SCLIENT", "connect: Connection refused\n")
    monkeypatch.setenv("FAKE_SCLIENT_RC", "1")
    r = tp.probe("example.test", None, 5, fake_openssl)
    assert r["verdict"] == "indeterminate" and "s_client exit 1" in r["reason"]


def test_probe_is_indeterminate_when_openssl_is_missing(tmp_path):
    r = tp.probe("example.test", None, 5, str(tmp_path / "no-such-openssl"))
    assert r["verdict"] == "indeterminate" and "could not be run" in r["reason"]


# --- command line ----------------------------------------------------------

@pytest.mark.parametrize("handshake,code", [
    (HYBRID_HANDSHAKE, 0), (CLASSICAL_HANDSHAKE, 1), ("garbage\n", 2)])
def test_cli_probe_exit_codes(fake_openssl, monkeypatch, capsys, handshake, code):
    monkeypatch.setenv("FAKE_SCLIENT", handshake)
    assert tp.main(["probe", "example.test", "--openssl", fake_openssl]) == code
    assert json.loads(capsys.readouterr().out)["schema"] == tp.SCHEMA


def test_cli_parse_reads_a_saved_handshake(tmp_path, capsys):
    saved = tmp_path / "s_client.txt"
    saved.write_text(CLASSICAL_HANDSHAKE)
    assert tp.main(["parse", str(saved)]) == 1
    assert json.loads(capsys.readouterr().out)["handshake"]["group"] == "X25519"
