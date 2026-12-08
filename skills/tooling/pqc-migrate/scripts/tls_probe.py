#!/usr/bin/env python3
"""Ask a live TLS endpoint what it negotiates, and say whether the key exchange
is post-quantum.

    tls_probe.py probe HOST[:PORT] [--servername NAME] [--timeout S] [--openssl PATH]
    tls_probe.py parse [FILE]          # parse saved `openssl s_client` output

`probe` drives the local `openssl s_client`. A client that cannot OFFER a
post-quantum group will negotiate a classical one with every server, so the
probe first checks the client and refuses to give a verdict when the client is
not able to ask the question.

Exit codes
    0  TLS 1.3 with a post-quantum or hybrid key exchange
    1  the handshake completed without one
    2  could not determine (no usable openssl, client cannot offer a
       post-quantum group, connection failed, output not understood)
"""
from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys

SCHEMA = "pqc-migrate/tls-probe/1"
_PQ_GROUP = re.compile(r"(?i)mlkem|kyber|sntrup")
_CERT = re.compile(r"-----BEGIN CERTIFICATE-----.*?-----END CERTIFICATE-----", re.S)


def parse_handshake(text: str) -> dict:
    """Protocol, key-exchange group and peer signature type from s_client output."""
    def first(pattern):
        m = re.search(pattern, text, re.M)
        return m.group(1).strip() if m else None

    protocol = first(r"^Protocol\s*:\s*(\S+)") or first(r"^New, (TLSv[\d.]+|SSLv\d)")
    group = (first(r"^Negotiated TLS1\.3 group:\s*(\S+)")
             or first(r"^(?:Peer|Server) Temp Key:\s*([^,\n]+)"))
    return {
        "protocol": protocol,
        "group": group,
        "peer_signature_type": first(r"^Peer signature type:\s*(\S+)"),
    }


def parse_certificate_text(text: str) -> dict:
    """Key algorithm, size and curve from `openssl x509 -noout -text` output."""
    def first(pattern):
        m = re.search(pattern, text)
        return m.group(1).strip() if m else None

    bits = first(r"Public-Key:\s*\((\d+) bit")
    return {
        "key_algorithm": first(r"Public Key Algorithm:\s*(\S+)"),
        "key_bits": int(bits) if bits else None,
        "curve": first(r"NIST CURVE:\s*(\S+)") or first(r"ASN1 OID:\s*(\S+)"),
    }


def classify(handshake: dict, chain: list[dict]) -> dict:
    """Verdict and notes for a parsed handshake. Pure: no I/O."""
    protocol, group = handshake.get("protocol"), handshake.get("group")
    notes = []
    if not protocol or not group:
        return {"verdict": "indeterminate",
                "reason": "the handshake output names no protocol or no key-exchange group",
                "notes": notes}
    pq = bool(_PQ_GROUP.search(group))
    for position, cert in enumerate(chain):
        if cert.get("curve") in ("P-256", "prime256v1"):
            notes.append("ca-key-p256" if position else "leaf-key-p256")
    if chain and all(c.get("key_algorithm") in ("rsaEncryption", "id-ecPublicKey") for c in chain):
        notes.append("classical-certificate-chain")
    if protocol != "TLSv1.3":
        return {"verdict": "fail", "reason": f"negotiated {protocol}, not TLSv1.3", "notes": notes}
    if not pq:
        return {"verdict": "fail", "reason": f"key exchange {group} is classical", "notes": notes}
    return {"verdict": "pass", "reason": f"TLSv1.3 with {group}", "notes": notes}


def client_offers_pq(openssl: str, timeout: float) -> tuple[bool, str]:
    """Whether this openssl can offer a post-quantum TLS group, and how we know."""
    for args in (["list", "-tls-groups"], ["list", "-kem-algorithms"]):
        try:
            r = subprocess.run([openssl, *args], capture_output=True, text=True, timeout=timeout)
        except (OSError, subprocess.TimeoutExpired) as exc:
            return False, f"{openssl} could not be run: {exc}"
        if r.returncode == 0 and _PQ_GROUP.search(r.stdout):
            return True, f"`{openssl} {' '.join(args)}` lists a post-quantum group"
    return False, f"{openssl} lists no post-quantum TLS group or KEM"


def probe(target: str, servername: str | None, timeout: float, openssl: str) -> dict:
    host, _, port = target.partition(":")
    port = port or "443"
    result = {"schema": SCHEMA, "target": f"{host}:{port}", "handshake": {}, "chain": []}

    able, how = client_offers_pq(openssl, timeout)
    result["client"] = how
    if not able:
        result.update(verdict="indeterminate", reason=how, notes=[])
        return result
    try:
        r = subprocess.run(
            [openssl, "s_client", "-connect", f"{host}:{port}", "-servername", servername or host,
             "-showcerts"],
            stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=timeout)
    except (OSError, subprocess.TimeoutExpired) as exc:
        result.update(verdict="indeterminate", reason=f"s_client did not finish: {exc}", notes=[])
        return result

    result["handshake"] = parse_handshake(r.stdout)
    if not result["handshake"]["protocol"]:
        result.update(verdict="indeterminate", notes=[],
                      reason=f"no handshake completed (s_client exit {r.returncode})")
        return result
    for pem in _CERT.findall(r.stdout):
        try:
            x = subprocess.run([openssl, "x509", "-noout", "-text"], input=pem,
                               capture_output=True, text=True, timeout=timeout)
        except (OSError, subprocess.TimeoutExpired):
            continue
        if x.returncode == 0:
            result["chain"].append(parse_certificate_text(x.stdout))
    result.update(classify(result["handshake"], result["chain"]))
    return result


EXIT = {"pass": 0, "fail": 1, "indeterminate": 2}


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("probe", help="handshake with a live endpoint")
    p.add_argument("target", help="HOST or HOST:PORT")
    p.add_argument("--servername")
    p.add_argument("--timeout", type=float, default=20.0)
    p.add_argument("--openssl", default="openssl")
    q = sub.add_parser("parse", help="parse saved s_client output")
    q.add_argument("file", nargs="?", default="-")
    args = ap.parse_args(argv)

    if args.cmd == "probe":
        result = probe(args.target, args.servername, args.timeout, args.openssl)
    else:
        text = sys.stdin.read() if args.file == "-" else open(args.file, encoding="utf-8").read()
        handshake = parse_handshake(text)
        result = {"schema": SCHEMA, "handshake": handshake, "chain": [], **classify(handshake, [])}
    json.dump(result, sys.stdout, indent=2)
    sys.stdout.write("\n")
    return EXIT[result["verdict"]]


if __name__ == "__main__":
    sys.exit(main())
