#!/bin/sh
set -eu
NOMAD_TASK_DIR=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
exec sudo python3 "$NOMAD_TASK_DIR/personalisation/scripts/fix_detail_discovery.py" "${1:-$NOMAD_TASK_DIR/cartes-france-detail}"
