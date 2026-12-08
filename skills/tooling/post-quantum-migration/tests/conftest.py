import os
import stat
import sys
import textwrap

import pytest

SCRIPTS = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "scripts")
sys.path.insert(0, os.path.abspath(SCRIPTS))

HYBRID_HANDSHAKE = textwrap.dedent("""\
    CONNECTED(00000005)
    ---
    Certificate chain
     0 s:CN=example.test
    -----BEGIN CERTIFICATE-----
    AAAA
    -----END CERTIFICATE-----
     1 s:C=US, O=Example CA, CN=E1
    -----BEGIN CERTIFICATE-----
    BBBB
    -----END CERTIFICATE-----
    ---
    Peer signing digest: SHA256
    Peer signature type: rsa_pss_rsae_sha256
    Negotiated TLS1.3 group: X25519MLKEM768
    ---
    New, TLSv1.3, Cipher is TLS_AES_128_GCM_SHA256
    Protocol: TLSv1.3
    """)

CLASSICAL_HANDSHAKE = textwrap.dedent("""\
    CONNECTED(00000005)
    ---
    Peer signing digest: SHA256
    Peer signature type: ecdsa_secp256r1_sha256
    Peer Temp Key: X25519, 253 bits
    ---
    New, TLSv1.3, Cipher is TLS_AES_256_GCM_SHA384
    Protocol: TLSv1.3
    """)

TLS12_HANDSHAKE = textwrap.dedent("""\
    CONNECTED(00000003)
    ---
    Server Temp Key: ECDH, P-256, 256 bits
    ---
    New, TLSv1.2, Cipher is ECDHE-RSA-AES256-GCM-SHA384
    Protocol  : TLSv1.2
    """)

RSA_CERT_TEXT = textwrap.dedent("""\
            Subject Public Key Info:
                Public Key Algorithm: rsaEncryption
                    Public-Key: (2048 bit)
    """)

EC_CERT_TEXT = textwrap.dedent("""\
            Subject Public Key Info:
                Public Key Algorithm: id-ecPublicKey
                    Public-Key: (256 bit field, 128 bit security level)
                    ASN1 OID: prime256v1
                    NIST CURVE: P-256
    """)

FAKE_OPENSSL = textwrap.dedent("""\
    #!/usr/bin/env python3
    # Stand-in for openssl, driven by environment variables, so the probe's
    # control flow can be tested without a network or a particular build.
    # Answers are written as bytes, so a test can script output that is not
    # valid UTF-8. With FAKE_ARGS_LOG set, each call's arguments are appended
    # to that file, one call per line.
    import os, sys
    args = sys.argv[1:]
    def say(name):
        sys.stdout.buffer.write(os.fsencode(os.environ.get(name, "")))
    if os.environ.get("FAKE_ARGS_LOG"):
        with open(os.environ["FAKE_ARGS_LOG"], "a") as fh:
            fh.write(" ".join(args) + "\\n")
    if args[:1] == ["list"]:
        say("FAKE_GROUPS")
        sys.exit(int(os.environ.get("FAKE_LIST_RC", "0")))
    if args[:1] == ["s_client"]:
        import time
        time.sleep(float(os.environ.get("FAKE_SLOW_START", "0")))       # a slow network before the handshake
        say("FAKE_SCLIENT")
        sys.stdout.flush()
        late = float(os.environ.get("FAKE_LATE_REFUSAL", "0"))           # the server refuses this long after it
        if late:
            import select
            hung_up, _, _ = select.select([sys.stdin], [], [], late)
            if hung_up:                           # the client closed its input before the refusal came
                sys.exit(0)
            sys.stderr.write(os.environ.get("FAKE_LATE_ALERT", ""))
            sys.exit(1)
        sys.stderr.write(os.environ.get("FAKE_SCLIENT_ERR", ""))
        sys.exit(int(os.environ.get("FAKE_SCLIENT_RC", "0")))
    if args[:1] == ["x509"]:
        pem = sys.stdin.read()
        if os.environ.get("FAKE_X509_FAILS_ON") and os.environ["FAKE_X509_FAILS_ON"] in pem:
            sys.exit(1)                           # this certificate cannot be decoded
        say("FAKE_EC_CERT" if "BBBB" in pem else "FAKE_RSA_CERT")
        sys.exit(0)
    sys.exit(64)
    """)

FAILED_HANDSHAKE = textwrap.dedent("""\
    CONNECTED(00000005)
    ---
    no peer certificate available
    ---
    New, (NONE), Cipher is (NONE)
    Protocol: TLSv1.3
    """)


@pytest.fixture
def fake_openssl(tmp_path, monkeypatch):
    """Path to a fake openssl; set FAKE_* variables to script its answers."""
    path = tmp_path / "fake-openssl"
    path.write_text(FAKE_OPENSSL)
    path.chmod(path.stat().st_mode | stat.S_IEXEC)
    monkeypatch.setenv("FAKE_GROUPS", "secp256r1:x25519:MLKEM768:X25519MLKEM768\n")
    monkeypatch.setenv("FAKE_RSA_CERT", RSA_CERT_TEXT)
    monkeypatch.setenv("FAKE_EC_CERT", EC_CERT_TEXT)
    return str(path)
