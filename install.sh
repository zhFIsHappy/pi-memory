#!/bin/sh
# Safe to run again. Never replaces a file it did not create. See --help for options.
root=$(cd "$(dirname "$0")" && pwd -P) || exit 1
PYTHONPATH="$root" exec python3 -B -m pi_memory.install "$@"
