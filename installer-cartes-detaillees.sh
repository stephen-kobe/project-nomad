#!/bin/sh
set -eu
NOMAD_TASK_DIR=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
exec sudo python3 "$NOMAD_TASK_DIR/personalisation/scripts/install_detailed_maps.py" "${1:-$NOMAD_TASK_DIR/cartes-france-detail}"
