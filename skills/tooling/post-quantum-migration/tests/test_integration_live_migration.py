"""A real migration, end to end, against a real TLS server.

A fixture project keeps its TLS groups in `tls.conf`. Each commit is "deployed"
by starting `openssl s_server` with the groups that commit names, and the
verifier then judges the commit by handshaking with that server. Nothing here
is scripted: the verdicts come from live handshakes.

Needs an openssl that can offer a post-quantum group (OpenSSL 3.5 or later).
On an older openssl every test in this file is SKIPPED, with the reason shown.
Set REQUIRE_LIVE_HANDSHAKES=1 to make that an error instead, which is what the
CI job that exists to run these tests does.
"""
import json
import os
import shutil
import socket
import subprocess
import time

import pytest

import migration_verify as mv
import tls_probe as tp
from test_migration_verify import commit, git

OPENSSL = shutil.which("openssl")
_ABLE, _WHY = tp.client_offers_pq(OPENSSL, 10) if OPENSSL else (False, "openssl is not installed")
if os.environ.get("REQUIRE_LIVE_HANDSHAKES") == "1" and not _ABLE:
    raise RuntimeError(f"REQUIRE_LIVE_HANDSHAKES=1, but the live tests cannot run: {_WHY}")
pytestmark = pytest.mark.skipif(not _ABLE, reason=f"live handshake tests need a post-quantum openssl: {_WHY}")


def free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


class Deployment:
    """`openssl s_server` running with the groups one commit's tls.conf names."""

    def __init__(self, repo, tmp_path):
        self.repo, self.port, self.proc = repo, free_port(), None
        self.key, self.cert = tmp_path / "key.pem", tmp_path / "cert.pem"
        subprocess.run([OPENSSL, "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-keyout", str(self.key),
                        "-out", str(self.cert), "-subj", "/CN=localhost", "-days", "2"],
                       check=True, capture_output=True)

    def deploy(self, commit_id, *server_options):
        self.stop()
        conf = git(self.repo, "show", f"{commit_id}:tls.conf")
        groups = conf.split("groups", 1)[1].strip()
        self.proc = subprocess.Popen(
            [OPENSSL, "s_server", "-accept", f"127.0.0.1:{self.port}", "-cert", str(self.cert),
             "-key", str(self.key), "-groups", groups, "-www", *server_options],
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        deadline = time.time() + 10
        while time.time() < deadline:
            try:
                socket.create_connection(("127.0.0.1", self.port), timeout=0.2).close()
                return
            except OSError:
                time.sleep(0.1)
        raise RuntimeError("s_server did not start")

    def stop(self):
        if self.proc:
            self.proc.terminate()
            self.proc.wait(timeout=10)
            self.proc = None

    @property
    def target(self):
        return f"127.0.0.1:{self.port}"


@pytest.fixture
def project(tmp_path, monkeypatch):
    root = tmp_path / "project"
    root.mkdir()
    git(root, "init", "-q")
    base = commit(root, {"tls.conf": "groups X25519:P-256\n",
                         "test.sh": "grep -q '^groups ' tls.conf\n"}, "classical key exchange")
    monkeypatch.chdir(root)
    deployment = Deployment(root, tmp_path)
    yield root, base, deployment
    deployment.stop()


def verify(args, capsys):
    code = mv.main(args)
    return code, json.loads(capsys.readouterr().out)


def test_the_probe_tells_a_classical_deployment_from_a_hybrid_one(project):
    root, base, deployment = project
    deployment.deploy(base)
    before = tp.probe(deployment.target, "localhost", 10, OPENSSL)
    assert before["verdict"] == "fail" and "classical" in before["reason"]
    assert before["handshake"]["group"] in ("X25519", "ECDH, prime256v1")

    head = commit(root, {"tls.conf": "groups X25519MLKEM768:X25519\n"}, "hybrid key exchange")
    deployment.deploy(head)
    after = tp.probe(deployment.target, "localhost", 10, OPENSSL)
    assert after["verdict"] == "pass" and after["handshake"]["group"] == "X25519MLKEM768"


def test_the_probe_finds_a_hybrid_group_a_default_client_does_not_lead_with(project):
    # The server speaks one hybrid group only, and not the common one.
    root, _base, deployment = project
    head = commit(root, {"tls.conf": "groups SecP384r1MLKEM1024\n"}, "the P-384 hybrid only")
    deployment.deploy(head)
    r = tp.probe(deployment.target, "localhost", 10, OPENSSL)
    assert r["verdict"] == "pass" and r["handshake"]["group"] == "SecP384r1MLKEM1024"


def test_a_server_held_to_tls_1_2_fails_whatever_groups_it_names(project):
    root, _base, deployment = project
    head = commit(root, {"tls.conf": "groups X25519MLKEM768:X25519\n"}, "hybrid key exchange")
    deployment.deploy(head, "-tls1_2")
    r = tp.probe(deployment.target, "localhost", 10, OPENSSL)
    assert r["verdict"] == "fail" and r["reason"] == "negotiated TLSv1.2, not TLSv1.3"


def test_a_server_that_demands_a_client_certificate_gets_no_verdict(project):
    # The key exchange is hybrid, and then the server refuses the client. The
    # probe must say it could not tell, every time, not only when it loses a race.
    root, _base, deployment = project
    head = commit(root, {"tls.conf": "groups X25519MLKEM768\n"}, "hybrid, behind mutual TLS")
    deployment.deploy(head, "-tls1_3", "-Verify", "1")
    for _ in range(3):
        r = tp.probe(deployment.target, "localhost", 10, OPENSSL)
        assert r["verdict"] == "indeterminate" and "ended the connection with an error" in r["reason"]


def test_a_finite_field_only_server_is_classical_not_indeterminate(project):
    # The probe offers the client's classical groups after the post-quantum
    # ones, so a server with nothing post-quantum still completes a handshake
    # and gets a verdict.
    root, _base, deployment = project
    head = commit(root, {"tls.conf": "groups ffdhe2048\n"}, "finite-field only")
    deployment.deploy(head)
    r = tp.probe(deployment.target, "localhost", 10, OPENSSL)
    assert r["verdict"] == "fail" and r["handshake"]["group"] == "DH"


def test_a_migration_commit_passes_only_once_it_is_deployed(project, capsys):
    root, base, deployment = project
    head = commit(root, {"tls.conf": "groups X25519MLKEM768:X25519\n"}, "hybrid key exchange")
    # X25519 stays on the edited line as the fallback, and the run says so.
    args = ["--base-ref", base, "--test-cmd", "sh test.sh", "--probe", deployment.target,
            "--allow-kept-classical"]

    deployment.deploy(base)                     # the commit exists but the old config is still live
    code, receipt = verify(args, capsys)
    assert code == 1 and "probe failed" in receipt["reasons"][0]

    deployment.deploy(head)                     # now the migrated commit is what is running
    code, receipt = verify(args, capsys)
    assert code == 0 and receipt["verdict"] == "PASS"
    assert receipt["evidence"] == "names, tests and a live handshake"
    assert receipt["probes"][0]["handshake"]["group"] == "X25519MLKEM768"
    assert receipt["resolved"] == [{"path": "tls.conf", "rule": "named-curve", "match": "P-256",
                                    "count": 1, "now": "source"}]


def test_a_rollback_is_caught(project, capsys):
    root, base, deployment = project
    hybrid = commit(root, {"tls.conf": "groups X25519MLKEM768:X25519\n"}, "hybrid key exchange")
    rolled_back = commit(root, {"tls.conf": "groups X25519:P-256\n"}, "revert")
    deployment.deploy(rolled_back)
    code, receipt = verify(["--base-ref", hybrid, "--test-cmd", "sh test.sh",
                            "--probe", deployment.target], capsys)
    assert code == 1
    assert any("introduced" in r for r in receipt["reasons"])
    assert any("removed" in r for r in receipt["reasons"])
    assert any("probe failed" in r for r in receipt["reasons"])


def test_an_unreachable_deployment_is_unverified_not_passed(project, capsys):
    root, base, deployment = project
    commit(root, {"tls.conf": "groups X25519MLKEM768:X25519\n"}, "hybrid key exchange")
    code, receipt = verify(["--base-ref", base, "--test-cmd", "sh test.sh",
                            "--probe", deployment.target], capsys)   # nothing is listening
    assert code == 3 and receipt["verdict"] == "UNVERIFIED"
