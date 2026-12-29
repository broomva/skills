"""Opt-in supervision of the pinned, per-user OpenWA gateway (never a chat worker)."""
import argparse
import http.client
import json
import os
from pathlib import Path
import plistlib
import re
import shutil
import socket
import stat
import subprocess
import sys

import bridge

LABEL = "local.openwa-t3.gateway"
UNIT = LABEL + ".service"
PIN = "07bb1d3ff128b58a0329aa6c81de58e1db34c4e4"
LOCAL = "SSRF_ALLOWED_HOSTS=127.0.0.1"


def _require(condition, message):
    if not condition:
        raise bridge.SetupError(message)


def _private(path, directory=False):
    meta = path.lstat()
    kind = stat.S_ISDIR(meta.st_mode) if directory else stat.S_ISREG(meta.st_mode) and meta.st_nlink == 1
    _require(kind and meta.st_uid == os.getuid() and not meta.st_mode & 0o077,
             "Service files and gateway data must be private, user-owned and unlinked.")


def _render(home, gateway, node, mac, local):
    for path in (home, node):
        _require(path.is_absolute() and re.fullmatch(r"/[\w./@+ -]+", str(path)),
                 "Use simple absolute paths for the home directory and Node executable.")
    log = gateway / "data/service.log"
    args = ["/usr/bin/env", "-i", f"HOME={home}", "PATH=/usr/bin:/bin:/usr/sbin:/sbin",
            "BIND_HOST=127.0.0.1", f"PORT={bridge.PORT}", "NODE_ENV=production",
            "MCP_ENABLED=true", "MCP_READONLY=false", "MCP_MAX_RESULT_BYTES=4194304",
            "AUTO_START_SESSIONS=false"]
    if local:
        args.append(LOCAL)
    args.extend([str(node), "dist/main"])
    if mac:
        return plistlib.dumps(dict(Label=LABEL, ProgramArguments=args, WorkingDirectory=str(gateway),
                                   RunAtLoad=True, KeepAlive=True, ThrottleInterval=15, Umask=0o077,
                                   StandardOutPath=str(log), StandardErrorPath=str(log)))
    command = " ".join(f'"{arg}"' for arg in args)
    return f"""# OpenWA T3 Node: {node}
[Unit]
Description=Local OpenWA gateway for T3
[Service]
WorkingDirectory={gateway}
ExecStart={command}
UMask=0077
Restart=on-failure
RestartSec=15
StandardOutput=append:{log}
StandardError=inherit
[Install]
WantedBy=default.target
""".encode()


def _verify(path, home, gateway, mac):
    _private(path)
    _require(path.stat().st_size < 16384, "Unexpected service file.")
    saved = path.read_bytes()
    if mac:
        node = plistlib.loads(saved)["ProgramArguments"][-2]
    else:
        node = saved.splitlines()[0].decode().removeprefix("# OpenWA T3 Node: ")
    _require(saved == _render(home, gateway, Path(node), mac, LOCAL.encode() in saved),
             "This service file was modified or is unmanaged. Inspect it privately.")


def _run(*args, allow_missing_service=False):
    # Manager status output can include environment variables. Never forward it.
    try:
        result = subprocess.run(args, capture_output=True, timeout=90)
    except (OSError, subprocess.TimeoutExpired):
        raise bridge.SetupError("Service manager unavailable. Check your login session and user services.") from None
    # launchctl print exits 113 for an absent service. A missing GUI domain,
    # permissions failure or other manager error must leave the plist intact.
    if (allow_missing_service and result.returncode == 113
            and f'Could not find service "{LABEL}"'.encode() in result.stderr):
        return None
    _require(result.returncode == 0, "Service command failed. Inspect the user service privately.")
    return result.stdout


def _status(state):
    conn = http.client.HTTPConnection("127.0.0.1", bridge.PORT, timeout=5)
    try:
        conn.request("GET", "/api/health/ready")
        _require(conn.getresponse().status == 200, "Gateway is not ready.")
    finally:
        conn.close()
    print("Gateway ready. Delivery, webhook and T3 task have not been verified.")
    if not state:
        return
    settings = bridge.load(state / "bridge.json")
    config = bridge.load(state / "config.json")
    session = settings["session"]
    _require(all(settings[k] == config[k] for k in ("session", "chat"))
             and re.fullmatch(r"[a-zA-Z0-9-]{1,128}", session), "Check private session and chat settings.")
    bridge.check_scope(settings["key"])
    conn = http.client.HTTPConnection("127.0.0.1", bridge.PORT, timeout=5)
    try:
        conn.request("GET", f"/api/sessions/{session}", headers={"X-API-Key": settings["key"]})
        response = conn.getresponse()
        _require(response.status == 200, "Cannot check the session. Inspect the dashboard privately.")
        data = json.loads(response.read(65537))
        _require(data.get("id") == session and data.get("status") == "ready" and data.get("engineLoaded") is True,
                 "Session unavailable. Pause delivery and inspect the saved session in the dashboard.")
    finally:
        conn.close()
    print("The configured session is ready.")


def main(argv):
    parser = argparse.ArgumentParser(prog="setup.py service", description=__doc__)
    sub = parser.add_subparsers(dest="action", required=True)
    sub.add_parser("install").add_argument("--local-hook", action="store_true",
                                          help="allow OpenWA to reach any port on 127.0.0.1")
    sub.add_parser("status").add_argument("--state", type=Path, help="also check a verified deployment")
    for action in ("start", "stop", "uninstall"):
        sub.add_parser(action)
    args = parser.parse_args(argv)
    _require(sys.platform in ("darwin", "linux"), "Use macOS launchd or Linux systemd user services.")
    mac = sys.platform == "darwin"
    home = Path.home().resolve(strict=True)
    gateway = home / ".local/state/openwa-t3/gateway"
    path = home / ("Library/LaunchAgents/" + LABEL + ".plist" if mac else ".config/systemd/user/" + UNIT)
    _require(path.parent.resolve() == path.parent and gateway.resolve() == gateway,
             "Service and gateway directories cannot use symlinks.")
    domain = f"gui/{os.getuid()}"
    target = f"{domain}/{LABEL}"
    systemctl = ("/usr/bin/systemctl", "--user")
    launch = "/bin/launchctl"
    if args.action in ("install", "start"):
        _private(gateway, directory=True)
        _private(gateway / "data", directory=True)
        _require(_run("git", "-C", str(gateway), "rev-parse", "HEAD").strip() == PIN.encode()
                 and (gateway / "dist/main.js").is_file(), "Build the pinned native gateway first.")
        log = gateway / "data/service.log"
        if log.exists() or log.is_symlink():
            _private(log)
        with socket.socket() as probe:
            try:
                probe.bind(("127.0.0.1", bridge.PORT))
            except OSError:
                raise bridge.SetupError("Port 12785 is busy. Stop the previous gateway before switching.") from None
    if args.action == "install":
        node = shutil.which("node")
        _require(node, "Install Node.js first.")
        content = _render(home, gateway, Path(node).resolve(strict=True), mac, args.local_hook)
        path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        try:
            fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
        except FileExistsError:
            raise bridge.SetupError("Service file exists. Refusing to replace it.") from None
        with os.fdopen(fd, "wb") as stream:
            stream.write(content)
        print("User service installed. Use service start to launch now. Session startup stays manual.")
        return
    _verify(path, home, gateway, mac)
    if args.action == "start":
        if mac:
            _run(launch, "bootstrap", domain, str(path))
        else:
            _run(*systemctl, "daemon-reload")
            _run(*systemctl, "enable", "--now", UNIT)
        print("Start requested. Verify the gateway and start only the intended session.")
        return
    if args.action == "status":
        if mac:
            _require(re.search(rb"(?m)^\s*pid = [1-9]\d*\s*$", _run(launch, "print", target)),
                     "Gateway process stopped or restarting.")
        else:
            _run(*systemctl, "is-active", "--quiet", UNIT)
        return _status(args.state)
    if mac:
        if _run(launch, "print", target, allow_missing_service=True) is not None:
            _run(launch, "bootout", target)
    else:
        _run(*systemctl, "disable", "--now", UNIT)
    if args.action == "uninstall":
        path.unlink()
        if not mac:
            _run(*systemctl, "daemon-reload")
        print("Removed the user service. Account data, logs and ledger retained.")
    else:
        print("Service stopped. On macOS it can start again at login. Uninstall for a lasting stop.")
