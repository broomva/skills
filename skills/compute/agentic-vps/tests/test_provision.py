"""Tests for provision.sh, run against stubbed commands — never a real host.

The script is sourced with PROVISION_LIB_ONLY=1, which defines its step
functions and stops before any root-only work. PATH then holds only stubs
(curl, su, bash, apt-get, chown, ...) that record their argv, plus the few
real utilities the steps need, so a test sees exactly which installers ran.
"""
from __future__ import annotations

import os
import re
import shutil
import subprocess
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parent.parent / "scripts" / "provision.sh"
BASH = shutil.which("bash")
REAL_TOOLS = ("cat", "grep", "tail", "chmod", "mkdir", "printf")
RECORDING_STUBS = ("curl", "su", "bash", "sh", "apt-get", "chown", "npm")


def _sandbox(tmp_path: Path) -> Path:
    stubs = tmp_path / "bin"
    stubs.mkdir()
    for tool in REAL_TOOLS:
        real = shutil.which(tool)
        assert real, f"test needs {tool}"
        (stubs / tool).symlink_to(real)
    for name in RECORDING_STUBS:
        stub = stubs / name
        # record argv, drain stdin so `curl ... | bash` never blocks
        stub.write_text(f'#!{BASH}\nprintf "%s\\n" "{name} $*" >> "$CALLS"\n'
                        f'[ -t 0 ] || cat >/dev/null\nexit 0\n')
        stub.chmod(0o755)
    return stubs


def run_steps(tmp_path: Path, calls: str, env: dict | None = None) -> tuple[subprocess.CompletedProcess, list[str]]:
    stubs = _sandbox(tmp_path)
    log = tmp_path / "calls.log"
    log.write_text("")
    agent_home = tmp_path / "agent"
    (agent_home / ".ssh").mkdir(parents=True, exist_ok=True)
    full_env = {
        "PATH": str(stubs),
        "CALLS": str(log),
        "PROVISION_LIB_ONLY": "1",
        "AGENT_USER": "agent",
        "ROOT_AUTHORIZED_KEYS": str(tmp_path / "root_keys"),
        **(env or {}),
    }
    driver = f'set -euo pipefail\nsource "{SCRIPT}"\nAGENT_HOME="{agent_home}"\n{calls}\n'
    proc = subprocess.run([BASH, "-c", driver], env=full_env, capture_output=True, text=True)
    return proc, [ln for ln in log.read_text().splitlines() if ln]


# ---- every remote `curl | bash` installer honours its INSTALL_* switch ----

INSTALLERS = [
    ("step_tailscale", "INSTALL_TAILSCALE", "tailscale.com/install.sh"),
    ("step_node", "INSTALL_NODE", "deb.nodesource.com/setup_22.x"),
    ("step_rust", "INSTALL_RUST", "sh.rustup.rs"),
    ("step_bun", "INSTALL_BUN", "bun.sh/install"),
]


@pytest.mark.parametrize("step,switch,url", INSTALLERS)
def test_installer_skipped_when_switch_is_zero(tmp_path, step, switch, url):
    proc, calls = run_steps(tmp_path, step, {switch: "0"})
    assert proc.returncode == 0, proc.stderr
    assert not any(url in c for c in calls), f"{switch}=0 still ran {url}: {calls}"
    assert not any(c.startswith(("curl", "su ", "bash")) for c in calls), calls
    assert "skip" in proc.stdout


@pytest.mark.parametrize("step,switch,url", INSTALLERS)
def test_installer_runs_when_switch_is_one(tmp_path, step, switch, url):
    # control: the stubs really do observe the installer, so the skip test has teeth
    proc, calls = run_steps(tmp_path, step, {switch: "1"})
    assert proc.returncode == 0, proc.stderr
    assert any(url in c for c in calls), f"{switch}=1 did not reach {url}: {calls}"


def test_tailscale_skipped_when_install_tailscale_0(tmp_path):
    proc, calls = run_steps(tmp_path, "step_tailscale", {"INSTALL_TAILSCALE": "0"})
    assert proc.returncode == 0, proc.stderr
    assert calls == [], f"INSTALL_TAILSCALE=0 must run nothing, ran: {calls}"


def test_every_pipe_to_shell_lives_in_a_switched_step():
    """No `curl ... | bash|sh` outside a step function gated by an INSTALL_* switch."""
    src = SCRIPT.read_text()
    funcs = {m.group(1): m.group(2) for m in
             re.finditer(r"^(step_\w+)\(\)\{\n(.*?)^\}", src, re.S | re.M)}
    piped = [ln for ln in src.splitlines()
             if re.search(r"curl\b.*\|\s*(bash|sh)\b", ln) and not ln.lstrip().startswith("#")]
    assert piped, "expected the vendor installers to be present"
    for ln in piped:
        owner = [name for name, body in funcs.items() if ln in body]
        assert owner, f"curl|shell outside any step function: {ln.strip()}"
        first = funcs[owner[0]].strip().splitlines()[0]
        assert re.match(r'\[ "\$INSTALL_\w+" = 1 \] \|\|', first), (
            f"{owner[0]} does not check its INSTALL_* switch first: {first}")


# ---- root's keys: explicit opt-in, merge without clobbering ----

ROOT_KEYS = "ssh-ed25519 AAAAroot1 root@laptop\nssh-ed25519 AAAAroot2 root@ci\n"
AGENT_OWN = "ssh-ed25519 AAAAagent agent-own"


def test_keys_not_copied_by_default(tmp_path):
    (tmp_path / "root_keys").write_text(ROOT_KEYS)
    proc, _ = run_steps(tmp_path, "step_agent_keys")
    assert proc.returncode == 0, proc.stderr
    assert not (tmp_path / "agent" / ".ssh" / "authorized_keys").exists(), (
        "root's keys reached the agent without COPY_ROOT_KEYS=1")


def test_keys_copied_on_opt_in(tmp_path):
    (tmp_path / "root_keys").write_text(ROOT_KEYS)
    proc, calls = run_steps(tmp_path, "step_agent_keys", {"COPY_ROOT_KEYS": "1"})
    assert proc.returncode == 0, proc.stderr
    got = (tmp_path / "agent" / ".ssh" / "authorized_keys").read_text().splitlines()
    assert got == ROOT_KEYS.splitlines()
    assert any(c.startswith("chown agent:agent") for c in calls)


def test_existing_keys_preserved_on_rerun(tmp_path):
    (tmp_path / "root_keys").write_text(ROOT_KEYS)
    ak = tmp_path / "agent" / ".ssh" / "authorized_keys"
    ak.parent.mkdir(parents=True)
    ak.write_text(AGENT_OWN)  # no trailing newline: must not be glued to the next key
    proc, _ = run_steps(tmp_path, "step_agent_keys\nstep_agent_keys", {"COPY_ROOT_KEYS": "1"})
    assert proc.returncode == 0, proc.stderr
    got = ak.read_text().splitlines()
    assert got == [AGENT_OWN, *ROOT_KEYS.splitlines()], got  # kept, merged once, in order


def test_merge_skips_comments_and_blank_lines(tmp_path):
    (tmp_path / "root_keys").write_text("# a comment\n\n" + ROOT_KEYS)
    proc, _ = run_steps(tmp_path, "step_agent_keys", {"COPY_ROOT_KEYS": "1"})
    assert proc.returncode == 0, proc.stderr
    got = (tmp_path / "agent" / ".ssh" / "authorized_keys").read_text().splitlines()
    assert got == ROOT_KEYS.splitlines()


def test_lib_only_seam_stops_before_root_work(tmp_path):
    # sourcing with the seam must not reach the root check or any install
    proc, calls = run_steps(tmp_path, "true")
    assert proc.returncode == 0, proc.stderr
    assert calls == [] and "must run as root" not in proc.stderr
