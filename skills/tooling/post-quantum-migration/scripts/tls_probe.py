#!/usr/bin/env python3
"""Ask a live TLS endpoint what it negotiates, and say whether the key exchange
is post-quantum.

    tls_probe.py probe TARGET [--servername NAME] [--timeout S] [--openssl PATH]

TARGET is HOST, HOST:PORT, [IPV6]:PORT or an https:// URL. The port defaults
to 443. --timeout bounds each step (asking openssl for its groups, the
handshake, reading each certificate), not the whole run.

Once s_client reports the handshake done, the probe waits one more second (or
half of --timeout, if that is shorter) for the server to refuse the
connection, which a server that requires a client certificate does. A refusal that arrives later than that is not seen, and the
probe then reports the group that was negotiated.

`probe` drives the local `openssl s_client`. A client that does not OFFER a
post-quantum group negotiates a classical one with every server, so the probe
first asks the client which groups it has, refuses to give a verdict when none
is post-quantum, and otherwise offers every one of them, post-quantum first.

The verdict is for a handshake this tool ran itself, with its exit status in
hand. It does not judge saved output: text alone cannot say whether the
connection survived.

Exit codes
    0  TLS 1.3 with a post-quantum or hybrid key exchange
    1  the handshake completed without one
    2  could not determine: no usable openssl, a client with no post-quantum
       group (OpenSSL before 3.5), no completed handshake, a connection the
       server ended with an error (for example one that requires a client
       certificate), a target that was not understood, or any failure of the
       tool itself
"""
from __future__ import annotations

import argparse
import ipaddress
import json
import os
import re
import subprocess
import sys
import threading
import time
import urllib.parse

SCHEMA = "post-quantum-migration/tls-probe/1"
_PQ_GROUP = re.compile(r"(?i)mlkem|kyber")
_PQ_CERT_KEY = re.compile(r"(?i)ml-?dsa|slh-?dsa|fn-?dsa|falcon|dilithium|sphincs|xmss|lms")
_CERT = re.compile(r"-----BEGIN CERTIFICATE-----.*?-----END CERTIFICATE-----", re.S)
_NO_HANDSHAKE = {"protocol": None, "group": None, "peer_signature_type": None}


def parse_target(target: str) -> tuple[str, int]:
    """Host and port from HOST, HOST:PORT, an IPv6 address, [IPV6]:PORT or an
    https:// URL. Anything else is refused, not guessed at."""
    text = target.strip()

    def port_of(digits: str) -> int:
        if not re.fullmatch(r"[0-9]{1,5}", digits):       # int() would accept "4_43" and " 443"
            raise ValueError("the port is not a number")
        return int(digits)

    try:
        if "://" in text:
            url = urllib.parse.urlsplit(text)
            if url.scheme.lower() != "https":
                raise ValueError("only https:// URLs name a TLS endpoint")
            host, port = url.hostname, 443 if url.port is None else url.port
        elif text.startswith("["):
            host, bracket, rest = text[1:].partition("]")
            if not bracket or (rest and not rest.startswith(":")):
                raise ValueError("unbalanced brackets")
            host, port = str(ipaddress.ip_address(host)), port_of(rest[1:]) if rest else 443
        elif text.count(":") > 1:
            host, port = str(ipaddress.ip_address(text)), 443     # a bare IPv6 address
        else:
            host, _, rest = text.partition(":")
            port = port_of(rest) if rest or ":" in text else 443
        if not _is_ip(host or ""):
            # A fully qualified name may end in a dot; an internationalised
            # one is sent in its ASCII form.
            host = (host or "").removesuffix(".").encode("idna").decode("ascii")
            if not re.fullmatch(r"[A-Za-z0-9]([A-Za-z0-9.-]*[A-Za-z0-9])?", host):
                raise ValueError("not a host name")
        if not 0 < port < 65536:
            raise ValueError("port out of range")
    except (ValueError, UnicodeError) as exc:
        raise ValueError(f"not a probe target: {target!r} ({exc}); want HOST, HOST:PORT, "
                         "[IPV6]:PORT or an https:// URL") from None
    return host, port


def _is_ip(host: str) -> bool:
    try:
        ipaddress.ip_address(host.split("%")[0])
        return True
    except ValueError:
        return False


def parse_handshake(text: str) -> dict:
    """Protocol, key-exchange group and peer signature type from s_client output.

    A handshake that did not complete has none of them, even though s_client
    still prints a protocol line for it.
    """
    def first(pattern):
        m = re.search(pattern, text, re.M)
        return m.group(1).strip() if m else None

    if re.search(r"^New, \(NONE\)", text, re.M):
        return dict(_NO_HANDSHAKE)
    # The session block indents its "Protocol  :" line; prefer it to the "New,"
    # line, which older clients print as "TLSv1/SSLv3" whatever was negotiated.
    protocol = first(r"^[ \t]*Protocol\s*:\s*(\S+)") or first(r"^New, (TLSv[\d.]+|SSLv\d)")
    group = (first(r"^Negotiated TLS1\.3 group:\s*(\S+)")
             or first(r"^(?:Peer|Server) Temp Key:\s*(.+?)\s*$"))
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
    if not protocol:
        return {"verdict": "indeterminate", "reason": "the handshake output names no protocol",
                "notes": notes}
    for position, cert in enumerate(chain):
        if cert.get("curve") in ("P-256", "prime256v1"):
            notes.append("ca-key-p256" if position else "leaf-key-p256")
    # Classical means "no post-quantum key algorithm", not a list of classical
    # ones: Ed25519 and RSA-PSS certificates are classical too.
    if chain and all(c.get("key_algorithm") and not _PQ_CERT_KEY.search(c["key_algorithm"]) for c in chain):
        notes.append("classical-certificate-chain")
    # The protocol is judged first: a TLS 1.2 handshake with static RSA key
    # exchange names no group at all, and it is still a fail, not a "cannot tell".
    if protocol != "TLSv1.3":
        return {"verdict": "fail", "reason": f"negotiated {protocol}, not TLSv1.3", "notes": notes}
    if not group:
        return {"verdict": "indeterminate",
                "reason": "the handshake output names no key-exchange group", "notes": notes}
    pq = bool(_PQ_GROUP.search(group))
    if not pq:
        return {"verdict": "fail", "reason": f"key exchange {group} is classical", "notes": notes}
    return {"verdict": "pass", "reason": f"TLSv1.3 with {group}", "notes": notes}


def _run(argv: list[str], timeout: float, stdin: str | None = None) -> subprocess.CompletedProcess:
    # errors="replace": a certificate can hold bytes that are not UTF-8.
    return subprocess.run(argv, input=stdin, stdin=None if stdin is not None else subprocess.DEVNULL,
                          capture_output=True, text=True, errors="replace", timeout=timeout)


_HANDSHAKE_DONE = re.compile(r"^New, ", re.M)       # s_client's summary line, printed once it is through


def _handshake(argv: list[str], timeout: float, linger: float = 1.0) -> subprocess.CompletedProcess:
    """Run s_client and give the server a moment to answer before hanging up.

    With its input already closed, s_client leaves as soon as the handshake is
    done. A server that then REFUSES the connection (it wanted a client
    certificate, say) sends its alert a moment later, and whether s_client saw
    it was a race. So the input is held open until `linger` seconds AFTER
    s_client has printed its handshake summary; a slow start does not eat into
    that wait. If the alert arrives, s_client exits non-zero by itself.
    """
    # The wait is part of the time allowed, so it takes at most half of it:
    # with a short --timeout a healthy endpoint must still get an answer.
    linger = min(linger, timeout / 2)
    proc = subprocess.Popen(argv, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                            stderr=subprocess.PIPE, text=True, errors="replace")
    out, err = [], []

    def drain(stream, into):
        for line in stream:
            into.append(line)

    readers = [threading.Thread(target=drain, args=(proc.stdout, out), daemon=True),
               threading.Thread(target=drain, args=(proc.stderr, err), daemon=True)]
    for reader in readers:
        reader.start()
    deadline = time.monotonic() + timeout
    through_at = None
    while proc.poll() is None:
        now = time.monotonic()
        if through_at is None and _HANDSHAKE_DONE.search("".join(out)):
            through_at = now
        if through_at is not None and now - through_at >= linger:
            break                                  # it stayed connected: hang up
        if now >= deadline:
            proc.kill()
            proc.wait()
            raise subprocess.TimeoutExpired(argv, timeout)
        time.sleep(0.02)
    try:
        proc.stdin.close()
    except OSError:
        pass
    try:
        proc.wait(timeout=max(0.1, deadline - time.monotonic()))
    except subprocess.TimeoutExpired:
        proc.kill()
        proc.wait()
        raise
    for reader in readers:
        reader.join(timeout=5)
    return subprocess.CompletedProcess(argv, proc.returncode, "".join(out), "".join(err))


_ALERT = re.compile(r"(?i)\b(?:tlsv1\d?|sslv3) alert [a-z ]+")


def rejection(text: str, returncode: int) -> str | None:
    """Why an s_client run does not count as a completed connection: it exited
    non-zero, or it printed a TLS alert."""
    alert = _ALERT.search(text or "")
    if alert or returncode != 0:
        return f"s_client exit {returncode} ({alert.group(0).strip() if alert else 'no alert text'})"
    return None


def judge(stdout: str, stderr: str, returncode: int, chain: list[dict]) -> dict:
    """Handshake, verdict, reason and notes for one s_client run."""
    handshake = parse_handshake(stdout)
    if not handshake["protocol"]:
        return {"handshake": handshake, "verdict": "indeterminate", "notes": [],
                "reason": f"no handshake completed (s_client exit {returncode})"}
    rejected = rejection(stdout + "\n" + (stderr or ""), returncode)
    if rejected:
        # s_client prints the group it negotiated even when the server then
        # refuses the connection. A refused connection is not a pass, and it
        # is not evidence of a classical endpoint either.
        return {"handshake": handshake, "verdict": "indeterminate", "notes": [],
                "reason": f"the server ended the connection with an error: {rejected}. An endpoint "
                          "that requires a client certificate cannot be probed without one"}
    result = {"handshake": handshake, **classify(handshake, chain)}
    # The probe judges the key exchange, not who the peer is. Say so when
    # openssl did not verify the certificate, so a pass is not read as more.
    if "Verify return code: 0 (ok)" not in stdout:
        result["notes"].append("certificate-not-verified")
    return result


def client_groups(openssl: str, timeout: float) -> tuple[list[str], str]:
    """The TLS groups this openssl can offer, post-quantum first, and how we know.

    The list is empty when none of them is post-quantum.
    """
    # The result is meant to be pasted into a pull request, so it names the
    # program and never the path it was started from: a path under someone's
    # home directory says who and where they are.
    name = os.path.basename(openssl) or "openssl"
    try:
        r = _run([openssl, "list", "-tls-groups"], timeout)
    except OSError as exc:
        # A bare name that is not on PATH is "no usable openssl": could not
        # determine. A path the caller typed that will not start is a mistake
        # in the command, and gets an error instead of a verdict.
        if os.sep in openssl:
            raise ValueError(f"--openssl {openssl!r} could not be started: {exc}") from None
        return [], f"{name} could not be run: {exc.strerror or type(exc).__name__}"
    except subprocess.TimeoutExpired:
        return [], f"{name} could not be run: no answer within {timeout:g} s"
    names = [n for n in re.split(r"[:\s]+", r.stdout) if re.fullmatch(r"[A-Za-z0-9_.-]+", n)] \
        if r.returncode == 0 else []
    safe = [n for n in names if _PQ_GROUP.search(n)]
    if not safe:
        return [], f"`{name} list -tls-groups` names no post-quantum TLS group " \
                   "(needs OpenSSL 3.5 or newer; --openssl PATH selects another one)"
    hybrid = [n for n in safe if not re.match(r"(?i)mlkem", n)]
    ordered = hybrid + [n for n in safe if n not in hybrid] + [n for n in names if n not in safe]
    return ordered, f"`{name} list -tls-groups` names {', '.join(safe)}"


def client_offers_pq(openssl: str, timeout: float) -> tuple[bool, str]:
    groups, how = client_groups(openssl, timeout)
    return bool(groups), how


def probe(target: str, servername: str | None, timeout: float, openssl: str) -> dict:
    result = {"schema": SCHEMA, "target": target, "handshake": {}, "chain": []}
    try:
        host, port = parse_target(target)
    except ValueError as exc:
        result.update(verdict="indeterminate", reason=str(exc), notes=[])
        return result
    connect = f"[{host}]:{port}" if ":" in host else f"{host}:{port}"
    result["target"] = connect

    groups, how = client_groups(openssl, timeout)
    result["client"] = how
    if not groups:
        result.update(verdict="indeterminate", reason=how, notes=[])
        return result
    result["offered"] = ":".join(groups)
    sni = ["-servername", servername] if servername else \
        ["-noservername"] if _is_ip(host) else ["-servername", host]
    try:
        r = _handshake([openssl, "s_client", "-connect", connect, *sni, "-groups", result["offered"],
                        "-showcerts"], timeout)
    except subprocess.TimeoutExpired:
        result.update(verdict="indeterminate", notes=[],
                      reason=f"s_client did not finish within {timeout:g} s")
        return result
    except OSError as exc:
        result.update(verdict="indeterminate", notes=[],
                      reason=f"s_client did not finish: {exc.strerror or type(exc).__name__}")
        return result

    unread = 0
    for pem in _CERT.findall(r.stdout):
        try:
            x = _run([openssl, "x509", "-noout", "-text"], timeout, stdin=pem)
            decoded = x.returncode == 0
        except (OSError, subprocess.TimeoutExpired):
            decoded = False
        # A certificate that could not be decoded keeps its place in the
        # chain, with nothing known about it, and the result says so. Dropped
        # silently, it would shift the ones after it and could leave a chain
        # that looks free of classical keys because it looks empty.
        result["chain"].append(parse_certificate_text(x.stdout) if decoded
                               else {"key_algorithm": None, "key_bits": None, "curve": None})
        unread += not decoded
    result.update(judge(r.stdout, r.stderr, r.returncode, result["chain"]))
    if unread:
        result["notes"].append("certificate-not-read")
    return result


EXIT = {"pass": 0, "fail": 1, "indeterminate": 2}


def _main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("probe", help="handshake with a live endpoint")
    p.add_argument("target", help="HOST, HOST:PORT, [IPV6]:PORT or an https:// URL")
    p.add_argument("--servername")
    p.add_argument("--timeout", type=float, default=20.0)
    p.add_argument("--openssl", default="openssl")
    args = ap.parse_args(argv)

    result = probe(args.target, args.servername, args.timeout, args.openssl)
    json.dump(result, sys.stdout, indent=2)
    sys.stdout.write("\n")
    sys.stdout.flush()
    return EXIT[result["verdict"]]


def main(argv: list[str] | None = None) -> int:
    # Exit 1 means "classical", so a failure of the tool itself must not be 1.
    try:
        return _main(argv)
    except BrokenPipeError:
        sys.stdout = open(os.devnull, "w")         # nothing more can be written to the reader
        return 2
    except Exception as exc:  # noqa: BLE001
        print(f"error: {type(exc).__name__}: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
