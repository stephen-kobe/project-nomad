#!/bin/sh
set -eu
NOMAD_TASK_DIR=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
exec sudo python3 "$NOMAD_TASK_DIR/personalisation/reprise/documentation/simulation-restauration.py" --sauvegarde "${1:-/var/backups/nomad/nomad-20261201-175020}" --modele "$NOMAD_TASK_DIR/personalisation/reprise/documentation/RESTAURATION.md"
