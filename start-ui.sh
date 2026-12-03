#!/usr/bin/env bash
# ダッシュボードを開く (http://127.0.0.1:8765)
set -euo pipefail
cd "$(dirname "$0")"
export PYTHONIOENCODING=utf-8
exec python3 -m filemind serve --open "$@"
