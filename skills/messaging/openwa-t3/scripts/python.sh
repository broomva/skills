#!/bin/sh
# Print one absolute path suitable for both interactive setup and a scheduled task.
# Probe installed interpreters only. Ignore the working directory and site hooks.
probe() {
    found=$("$1" -ISB -c '
import os, sys
if sys.version_info < (3, 10) or os.name != "posix":
    sys.exit(1)
print(os.path.abspath(sys.executable))' 2>/dev/null) || return 1
    case "$found" in
        /*) [ -x "$found" ] && printf '%s\n' "$found" && exit 0 ;;
    esac
}

for interpreter in python3 python3.15 python3.14 python3.13 python3.12 python3.11 python3.10 \
    /opt/homebrew/bin/python3 /opt/homebrew/bin/python3.1[0-9] \
    /usr/local/bin/python3 /usr/local/bin/python3.1[0-9]
do
    probe "$interpreter"
done
if command -v uv >/dev/null 2>&1; then
    interpreter=$(uv python find --no-project --no-config --no-python-downloads --offline '>=3.10' 2>/dev/null) &&
        probe "$interpreter"
fi
echo 'Python 3.10+ required. Install it on macOS, Linux or WSL2 and rerun sh scripts/python.sh.' >&2
exit 1
