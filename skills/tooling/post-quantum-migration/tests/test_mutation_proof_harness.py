"""The mutation proof deletes directories. These tests are about where."""
import os
import stat
import subprocess

HERE = os.path.dirname(os.path.abspath(__file__))


def shim(directory, name, body):
    path = directory / name
    path.write_text("#!/bin/sh\n" + body)
    path.chmod(path.stat().st_mode | stat.S_IEXEC)


def test_a_scratch_directory_that_could_not_be_made_stops_the_run_before_anything_is_deleted(tmp_path):
    # With TMP empty, "$TMP/s" is "/s". The script must stop, not delete.
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    log = tmp_path / "rm.log"
    shim(bin_dir, "mktemp", "exit 1\n")
    shim(bin_dir, "rm", f'echo "$@" >> "{log}"\n')
    r = subprocess.run(["bash", os.path.join(HERE, "mutation_proof.sh")], capture_output=True, text=True,
                       env={**os.environ, "PATH": f"{bin_dir}:{os.environ['PATH']}"}, timeout=60)
    assert r.returncode == 2 and "could not create a scratch directory" in r.stdout
    assert not log.exists()


def test_a_copy_of_the_skill_that_could_not_be_made_stops_the_run(tmp_path):
    # Every arm runs against a copy. If the copy failed, a red test says nothing about the skill.
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    shim(bin_dir, "cp", "exit 1\n")
    r = subprocess.run(["bash", os.path.join(HERE, "mutation_proof.sh")], capture_output=True, text=True,
                       env={**os.environ, "PATH": f"{bin_dir}:{os.environ['PATH']}"}, timeout=60)
    assert r.returncode == 2 and "could not stage a copy" in r.stdout and "PASS" not in r.stdout


def test_a_scratch_directory_that_is_not_an_absolute_path_stops_the_run(tmp_path):
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    log = tmp_path / "rm.log"
    shim(bin_dir, "mktemp", "echo\n")                     # succeeds, and names nothing
    shim(bin_dir, "rm", f'echo "$@" >> "{log}"\n')
    r = subprocess.run(["bash", os.path.join(HERE, "mutation_proof.sh")], capture_output=True, text=True,
                       env={**os.environ, "PATH": f"{bin_dir}:{os.environ['PATH']}"}, timeout=60)
    assert r.returncode == 2 and not log.exists()
