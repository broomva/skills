"""A real migration, end to end, against a real TLS server.

A fixture project keeps its TLS groups in `tls.conf`. Each commit is "deployed"
by starting `openssl s_server` with the groups that commit names, and the
verifier then judges the commit by handshaking with that server. Nothing here
is scripted: the verdicts come from live handshakes.

Needs an openssl that can offer a post-quantum group (OpenSSL 3.5 or later).
On an older openssl every test in this file is SKIPPED, with the reason shown.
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

    def deploy(self, commit_id):
        self.stop()
        conf = git(self.repo, "show", f"{commit_id}:tls.conf")
        groups = conf.split("groups", 1)[1].strip()
        self.proc = subprocess.Popen(
            [OPENSSL, "s_server", "-accept", f"127.0.0.1:{self.port}", "-cert", str(self.cert),
             "-key", str(self.key), "-groups", groups, "-www"],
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
    assert before["verdict"] == "fail" and before["handshake"]["group"] == "X25519"

    head = commit(root, {"tls.conf": "groups X25519MLKEM768:X25519\n"}, "hybrid key exchange")
    deployment.deploy(head)
    after = tp.probe(deployment.target, "localhost", 10, OPENSSL)
    assert after["verdict"] == "pass" and after["handshake"]["group"] == "X25519MLKEM768"


def test_a_migration_commit_passes_only_once_it_is_deployed(project, capsys):
    root, base, deployment = project
    head = commit(root, {"tls.conf": "groups X25519MLKEM768:X25519\n"}, "hybrid key exchange")
    args = ["--base-ref", base, "--test-cmd", "sh test.sh", "--probe", deployment.target]

    deployment.deploy(base)                     # the commit exists but the old config is still live
    code, receipt = verify(args, capsys)
    assert code == 1 and "probe failed" in receipt["reasons"][0]

    deployment.deploy(head)                     # now the migrated commit is what is running
    code, receipt = verify(args, capsys)
    assert code == 0 and receipt["verdict"] == "PASS"
    assert receipt["probes"][0]["handshake"]["group"] == "X25519MLKEM768"
    assert receipt["resolved"] == [{"path": "tls.conf", "rule": "named-curve", "match": "P-256", "count": 1}]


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
