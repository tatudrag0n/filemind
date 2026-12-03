#!/usr/bin/env bash
# FileMind CLI (Linux / macOS)
# 使い方: ./filemind.sh plan --ai always
set -euo pipefail
cd "$(dirname "$0")"
export PYTHONIOENCODING=utf-8
exec python3 -m filemind "$@"
