#!/usr/bin/env bash
# MinerU2.5-Pro — port 8004 (info only; benchmark default is the command adapter)
#
# Official MinerU 4.x local server command from
# https://github.com/opendatalab/MinerU README:
#   mineru server start
#   mineru server status --json
# The MinerU2.5-Pro model card
# (https://huggingface.co/opendatalab/MinerU2.5-Pro-2605-1.2B) documents the
# MinerUClient API, not an OpenAI-compatible HTTP port.
#
# TODO(verify): confirm how/if `mineru server` exposes an HTTP endpoint on a
# chosen port and whether it loads MinerU2.5-Pro-2605-1.2B. run_mineru_one_image.py
# uses MinerUClient (official card code), so no server is required for the run.
set -euo pipefail

PORT="${PORT:-8004}"
echo "MinerU: benchmark default does not need a server (command adapter)." >&2
echo "TODO(verify): MinerU server/HTTP port support is not documented on the model card (port ${PORT} unused)." >&2
exec mineru server start
